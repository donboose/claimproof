"""Environment-driven settings. Every key is optional; the app runs in demo mode without any of them."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DEFAULT_DATABASE_URL = "postgresql+psycopg://claimproof:claimproof@db:5432/claimproof"

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-5-5",
    "gemini": "gemini-2.5-flash",
}


def _env(name: str) -> str:
    """Read an env var, treating placeholder values from .env.example as unset."""
    value = os.environ.get(name, "").strip()
    if value.lower().startswith("your-"):
        return ""
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str
    llm_provider_requested: str
    openai_api_key: str
    openai_model: str
    openai_base_url: str
    anthropic_api_key: str
    anthropic_model: str
    gemini_api_key: str
    gemini_model: str
    sarvam_api_key: str
    google_stt_api_key: str
    bhashini_user_id: str
    bhashini_api_key: str
    static_dir: Path
    data_dir: Path
    provider_timeout_s: float = 20.0
    llm_timeout_s: float = 20.0
    llm_reasoning: str = "off"
    agent_version: str = "v2"  # "v2": tool-calling agent when a model key is set; "v1": the intent router
    fallback_model: str = ""  # second model on the same OpenAI-compatible endpoint, tried when the primary fails
    agent_deadline_s: float = 15.0  # whole-turn budget for the v2 agent loop
    extra: dict = field(default_factory=dict)

    @property
    def llm_provider(self) -> str:
        """Resolve the active LLM provider: explicit choice if its key exists, else first keyed, else rules."""
        keys = {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "gemini": self.gemini_api_key,
        }
        requested = self.llm_provider_requested
        if requested == "rules":
            return "rules"
        if requested in keys and keys[requested]:
            return requested
        for name, key in keys.items():
            if key:
                return name
        return "rules"

    @property
    def llm_model(self) -> str:
        return {
            "openai": self.openai_model,
            "anthropic": self.anthropic_model,
            "gemini": self.gemini_model,
        }.get(self.llm_provider, "rule-based")

    @property
    def voice_provider(self) -> str:
        return "sarvam" if self.sarvam_api_key else "browser"

    @property
    def demo_mode(self) -> bool:
        return self.llm_provider == "rules" and self.voice_provider == "browser"


def _float_env(name: str, default: float) -> float:
    try:
        value = float(_env(name) or default)
    except ValueError:
        return default
    return value if value > 0 else default


@lru_cache
def get_settings() -> Settings:
    root = Path(__file__).resolve().parent.parent
    return Settings(
        database_url=_env("DATABASE_URL") or DEFAULT_DATABASE_URL,
        llm_provider_requested=(_env("LLM_PROVIDER") or "auto").lower(),
        openai_api_key=_env("OPENAI_API_KEY"),
        openai_model=_env("OPENAI_MODEL") or DEFAULT_MODELS["openai"],
        openai_base_url=(_env("OPENAI_BASE_URL") or "https://api.openai.com/v1").rstrip("/"),
        anthropic_api_key=_env("ANTHROPIC_API_KEY"),
        anthropic_model=_env("ANTHROPIC_MODEL") or DEFAULT_MODELS["anthropic"],
        gemini_api_key=_env("GEMINI_API_KEY"),
        gemini_model=_env("GEMINI_MODEL") or DEFAULT_MODELS["gemini"],
        sarvam_api_key=_env("SARVAM_API_KEY"),
        google_stt_api_key=_env("GOOGLE_STT_API_KEY"),
        bhashini_user_id=_env("BHASHINI_USER_ID"),
        bhashini_api_key=_env("BHASHINI_API_KEY"),
        static_dir=Path(_env("STATIC_DIR") or root / "static"),
        data_dir=Path(_env("DATA_DIR") or root / "data"),
        llm_timeout_s=_float_env("LLM_TIMEOUT_S", 20.0),
        llm_reasoning="on" if (_env("LLM_REASONING") or "off").lower() in ("on", "true", "1") else "off",
        agent_version="v1" if (_env("AGENT_VERSION") or "v2").lower() == "v1" else "v2",
        fallback_model=_env("FALLBACK_MODEL"),
        agent_deadline_s=_float_env("AGENT_DEADLINE_S", 15.0),
    )


def provider_status(settings: Settings | None = None) -> dict:
    """Summary used by GET /api/system/status and the UI badges."""
    s = settings or get_settings()
    llm = s.llm_provider
    voice = s.voice_provider
    return {
        "demo_mode": s.demo_mode,
        "llm": {
            "provider": llm,
            "model": s.llm_model,
            "label": "LLM: Rule-based demo" if llm == "rules" else f"LLM: {s.llm_model}",
            "key_set": llm != "rules",
        },
        "stt": {
            "provider": voice,
            "label": "STT: Sarvam AI" if voice == "sarvam" else "STT: Browser (demo)",
            "server_side": voice == "sarvam",
        },
        "tts": {
            "provider": voice,
            "label": "TTS: Sarvam AI" if voice == "sarvam" else "TTS: Browser (demo)",
            "server_side": voice == "sarvam",
        },
        "voice_label": "Voice: Sarvam AI" if voice == "sarvam" else "Voice: Browser (demo mode)",
        "optional": {
            "google_stt": "configured (not wired)" if s.google_stt_api_key else "not configured",
            "bhashini": "configured (not wired)" if (s.bhashini_api_key and s.bhashini_user_id) else "not configured",
            "telephony": "not configured (simulated doctor console)",
        },
        "database": "postgresql" if s.database_url.startswith("postgresql") else "sqlite",
    }
