"""Audio → ASR local → văn bản; client gửi văn bản qua /api/chat (input_mode=asr_transcript)."""

from __future__ import annotations

import os
import base64
import hashlib
import hmac
import tempfile
import time
import uuid
import asyncio
import logging
from threading import Lock
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.concurrency import run_in_threadpool

from vectoriis.api.errors import ApiError
from vectoriis.api.schemas import TranscriptionResponse
from vectoriis.modules.speech.catalog import CatalogUnavailableError
from vectoriis.modules.speech import service as asr_service
from vectoriis.modules.speech.streaming.finalizer import FINALIZER, StreamSettings

router = APIRouter()
stream_router = APIRouter()

MAX_AUDIO_BYTES = 25 * 1024 * 1024
STREAM_SETTINGS = StreamSettings.from_env()  # Fail startup on invalid ASR limits.
LOGGER = logging.getLogger(__name__)
LOGGER.setLevel(logging.INFO)  # Numeric ASR telemetry must be visible with the API's root defaults.


class SessionQuota:
    def __init__(self):
        self._lock = Lock()
        self.active = 0

    def acquire(self, limit):
        with self._lock:
            if self.active >= limit:
                return False
            self.active += 1
            return True

    def release(self):
        with self._lock:
            self.active -= 1


SESSIONS = SessionQuota()


async def safe_send(socket, message):
    try:
        await socket.send_json(message)
        return True
    except (RuntimeError, WebSocketDisconnect, OSError):
        return False


async def safe_close(socket, code=1000):
    try:
        await socket.close(code=code)
    except (RuntimeError, WebSocketDisconnect, OSError):
        pass


async def stream_error(socket, code, message, close_code):
    await safe_send(socket, {"type": "error", "code": code, "message": message})
    await safe_close(socket, close_code)


