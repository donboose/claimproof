"""LLM provider layer. The rule-based brain is the default and the fallback for every keyed provider.

Keyed providers (OpenAI, Anthropic, Gemini) are called over plain HTTPS with httpx and asked for a JSON object.
Every response is validated with Pydantic; an invalid or failed call is retried once, then the rule-based result is used.
Safety guards apply whatever the provider says:
- only canonical field keys survive (unknown keys are dropped);
- every value must carry a snippet, and callers ground snippets against the source text before saving anything;
- a doctor's "yes" only counts if the deterministic yes/no detector also hears a yes, so no model can confirm a clinical field on its own.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ...config import get_settings
from ...requirements import FIELD_CATALOG
from ...schemas import CoordinatorPlan, DoctorParse, ExtractedValue, ExtractionResult
from .. import nlu
from .rules import RuleBasedLLM

log = logging.getLogger("claimproof.llm")
T = TypeVar("T", bound=BaseModel)


class LLMProvider(Protocol):
    name: str
    model: str

    def parse_coordinator(self, text: str, context: dict | None = None) -> CoordinatorPlan: ...

    def parse_doctor(self, text: str, ask_keys: list[str], awaiting_confirmation: bool, context: dict | None = None) -> DoctorParse: ...

    def extract_document(self, text: str, doc_type: str) -> list[ExtractedValue]: ...


class LLMError(RuntimeError):
    pass


# ---------- prompts ----------

_FIELD_LIST = "\n".join(f"- {k}: {f.label}" for k, f in FIELD_CATALOG.items())

SYSTEM_RULES = f"""You are the language-understanding component of ClaimProof, an insurance-desk assistant for an Indian hospital.
You only extract what is explicitly said. Never invent, infer or complete clinical information. Never make coverage decisions.
Input may be English, Hindi (Devanagari) or Hinglish. Output values in clear English; keep numbers exact.
Every value must include "snippet": the exact words from the input that state it (copy them verbatim, in the input's script).
If a value is not explicitly stated, leave it out. Reply with a single JSON object only, no prose.
Canonical field keys:
{_FIELD_LIST}"""

COORDINATOR_TASK = """Classify the coordinator's utterance and extract stated values.
JSON schema: {"intent": one of [create_case, provide_info, check_status, ask_doctor, generate_package, approve, tpa_query, list_pending_cases, list_doctor_followups, mark_document_attached, help, unknown],
"bed_number": string|null, "fields": [{"key","value","snippet"}], "is_correction": bool, "tpa_query_text": string|null,
"document_id": one of [clinical_notes, usg_report, cbc_report, id_proof, policy_card] or null, "icd10_suggestion": string|null}
Amounts are plain rupee integers as strings (eighty-five thousand -> "85000"); stay is days as a string."""

DOCTOR_TASK = """The treating doctor is answering a question about these fields: {keys}. Awaiting a yes/no to a readback: {awaiting}.
Decide: "answer" (new values), "yes", "no", "correction" (changes a value), "skip" (busy / later), or "unclear".
JSON schema: {{"decision": ..., "values": [{{"key","value","snippet"}}]}}. Only use the listed keys or other canonical clinical keys explicitly stated."""

DOCUMENT_TASK = """Extract case fields from this {doc_type} document. Only values written in the document.
JSON schema: {{"values": [{{"key","value","snippet"}}]}}."""


# ---------- HTTP backends ----------


class _JSONChat:
    name = "base"

    def __init__(self, api_key: str, model: str, *, timeout_s: float = 20.0, transport: httpx.BaseTransport | None = None) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        self.transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(timeout=self.timeout_s, transport=self.transport)

    def complete_json(self, system: str, user: str) -> str:  # pragma: no cover - overridden
        raise NotImplementedError


class OpenAIChat(_JSONChat):
    name = "openai"

    def __init__(self, *a, base_url: str = "https://api.openai.com/v1", **kw) -> None:
        super().__init__(*a, **kw)
        self.base_url = base_url.rstrip("/")

    def complete_json(self, system: str, user: str) -> str:
        with self._client() as c:
            r = c.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"},
                json={"model": self.model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]},
            )
        _raise_for(r, self.name)
        return r.json()["choices"][0]["message"]["content"]


class AnthropicChat(_JSONChat):
    name = "anthropic"

    def complete_json(self, system: str, user: str) -> str:
        with self._client() as c:
            r = c.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                json={"model": self.model, "max_tokens": 1500, "temperature": 0, "system": system, "messages": [{"role": "user", "content": user}]},
            )
        _raise_for(r, self.name)
        return "".join(b.get("text", "") for b in r.json().get("content", []) if b.get("type") == "text")


class GeminiChat(_JSONChat):
    name = "gemini"

    def complete_json(self, system: str, user: str) -> str:
        with self._client() as c:
            r = c.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
                headers={"x-goog-api-key": self.api_key},
                json={
                    "systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
                },
            )
        _raise_for(r, self.name)
        parts = r.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)


def _raise_for(r: httpx.Response, name: str) -> None:
    if r.status_code != 200:
        raise LLMError(f"{name} returned HTTP {r.status_code}")


def _parse_json(raw: str, model: type[T]) -> T:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise LLMError("no JSON object in response")
    return model.model_validate(json.loads(m.group(0)))


# ---------- guarded provider ----------


class GuardedLLM:
    """A keyed LLM behind validation, one retry, safety filters and a rule-based fallback."""

    def __init__(self, chat: _JSONChat, fallback: RuleBasedLLM | None = None) -> None:
        self.chat = chat
        self.name = chat.name
        self.model = chat.model
        self.fallback = fallback or RuleBasedLLM()
        self.last_used: str = self.name

    def _ask(self, system: str, user: str, model: type[T]) -> T | None:
        for attempt in (1, 2):
            try:
                result = _parse_json(self.chat.complete_json(system, user), model)
                self.last_used = self.name
                return result
            except (httpx.HTTPError, LLMError, ValidationError, ValueError, KeyError, IndexError, TypeError) as exc:
                log.warning("%s attempt %d failed: %s", self.name, attempt, exc.__class__.__name__)
        self.last_used = "rules"
        return None

    def parse_coordinator(self, text: str, context: dict | None = None) -> CoordinatorPlan:
        plan = self._ask(SYSTEM_RULES, f"{COORDINATOR_TASK}\n\nUtterance:\n{text}", CoordinatorPlan)
        if plan is None:
            return self.fallback.parse_coordinator(text, context)
        plan.fields = [v for v in plan.fields if v.key in FIELD_CATALOG and v.value.strip() and v.snippet.strip()]
        return plan

    def parse_doctor(self, text: str, ask_keys: list[str], awaiting_confirmation: bool, context: dict | None = None) -> DoctorParse:
        task = DOCTOR_TASK.format(keys=", ".join(ask_keys) or "none", awaiting=awaiting_confirmation)
        parse = self._ask(SYSTEM_RULES, f"{task}\n\nDoctor said:\n{text}", DoctorParse)
        rules = self.fallback.parse_doctor(text, ask_keys, awaiting_confirmation, context)
        if parse is None:
            return rules
        parse.values = [v for v in parse.values if v.key in FIELD_CATALOG and v.value.strip() and v.snippet.strip()]
        # Confirmation is safety-critical: a "yes" must be audible to the deterministic detector too.
        if parse.decision == "yes" and nlu.yes_no(text) != "yes":
            return rules
        if parse.decision in ("answer", "correction") and not parse.values:
            return rules
        return parse

    def extract_document(self, text: str, doc_type: str) -> list[ExtractedValue]:
        res = self._ask(SYSTEM_RULES, f"{DOCUMENT_TASK.format(doc_type=doc_type)}\n\nDocument:\n{text[:12000]}", ExtractionResult)
        if res is None:
            return self.fallback.extract_document(text, doc_type)
        return [v for v in res.values if v.key in FIELD_CATALOG and v.value.strip() and v.snippet.strip()]


_rules = RuleBasedLLM()
_cache: dict[tuple, LLMProvider] = {}


def build_llm(provider: str, transport: httpx.BaseTransport | None = None) -> LLMProvider:
    s = get_settings()
    kw = {"timeout_s": s.provider_timeout_s, "transport": transport}
    if provider == "openai":
        return GuardedLLM(OpenAIChat(s.openai_api_key, s.openai_model, base_url=s.openai_base_url, **kw))
    if provider == "anthropic":
        return GuardedLLM(AnthropicChat(s.anthropic_api_key, s.anthropic_model, **kw))
    if provider == "gemini":
        return GuardedLLM(GeminiChat(s.gemini_api_key, s.gemini_model, **kw))
    return _rules


def get_llm() -> LLMProvider:
    s = get_settings()
    key = (s.llm_provider, s.llm_model)
    if key not in _cache:
        _cache[key] = build_llm(s.llm_provider)
    return _cache[key]
