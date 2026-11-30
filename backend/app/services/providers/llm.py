"""LLM provider layer. The rule-based brain is the default and the fallback for every keyed provider.

Keyed providers (OpenAI, Anthropic, Gemini) are called over plain HTTPS with httpx and asked for a JSON object.
Every response is validated with Pydantic; an invalid or failed call is retried once, then the rule-based result is used.
The rule-based parser runs first and wins wherever it is confident (intent, every value it finds); the LLM only adds what the rules missed.
Safety guards apply whatever the provider says:
- only canonical field keys survive (unknown keys are dropped);
- every value must carry a snippet, and callers ground snippets against the source text before saving anything;
- a doctor's "yes" only counts if the deterministic yes/no detector also hears a yes, so no model can confirm a clinical field on its own.
"""

from __future__ import annotations

import json
import logging
import re
import time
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


class LLMTimeout(LLMError):
    """The whole call exceeded its deadline. Not retried: the user is waiting on a voice turn."""


class LLMHTTPError(LLMError):
    def __init__(self, name: str, status: int) -> None:
        super().__init__(f"{name} returned HTTP {status}")
        self.status = status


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

    def _post(self, url: str, headers: dict, payload: dict) -> dict:
        """POST with a hard deadline on the whole call.

        httpx timeouts only limit each wait for bytes; gateways such as OpenRouter keep the connection alive while the model thinks,
        so the body is streamed and the deadline is checked as bytes arrive.
        """
        deadline = time.monotonic() + self.timeout_s
        body = bytearray()
        try:
            with self._client() as c, c.stream("POST", url, headers=headers, json=payload) as r:
                for chunk in r.iter_bytes():
                    body.extend(chunk)
                    if time.monotonic() > deadline:
                        raise LLMTimeout(f"{self.name} exceeded {self.timeout_s:.0f}s")
                status = r.status_code
        except httpx.TimeoutException as exc:
            raise LLMTimeout(f"{self.name} timed out") from exc
        if time.monotonic() > deadline:
            raise LLMTimeout(f"{self.name} exceeded {self.timeout_s:.0f}s")
        if status != 200:
            raise LLMHTTPError(self.name, status)
        return json.loads(bytes(body))

    def complete_json(self, system: str, user: str) -> str:  # pragma: no cover - overridden
        raise NotImplementedError


class OpenAIChat(_JSONChat):
    name = "openai"

    def __init__(self, *a, base_url: str = "https://api.openai.com/v1", reasoning: str = "off", **kw) -> None:
        super().__init__(*a, **kw)
        self.base_url = base_url.rstrip("/")
        # OpenRouter's unified `reasoning` switch. Thinking models spend 10-20 s reasoning about a one-line extraction, too slow for voice.
        # Other OpenAI-compatible servers may reject unknown parameters, so it is only sent to OpenRouter.
        self.extra = {"reasoning": {"enabled": False}} if reasoning == "off" and "openrouter.ai" in self.base_url else {}

    def complete_json(self, system: str, user: str) -> str:
        data = self._post(
            f"{self.base_url}/chat/completions",
            {"Authorization": f"Bearer {self.api_key}"},
            {"model": self.model, "temperature": 0, "response_format": {"type": "json_object"}, "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}], **self.extra},
        )
        return data["choices"][0]["message"]["content"]


class AnthropicChat(_JSONChat):
    name = "anthropic"

    def complete_json(self, system: str, user: str) -> str:
        data = self._post(
            "https://api.anthropic.com/v1/messages",
            {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
            {"model": self.model, "max_tokens": 1500, "temperature": 0, "system": system, "messages": [{"role": "user", "content": user}]},
        )
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")


class GeminiChat(_JSONChat):
    name = "gemini"

    def complete_json(self, system: str, user: str) -> str:
        data = self._post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            {"x-goog-api-key": self.api_key},
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
            },
        )
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts)


def _parse_json(raw: str, model: type[T]) -> T:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise LLMError("no JSON object in response")
    return model.model_validate(json.loads(m.group(0)))


# ---------- guarded provider ----------

# Rule intents are precise regexes; only these weak outcomes let the LLM decide the intent.
_WEAK_RULE_INTENTS = {"unknown", "help", "provide_info"}

# Judgment fields: from documents or the coordinator, the snippet itself must state the thing, not just a related fact
# (e.g. a diagnosis is not a justification for surgery). Rejected values stay missing, so the doctor is asked.
_JUDGMENT_CHECKS = {
    "medical_justification": nlu.extract_justification,
    "symptom_duration": nlu.extract_duration,
    "past_history": nlu.extract_past_history,
}


