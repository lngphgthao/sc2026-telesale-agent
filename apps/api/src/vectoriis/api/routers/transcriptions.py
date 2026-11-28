"""Audio → ASR local → văn bản; client gửi văn bản qua /api/chat (input_mode=asr_transcript)."""

from __future__ import annotations

import os
import base64
import hashlib
import hmac
import tempfile
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from vectoriis.api.errors import ApiError
from vectoriis.api.schemas import TranscriptionResponse
from vectoriis.modules.speech.catalog import CatalogUnavailableError
from vectoriis.modules.speech import service as asr_service

router = APIRouter()
stream_router = APIRouter()

MAX_AUDIO_BYTES = 25 * 1024 * 1024


def _valid_stream_ticket(ticket: str) -> bool:
    secret = os.getenv("BACKEND_INTERNAL_TOKEN", "").strip()
    if not secret:
        return True  # Same development mode as the existing HTTP API; Origin is still checked.
    if "." not in ticket:
        return False
    payload, signature = ticket.rsplit(".", 1)
    expected = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    try:
        expiry = int(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)).decode().split(":", 1)[0])
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(signature, expected) and time.time() <= expiry <= time.time() + 65


@stream_router.websocket("/transcriptions/stream")
async def stream_transcription(socket: WebSocket) -> None:
    """Binary frames: little-endian float32 mono PCM at 16 kHz; text 'stop' finalizes."""
    origin = socket.headers.get("origin", "")
    allowed = {x.strip() for x in os.getenv("FRONTEND_ORIGIN", "http://localhost:3000").split(",")}
    if origin not in allowed or not _valid_stream_ticket(socket.query_params.get("ticket", "")):
        await socket.close(code=1008)
        return
    model_dir = os.getenv("ASR_STREAM_MODEL_DIR", "").strip()
    await socket.accept()
    if not model_dir:
        await socket.send_json({"type": "error", "message": "ASR_STREAM_MODEL_DIR is not set."})
        await socket.close(code=1011)
        return
    try:
        from vectoriis.modules.speech.streaming.recognizer import SAMPLE_RATE, StreamingSession
        from vectoriis.modules.speech.pipeline import finalize_segments

        session = await run_in_threadpool(StreamingSession, model_dir)
        started = time.perf_counter()
        recorded_at = datetime.now(timezone.utc).isoformat()
        await socket.send_json({"type": "ready", "sample_rate": SAMPLE_RATE})
        last_text = ""
        while True:
            message = await socket.receive()
            if message.get("type") == "websocket.disconnect":
                return
            if message.get("text") == "stop":
                raw = await run_in_threadpool(session.finish)
                duration = session.samples / SAMPLE_RATE
                segments = [{"start": 0, "end": duration, "text": raw, "speaker": "C",
                             "role_source": "declared_customer_micro"}] if raw else []
                result = await run_in_threadpool(finalize_segments, segments, uuid.uuid4().hex,
                                                 duration, time.perf_counter() - started,
                                                 recorded_at)
                await socket.send_json({"type": "final", "text": result["text"],
                                        "transcription_id": result["transcript_id"],
                                        "duration_ms": round(duration * 1000),
                                        "model": "zipformer-30m-rnnt-streaming"})
                await socket.close()
                return
            data = message.get("bytes")
            if data is None or len(data) > 64000 or session.samples + len(data) // 4 > SAMPLE_RATE * 120:
                await socket.close(code=1009)
                return
            partial = await run_in_threadpool(session.accept, data)
            if partial != last_text:
                await socket.send_json({"type": "partial", "text": partial})
                last_text = partial
    except WebSocketDisconnect:
        return
    except CatalogUnavailableError:
        await socket.send_json({"type": "error", "message": "ASR product catalog is unavailable."})
        await socket.close(code=1011)
    except Exception:
        await socket.send_json({"type": "error", "message": "Streaming ASR failed."})
        await socket.close(code=1011)
_ALLOWED_SUFFIXES = {".wav", ".mp3", ".m4a", ".webm"}
_ALLOWED_TYPES = {
    "audio/wav", "audio/x-wav", "audio/wave", "audio/mpeg", "audio/mp3",
    "audio/mp4", "audio/x-m4a", "audio/m4a", "audio/webm", "video/webm",
}


def _suffix(upload: UploadFile) -> str:
    suffix = os.path.splitext(upload.filename or "")[1].lower()
    content_type = (upload.content_type or "").split(";")[0].strip().lower()
    if suffix not in _ALLOWED_SUFFIXES and content_type not in _ALLOWED_TYPES:
        raise ApiError(
            415, "UNSUPPORTED_MEDIA_TYPE", "Audio must be wav, mp3, m4a or webm."
        )
    if suffix in _ALLOWED_SUFFIXES:
        return suffix
    return ".webm" if "webm" in content_type else (".mp3" if "mpeg" in content_type or "mp3" in content_type else ".wav")


@router.post("/transcriptions", response_model=TranscriptionResponse)
async def create_transcription(
    file: UploadFile = File(...),
    language: str = Form("vi", max_length=8),
) -> Dict[str, Any]:
    """Không lưu audio: file tạm bị xóa ngay sau khi nhận dạng."""
    suffix = _suffix(file)
    data = await file.read(MAX_AUDIO_BYTES + 1)
    if len(data) > MAX_AUDIO_BYTES:
        raise ApiError(413, "AUDIO_TOO_LARGE", "Audio file must be 25 MB or smaller.")
    if not data:
        raise ApiError(422, "VALIDATION_ERROR", "Audio file is empty.")
    started = time.perf_counter()
    handle = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        handle.write(data)
        handle.close()
        try:
            transcript = await run_in_threadpool(asr_service.transcribe, handle.name, language)
        except CatalogUnavailableError as error:
            raise ApiError(503, "CATALOG_UNAVAILABLE", "ASR product catalog is unavailable.") from error
        except RuntimeError as error:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE", "Local ASR is unavailable.") from error
    finally:
        os.unlink(handle.name)
    if not transcript.text:
        raise ApiError(422, "EMPTY_TRANSCRIPT", "No speech was recognized in the audio.")
    return {
        "transcription_id": str(uuid.uuid4()),
        "text": transcript.text,
        "segments": transcript.segments,
        "duration_ms": transcript.duration_ms,
        "model": transcript.model,
        "diarization_method": transcript.diarization_method,
        "processing_ms": int((time.perf_counter() - started) * 1000),
    }
