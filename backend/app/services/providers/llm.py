"""LLM provider layer. The rule-based brain is the default and the fallback for every keyed provider.

Keyed providers (OpenAI, Anthropic, Gemini) are called over plain HTTPS with httpx and asked for a JSON object.
Every response is validated with Pydantic; an invalid or failed call is retried once, then the rule-based result is used.
When a key is set, the LLM does the understanding (intent, values, follow-ups), with the recent conversation as context.
The rule-based parser is the keyless / rate-limited fallback, and also formats values and fills gaps the model left.
Safety guards apply whatever the provider says:
- only canonical field keys survive (unknown keys are dropped);
- every value must carry a snippet, and callers ground snippets against the source text before saving anything;
- a doctor's "yes" only counts if the deterministic yes/no detector also hears a yes, so no model can confirm a clinical field on its own.
"""

from __future__ import annotations

import contextvars

import json
import logging
import re
import time
from typing import Protocol, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from ...config import get_settings
from ...requirements import FIELD_CATALOG
from ...schemas import CoordinatorPlan, DoctorParse, ExtractedValue, ExtractionResult, QAResult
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

    def answer_question(self, question: str, facts: str, language: str = "en") -> QAResult | None: ...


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

COORDINATOR_TASK = """You interpret what the hospital insurance coordinator just said (transcribed speech: expect misheard words, missing punctuation, Hinglish).
Use the conversation so far. If the assistant just asked a question, a short reply ("204", "haan", "Suraksha") is the answer to it.
Intents:
- create_case: open a cashless case for a bed ("create a case for beds 204", "new case bed 2 0 4", "204" right after "Which bed number?")
- provide_info: gives policy number, insurer, stay, cost, diagnosis or other case details
- check_status: is the case ready / what is missing for the pre-auth / case summary
- ask_doctor: send the questions to the treating doctor
- generate_package: generate / prepare the pre-auth form, PDF or package
- approve: the coordinator approves the case
- download_file: download or save a PDF that already exists (the pre-auth package, or the TPA response letter); "download the pdf", "PDF download karo"
- tpa_query: the TPA or insurer raised a query (put the query itself in tpa_query_text)
- fetch_records: read the patient's clinical notes, reports and policy card from the hospital system ("pull the records", "get the reports", "reports nikalo", "sample documents load karo")
- find_patient: find or switch to a patient described instead of numbered ("the one with the cancer", "Mehta's hernia patient", "kidney stone wala patient", "the old lady with the hip fracture")
- answer_question: a question about a patient's details (history, conditions like diabetes or hypertension, diagnosis, findings, reports, doctor, policy, cost, stay), not about readiness ("does the patient in 112 have hypertension?", "since when has she had pain?", "who is the doctor for 305?")
- list_pending_cases, list_doctor_followups, mark_document_attached (a document is attached or received; set document_id), help, unknown
Whenever the patient is described rather than given by bed number (with any intent, e.g. "create a case for the lady with fibroids", "status of the heart patient"), set patient_query to the description and candidate_beds to EVERY matching bed from the admitted-patient list. Match by meaning across languages: cancer = carcinoma, stone/pathri = calculus, heart/dil = coronary, eye/aankh = cataract. Leave bed_number null unless a number was said.
If the assistant just listed patients and asked which one, a reply such as "the first one", "Meena", "the breast one" or "305" is find_patient with candidate_beds = the one chosen bed.
JSON schema: {"intent": ..., "bed_number": string|null, "patient_query": string|null, "candidate_beds": [string], "fields": [{"key","value","snippet"}], "is_correction": bool, "tpa_query_text": string|null,
"document_id": one of [clinical_notes, usg_report, cbc_report, id_proof, policy_card] or null, "icd10_suggestion": string|null}
bed_number is digits only ("bed two zero four" -> "204"). Amounts are plain rupee integers as strings (eighty-five thousand -> "85000"); stay is days as a string.
Fields only for things stated in the utterance itself; snippets must be copied from the utterance, not from earlier turns."""

