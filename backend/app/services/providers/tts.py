"""Text-to-speech providers. Browser speechSynthesis runs client-side; Sarvam AI (Bulbul) is the server-side primary.

Sarvam REST (docs.sarvam.ai, api-reference text-to-speech/convert):
POST https://api.sarvam.ai/text-to-speech, header `api-subscription-key`, JSON
{"text" (1-2500 chars), "language_code" (en-IN | hi-IN | ...), "model": "bulbul:v3", "pace", "speech_sample_rate"}.
Response: {"request_id", "audios": [base64 WAV, ...]}.
"""

from __future__ import annotations

import base64
import re

import httpx

from ...config import get_settings

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_TTS_MODEL = "bulbul:v3"
MAX_CHARS = 2500
SUPPORTED = {"bn-IN", "en-IN", "gu-IN", "hi-IN", "kn-IN", "ml-IN", "mr-IN", "od-IN", "pa-IN", "ta-IN", "te-IN"}


class TTSError(RuntimeError):
    pass


def clip_text(text: str, limit: int = MAX_CHARS) -> str:
    """Respect the API limit, cutting at a sentence boundary when possible."""
    text = re.sub(r"\s+", " ", text).strip().replace("₹", "rupees ")
    if len(text) <= limit:
        return text
    cut = text[:limit]
    idx = max(cut.rfind(". "), cut.rfind("। "), cut.rfind("? "))
    return cut[: idx + 1] if idx > limit // 2 else cut


def sarvam_tts_payload(text: str, language: str) -> dict:
    lang = language if language in SUPPORTED else ("hi-IN" if language.startswith("hi") else "en-IN")
    return {"text": clip_text(text), "language_code": lang, "model": SARVAM_TTS_MODEL, "pace": 1.05, "speech_sample_rate": 22050}


class SarvamTTS:
    name = "sarvam"

    def __init__(self, api_key: str, *, timeout_s: float = 20.0, transport: httpx.BaseTransport | None = None) -> None:
        if not api_key:
            raise TTSError("SARVAM_API_KEY not set")
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.transport = transport

    def synthesize(self, text: str, language: str = "en-IN") -> bytes:
        if not text.strip():
            raise TTSError("empty text")
        try:
            with httpx.Client(timeout=self.timeout_s, transport=self.transport) as client:
                res = client.post(SARVAM_TTS_URL, headers={"api-subscription-key": self.api_key}, json=sarvam_tts_payload(text, language))
        except httpx.HTTPError as exc:
            raise TTSError(f"Sarvam TTS unreachable: {exc.__class__.__name__}") from exc
        if res.status_code != 200:
            raise TTSError(f"Sarvam TTS returned {res.status_code}")
        audios = res.json().get("audios") or []
        if not audios:
            raise TTSError("Sarvam TTS returned no audio")
        return base64.b64decode("".join(audios))


def get_server_tts() -> SarvamTTS | None:
    s = get_settings()
    return SarvamTTS(s.sarvam_api_key, timeout_s=s.provider_timeout_s) if s.sarvam_api_key else None