def _normalize_policy(value: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[\s/]+", "-", value.strip())).upper()


def _merge(rule_values: list, llm_values: list) -> list:
    """Rules win per key. An LLM value is added only for a new key, and not if it repeats a value already filed under another key
    (e.g. the diagnosis also returned as presenting symptoms)."""
    out = {v.key: v for v in rule_values}
    for v in llm_values:
        if v.key in out or any(nlu.normalize(v.value) == nlu.normalize(o.value) for o in out.values()):
            continue
        out[v.key] = v
    return list(out.values())


def _clean(values: list, *, check_judgment: bool) -> list:
    out = []
    for v in values:
        if v.key not in FIELD_CATALOG or not v.value.strip() or not v.snippet.strip():
            continue
        check = _JUDGMENT_CHECKS.get(v.key)
        if check_judgment and check and check(v.snippet) is None:
            log.info("dropped %s from LLM: snippet does not state it", v.key)
            continue
        if v.key == "policy_number":
            v.value = _normalize_policy(v.value)
        out.append(v)
    return out


class GuardedLLM:
    """A keyed LLM behind validation, one retry, safety filters and a rule-based fallback."""

    def __init__(self, chat: _JSONChat, fallback: RuleBasedLLM | None = None) -> None:
        self.chat = chat
        self.name = chat.name
        self.model = chat.model
        self.fallback = fallback or RuleBasedLLM()
        self.last_used: str = self.name
        self.cooldown_until = 0.0  # after a rate limit, skip the provider for a while instead of paying a round-trip per turn

    COOLDOWN_S = 60.0

    def _ask(self, system: str, user: str, model: type[T]) -> T | None:
        if time.monotonic() < self.cooldown_until:
            self.last_used = "rules"
            return None
        for attempt in (1, 2):
            try:
                result = _parse_json(self.chat.complete_json(system, user), model)
                self.last_used = self.name
                return result
            except (LLMTimeout, LLMHTTPError, httpx.HTTPError) as exc:
                # Transport problems are not retried: the user is waiting on a voice turn.
                if isinstance(exc, LLMHTTPError) and exc.status == 429:
                    self.cooldown_until = time.monotonic() + self.COOLDOWN_S
                    log.warning("%s rate-limited; using rules for %.0fs", self.name, self.COOLDOWN_S)
                else:
                    log.warning("%s: %s; using rules", self.name, exc)
                break
            except (LLMError, ValidationError, ValueError, KeyError, IndexError, TypeError) as exc:
                # A malformed answer may be a one-off: retry once.
                log.warning("%s attempt %d returned an invalid answer: %s", self.name, attempt, exc.__class__.__name__)
        self.last_used = "rules"
        return None

    def parse_coordinator(self, text: str, context: dict | None = None) -> CoordinatorPlan:
        rules = self.fallback.parse_coordinator(text, context)
        confident = rules.intent not in _WEAK_RULE_INTENTS
        if confident and rules.intent not in ("create_case",):
            self.last_used = "rules"
            return rules  # e.g. "generate the pre-auth form", "yes", "ask the doctor": no model call, no latency
        plan = self._ask(SYSTEM_RULES, f"{COORDINATOR_TASK}\n\nUtterance:\n{text}", CoordinatorPlan)
        if plan is None:
            return rules
        if confident:
            plan.intent = rules.intent
        llm_fields = _clean(plan.fields, check_judgment=True)
        plan.fields = _merge(rules.fields, llm_fields) if plan.intent in ("create_case", "provide_info") else []
        plan.bed_number = rules.bed_number or plan.bed_number
        plan.is_correction = plan.is_correction or rules.is_correction
        plan.icd10_suggestion = rules.icd10_suggestion or plan.icd10_suggestion
        if plan.intent == "mark_document_attached":
            plan.document_id = rules.document_id or plan.document_id
        if plan.intent == "tpa_query":
            plan.tpa_query_text = rules.tpa_query_text or plan.tpa_query_text
        return plan

    def parse_doctor(self, text: str, ask_keys: list[str], awaiting_confirmation: bool, context: dict | None = None) -> DoctorParse:
        rules = self.fallback.parse_doctor(text, ask_keys, awaiting_confirmation, context)
        if rules.decision in ("yes", "no", "skip"):
            self.last_used = "rules"
            return rules  # confirmation decisions stay deterministic
        task = DOCTOR_TASK.format(keys=", ".join(ask_keys) or "none", awaiting=awaiting_confirmation)
        parse = self._ask(SYSTEM_RULES, f"{task}\n\nDoctor said:\n{text}", DoctorParse)
        if parse is None:
            return rules
        llm_values = _clean(parse.values, check_judgment=False)  # the doctor's own clinical statement is the source
        if rules.values:
            rules.values = _merge(rules.values, llm_values)
            return rules
        parse.values = llm_values
        # Confirmation is safety-critical: a "yes" must be audible to the deterministic detector too.
        if parse.decision == "yes" and nlu.yes_no(text) != "yes":
            return rules
        if parse.decision in ("answer", "correction") and not parse.values:
            return rules
        return parse

    def extract_document(self, text: str, doc_type: str) -> list[ExtractedValue]:
        rules = self.fallback.extract_document(text, doc_type)
        res = self._ask(SYSTEM_RULES, f"{DOCUMENT_TASK.format(doc_type=doc_type)}\n\nDocument:\n{text[:12000]}", ExtractionResult)
        if res is None:
            return rules
        return _merge(rules, _clean(res.values, check_judgment=True))


_rules = RuleBasedLLM()
_cache: dict[tuple, LLMProvider] = {}


def build_llm(provider: str, transport: httpx.BaseTransport | None = None) -> LLMProvider:
    s = get_settings()
    kw = {"timeout_s": s.llm_timeout_s, "transport": transport}
    if provider == "openai":
        return GuardedLLM(OpenAIChat(s.openai_api_key, s.openai_model, base_url=s.openai_base_url, reasoning=s.llm_reasoning, **kw))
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
