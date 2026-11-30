"""Speech-to-text providers. Browser Web Speech runs client-side; Sarvam AI is the server-side primary when keyed.

Sarvam REST (docs.sarvam.ai, api-reference speech-to-text/transcribe):
POST https://api.sarvam.ai/speech-to-text, header `api-subscription-key`, multipart fields
`file`, `model` (saaras:v4), `mode` (transcribe | codemix | ...), `language_code` (en-IN, hi-IN, or `unknown` = auto-detect).
Response: {"request_id", "transcript", "language_code"}.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from ...config import get_settings

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_STT_MODEL = "saaras:v4"


class STTError(RuntimeError):
    pass


class NotConfigured(STTError):
    pass


@dataclass
class Transcription:
    transcript: str
    language: str | None
    provider: str


def sarvam_stt_params(language: str) -> dict[str, str]:
    """Map the UI language toggle to Sarvam fields. Code-mixed Hindi/English keeps English medical terms in Latin script."""
    if language == "en":
        return {"model": SARVAM_STT_MODEL, "mode": "transcribe", "language_code": "en-IN"}
    if language == "hi":
        return {"model": SARVAM_STT_MODEL, "mode": "codemix", "language_code": "hi-IN"}
    return {"model": SARVAM_STT_MODEL, "mode": "codemix", "language_code": "unknown"}


class SarvamSTT:
    name = "sarvam"

    def __init__(self, api_key: str, *, timeout_s: float = 20.0, transport: httpx.BaseTransport | None = None) -> None:
        if not api_key:
            raise NotConfigured("SARVAM_API_KEY not set")
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.transport = transport

    def transcribe(self, audio: bytes, filename: str, content_type: str, language: str = "auto") -> Transcription:
        if not audio:
            raise STTError("empty audio")
        # Chrome labels recordings "audio/webm;codecs=opus"; Sarvam rejects MIME parameters (seen live), so send the bare type.
        content_type = (content_type or "audio/webm").split(";", 1)[0].strip() or "audio/webm"
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
                res = client.post(
                    SARVAM_STT_URL,
                    headers={"api-subscription-key": self.api_key},
                    data=sarvam_stt_params(language),
                    files={"file": (filename or "speech.webm", audio, content_type or "audio/webm")},
                )
        except httpx.HTTPError as exc:
            raise STTError(f"Sarvam STT unreachable: {exc.__class__.__name__}") from exc
        if res.status_code != 200:
            raise STTError(f"Sarvam STT returned {res.status_code}: {_error_message(res)}")
        body = res.json()
        transcript = (body.get("transcript") or "").strip()
        return Transcription(transcript=transcript, language=body.get("language_code"), provider=self.name)


class GoogleSTT:
    """Optional provider behind the same interface; not wired in the prototype."""

    name = "google"

    def transcribe(self, *_: object, **__: object) -> Transcription:
        raise NotConfigured("Google Speech-to-Text is not configured in this prototype")


class BhashiniSTT:
    """Optional provider behind the same interface; not wired in the prototype."""

    name = "bhashini"

    def transcribe(self, *_: object, **__: object) -> Transcription:
        raise NotConfigured("BHASHINI is not configured in this prototype")


def _error_message(res: httpx.Response) -> str:
    try:
        return str(res.json().get("error", {}).get("message", ""))[:200]
    except ValueError:
        return res.text[:200]


def get_server_stt() -> SarvamSTT | None:
    s = get_settings()
    return SarvamSTT(s.sarvam_api_key, timeout_s=s.provider_timeout_s) if s.sarvam_api_key else None