async def finish_microphone(socket, session, settings, started, recorded_at, stopped, forced_reason=None):
    from vectoriis.modules.speech.pipeline import finalize_segments
    request_id = uuid.uuid4().hex
    begin = time.perf_counter()
    raw = await run_in_threadpool(session.finish)
    streaming_s = time.perf_counter()-begin
    duration = session.samples/16000
    selection = (dict(text=raw, mode='a', reason=forced_reason, estimate_s=0, offline_s=0)
                 if forced_reason else await FINALIZER.choose(session.audio_snapshot(), raw, stopped, SESSIONS.active, settings))
    segments = [{"start": 0, "end": duration, "text": selection['text'], "speaker": "C",
                 "role_source": "declared_customer_micro"}] if selection['text'] else []
    post_started = time.perf_counter()
    # I-1 deliberately preserves catalog/QWEN behavior. Its time is measured, not bypassed.
    result = await run_in_threadpool(finalize_segments, segments, request_id, duration,
                                     time.perf_counter()-started, recorded_at)
    post_s = time.perf_counter()-post_started
    notice = ("Đã đạt giới hạn phiên. Bạn có thể bắt đầu lượt nói mới."
              if forced_reason in {'wall_limit', 'audio_limit'} else None)
    sent = await safe_send(socket, {"type": "final", "text": result['text'], "transcription_id": request_id,
        "duration_ms": round(duration*1000), "mode": selection['mode'], "fallback_reason": selection['reason'],
        **({"message": notice} if notice else {}),
        "model": "zipformer-30m-rnnt" if selection['mode']=='d' else "zipformer-30m-rnnt-streaming"})
    LOGGER.info('asr_stream_final request_id=%s audio_s=%.3f mode=%s reason=%s streaming_ms=%.3f offline_ms=%.3f postprocess_ms=%.3f estimate_ms=%.3f total_stop_ms=%.3f active_sessions=%s sent=%s',
                request_id, duration, selection['mode'], selection['reason'], streaming_s*1000,
                selection['offline_s']*1000, post_s*1000, selection['estimate_s']*1000,
                (time.perf_counter()-stopped)*1000, SESSIONS.active, sent)
    await safe_close(socket)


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
        await safe_close(socket, 1008)
        return
    model_dir = os.getenv("ASR_STREAM_MODEL_DIR", "").strip()
    await socket.accept()
    if not model_dir:
        await stream_error(socket, 'ASR_UNAVAILABLE', 'ASR_STREAM_MODEL_DIR is not set.', 1011)
        return
    settings = STREAM_SETTINGS
    if not SESSIONS.acquire(settings.max_sessions):
        await stream_error(socket, 'ASR_BUSY', 'Hệ thống nhận giọng nói đang bận. Vui lòng thử lại sau ít giây.', 1013)
        return
    session = None
    try:
        from vectoriis.modules.speech.streaming.recognizer import SAMPLE_RATE, StreamingSession

        session = await run_in_threadpool(StreamingSession, model_dir, settings)
        if settings.offline:
            try:
                await run_in_threadpool(FINALIZER.warm, os.getenv('ASR_MODEL_DIR', '.models/zipformer-30m-rnnt'), settings.threads)
            except Exception as error:
                LOGGER.warning('asr_offline_warm_failed error_type=%s', type(error).__name__)
        started = time.perf_counter()
        last_audio = started
        recorded_at = datetime.now(timezone.utc).isoformat()
        if not await safe_send(socket, {"type": "ready", "sample_rate": SAMPLE_RATE}):
            return
        last_text = ""
        while True:
            now = time.perf_counter()
            wall_remaining = settings.wall_s-(now-started)
            idle_remaining = settings.idle_s-(now-last_audio)
            if wall_remaining <= 0:
                await finish_microphone(socket, session, settings, started, recorded_at, now, 'wall_limit')
                return
            if idle_remaining <= 0:
                await stream_error(socket, 'ASR_IDLE', 'Phiên nhận giọng nói đã dừng vì không nhận được âm thanh.', 1000)
                return
            try:
                message = await asyncio.wait_for(socket.receive(), min(wall_remaining, idle_remaining))
            except asyncio.TimeoutError:
                continue
            if message.get("type") == "websocket.disconnect":
                return
            if message.get("text") == "stop":
                await finish_microphone(socket, session, settings, started, recorded_at, time.perf_counter())
                return
            data = message.get("bytes")
            if data is None or not data or len(data) % 4:
                await stream_error(socket, 'INVALID_AUDIO', 'Dữ liệu âm thanh không hợp lệ. Vui lòng bắt đầu lại.', 1007)
                return
            if len(data) > 64000 or session.samples + len(data)//4 > round(SAMPLE_RATE*settings.max_audio_s):
                await stream_error(socket, 'AUDIO_LIMIT', 'Gói âm thanh vượt giới hạn cho phép.', 1009)
                return
            received_at = time.perf_counter()
            try:
                partial = await run_in_threadpool(session.accept, data)
            except ValueError:
                await stream_error(socket, 'INVALID_AUDIO', 'Dữ liệu âm thanh không hợp lệ. Vui lòng bắt đầu lại.', 1007)
                return
            last_audio = received_at
            if partial != last_text:
                if not await safe_send(socket, {"type": "partial", "text": partial}):
                    return
                last_text = partial
            if session.samples >= round(SAMPLE_RATE*settings.max_audio_s):
                await finish_microphone(socket, session, settings, started, recorded_at, time.perf_counter(), 'audio_limit')
                return
    except WebSocketDisconnect:
        return
    except CatalogUnavailableError:
        await stream_error(socket, 'CATALOG_UNAVAILABLE', 'ASR product catalog is unavailable.', 1011)
    except Exception as error:
        LOGGER.warning('asr_stream_failed error_type=%s', type(error).__name__)
        await stream_error(socket, 'ASR_FAILED', 'Streaming ASR failed.', 1011)
    finally:
        if session is not None:
            session.close()
        SESSIONS.release()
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
