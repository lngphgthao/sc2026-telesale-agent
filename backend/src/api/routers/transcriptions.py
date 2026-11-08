"""Audio → ASR local → văn bản; client gửi văn bản qua /api/chat (input_mode=asr_transcript)."""

from __future__ import annotations

import os
import tempfile
import time
import uuid
from typing import Any, Dict

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.concurrency import run_in_threadpool

from src.api.errors import ApiError
from src.api.schemas import TranscriptionResponse
from src.services import asr_service

router = APIRouter()

MAX_AUDIO_BYTES = 25 * 1024 * 1024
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
        "processing_ms": int((time.perf_counter() - started) * 1000),
    }
