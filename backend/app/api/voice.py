"""Server-side voice (Sarvam AI when SARVAM_API_KEY is set). The browser falls back to Web Speech on any error."""

from __future__ import annotations

import logging

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..services.providers.stt import STTError, get_server_stt
from ..services.providers.tts import TTSError, get_server_tts

router = APIRouter(prefix="/api/voice", tags=["voice"])
log = logging.getLogger("claimproof.voice")
MIN_AUDIO_BYTES = 1500  # roughly half a second of Opus; Sarvam STT is billed per minute of audio


class SpeakIn(BaseModel):
    text: str = Field(min_length=1, max_length=5000)
    language: str = "en-IN"


@router.post("/transcribe")
async def transcribe(file: UploadFile = File(...), language: str = Form("auto")) -> dict:
    stt = get_server_stt()
    if stt is None:
        raise HTTPException(503, "Server speech-to-text not configured (SARVAM_API_KEY not set); use browser voice.")
    audio = await file.read()
    if len(audio) > 10 * 1024 * 1024:
        raise HTTPException(413, "Recording too long")
    if len(audio) < MIN_AUDIO_BYTES:
        # Too short to hold speech (accidental tap): don't pay for a transcription.
        return {"transcript": "", "language": None, "provider": "skipped"}
    try:
        result = await run_in_threadpool(stt.transcribe, audio, file.filename or "speech.webm", file.content_type or "audio/webm", language)
    except STTError as exc:
        log.warning("STT failed: %s", exc)
        raise HTTPException(502, "Speech-to-text failed; falling back to browser voice.") from exc
    return {"transcript": result.transcript, "language": result.language, "provider": result.provider}


@router.post("/speak")
async def speak(body: SpeakIn) -> Response:
    tts = get_server_tts()
    if tts is None:
        raise HTTPException(503, "Server text-to-speech not configured; use browser voice.")
    try:
        audio = await run_in_threadpool(tts.synthesize, body.text, body.language)
    except TTSError as exc:
        log.warning("TTS failed: %s", exc)
        raise HTTPException(502, "Text-to-speech failed; falling back to browser voice.") from exc
    return Response(audio, media_type="audio/wav")