DOCTOR_TASK = """The treating doctor is answering a question about these fields: {keys}. Awaiting a yes/no to a readback: {awaiting}.
Decide: "answer" (new values), "yes", "no", "correction" (changes a value already given), "skip" (busy / later), or "unclear".
Field meanings: symptom_duration = since when the symptoms started, plus how they progressed (e.g. "Since yesterday evening; pain migrated to right lower abdomen").
medical_justification = the examination findings or reasons the doctor gives for why surgery is needed (e.g. "Rebound tenderness present, guarding present").
past_history = known previous or pre-existing illnesses, or their explicit absence.
Prefer the asked fields when the statement answers them. Keep negations explicit ("guarding absent"). Never write placeholders such as "not stated" or "false": leave the field out.
JSON schema: {{"decision": ..., "values": [{{"key","value","snippet"}}]}}. Only use the listed keys or other canonical clinical keys explicitly stated."""

QA_TASK = """The coordinator asked a question about one patient. Answer ONLY from the facts below (the case fields with their verification status, and the patient's documents).
Never use general medical knowledge to fill gaps. If the facts do not answer the question, set found=false and say only that it is not recorded: never answer "no" or "yes" to something the record is silent on (absence of a mention is not absence of the disease).
Read clinical shorthand: "k/c/o" = known case of, "h/o" = history of; "BP" in a question usually means hypertension.
Answer in one or two short spoken sentences, in {language}. Do not invent sources.
snippet: exact words copied from the facts that support the answer (null when found=false). keys: the case field keys the question is about, from: {keys}.
JSON schema: {{"found": bool, "answer": string, "snippet": string|null, "keys": [string]}}"""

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

# Values whose format the rule parser gets exactly right (policy "SUR-HLT-2026-004512", rupee integers, mock insurer names): when the
# rules read the same key from the same words, their formatting is used.
_FORMAT_KEYS = {"policy_number", "insurer_name", "expected_length_of_stay_days", "estimated_cost_total", "age", "gender"}


def _context_block(context: dict | None) -> str:
    """Conversation context for the model: open case, what the assistant is waiting for, and the last few turns."""
    if not context:
        return ""
    lines = []
    case = context.get("case")
    if case:
        lines.append(f"Open case: bed {case.get('bed')}, {case.get('patient') or 'patient unknown'}, status {case.get('status')}; missing: {', '.join(case.get('missing') or []) or 'nothing'}")
    else:
        lines.append("Open case: none")
    for t in context.get("recent_turns") or []:
        lines.append(f"Coordinator: {t.get('coordinator', '')}")
        if t.get("assistant"):
            lines.append(f"Assistant: {t['assistant']}")
    if context.get("awaiting"):
        lines.append(f"The assistant is waiting for an answer to: {context['awaiting']}")
    out = "Conversation so far:\n" + "\n".join(lines) + "\n\n"
    if context.get("patients"):
        out = "Admitted patients:\n" + "\n".join(context["patients"]) + "\n\n" + out
    return out


def _digits_bed(value: str | None) -> str | None:
    if not value:
        return None
    digits = re.sub(r"\D", "", nlu.words_to_digits(str(value)))
    return digits if 1 <= len(digits) <= 4 else None

# Judgment fields: from documents or the coordinator, the snippet itself must state the thing, not just a related fact
# (e.g. a diagnosis is not a justification for surgery). Rejected values stay missing, so the doctor is asked.
_JUDGMENT_CHECKS = {
    "medical_justification": nlu.extract_justification,
    "symptom_duration": nlu.extract_duration,
    "past_history": nlu.extract_past_history,
}


def _normalize_policy(value: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[\s/]+", "-", value.strip())).upper()


def _merge(primary: list, secondary: list) -> list:
    """`primary` wins per key. A `secondary` value is added only for a new key, and not if it repeats a value already filed under
    another key (seen live: the diagnosis also returned as presenting symptoms)."""
    out = {v.key: v for v in primary}
    for v in secondary:
        if v.key in out or any(nlu.normalize(v.value) == nlu.normalize(o.value) for o in out.values()):
            continue
        out[v.key] = v
    return list(out.values())


def _deduplicate(values: list) -> list:
    """Drop a value that repeats one already filed under another key."""
    return _merge([], values)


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
        plan = self._ask(SYSTEM_RULES, f"{COORDINATOR_TASK}\n\n{_context_block(context)}Utterance:\n{text}", CoordinatorPlan)
        if plan is None:
            return rules
        # Guard rails on the model's reading; the understanding itself is the model's.
        llm_fields = _deduplicate(_clean(plan.fields, check_judgment=True))
        if plan.intent in ("create_case", "provide_info"):
            rule_by_key = {v.key: v for v in rules.fields}
            formatted = [rule_by_key[v.key] if v.key in _FORMAT_KEYS and v.key in rule_by_key else v for v in llm_fields]
            plan.fields = _merge(formatted, rules.fields)
        else:
            plan.fields = []
        plan.bed_number = _digits_bed(plan.bed_number) or rules.bed_number
        plan.candidate_beds = [b for b in (_digits_bed(x) for x in plan.candidate_beds) if b]
        if plan.intent == "load_samples":
            plan.intent = "fetch_records"
        plan.icd10_suggestion = plan.icd10_suggestion or rules.icd10_suggestion
        if plan.intent == "mark_document_attached":
            plan.document_id = plan.document_id or rules.document_id
        if plan.intent == "tpa_query":
            plan.tpa_query_text = plan.tpa_query_text or rules.tpa_query_text or text
        return plan

    def parse_doctor(self, text: str, ask_keys: list[str], awaiting_confirmation: bool, context: dict | None = None) -> DoctorParse:
        rules = self.fallback.parse_doctor(text, ask_keys, awaiting_confirmation, context)
        if rules.decision == "yes":
            self.last_used = "rules"
            return rules  # a plain spoken yes confirms clinical data: deterministic, never model-dependent
        task = DOCTOR_TASK.format(keys=", ".join(ask_keys) or "none", awaiting=awaiting_confirmation)
        parse = self._ask(SYSTEM_RULES, f"{task}\n\nDoctor said:\n{text}", DoctorParse)
        if parse is None:
            return rules
        parse.values = _clean(parse.values, check_judgment=False)  # the doctor's own clinical statement is the source
        if parse.decision == "yes":
            # The model heard a yes the detector didn't, or a "yes, but ..." that carries new values: never confirm on that.
            return rules
        if parse.decision in ("answer", "correction") and not parse.values:
            return rules
        return parse

    def answer_question(self, question: str, facts: str, language: str = "en") -> QAResult | None:
        from ...requirements import FIELD_CATALOG

        task = QA_TASK.format(keys=", ".join(FIELD_CATALOG), language="Hindi, in Devanagari script" if language == "hi" else "English")
        res = self._ask(SYSTEM_RULES, f"{task}\n\nFacts:\n{facts[:14000]}\n\nQuestion:\n{question}", QAResult)
        if res is None:
            return None
        res.keys = [k for k in res.keys if k in FIELD_CATALOG]
        return res

    def extract_document(self, text: str, doc_type: str) -> list[ExtractedValue]:
        rules = self.fallback.extract_document(text, doc_type)
        res = self._ask(SYSTEM_RULES, f"{DOCUMENT_TASK.format(doc_type=doc_type)}\n\nDocument:\n{text[:12000]}", ExtractionResult)
        if res is None:
            return rules
        return _merge(_deduplicate(_clean(res.values, check_judgment=True)), rules)  # the rules fill fields the model missed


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


FORCE_RULES: contextvars.ContextVar[bool] = contextvars.ContextVar("force_rules", default=False)


def get_llm() -> LLMProvider:
    if FORCE_RULES.get():
        return _rules  # agent v2 fell back: the model is unreachable, so v1 must not wait on it again
    s = get_settings()
    key = (s.llm_provider, s.llm_model)
    if key not in _cache:
        _cache[key] = build_llm(s.llm_provider)
    return _cache[key]
