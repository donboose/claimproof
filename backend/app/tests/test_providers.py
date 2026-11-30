"""Keyed providers, tested with mocked HTTP only (no live keys were available). Live behaviour is untested."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from app.config import get_settings
from app.services.providers import llm as llmmod
from app.services.providers.llm import AnthropicChat, GeminiChat, GuardedLLM, OpenAIChat
from app.services.providers.stt import SARVAM_STT_URL, SarvamSTT, STTError, sarvam_stt_params
from app.services.providers.tts import SARVAM_TTS_URL, SarvamTTS, TTSError, clip_text


# ---------- Sarvam ----------


def test_sarvam_stt_request_and_response():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("api-subscription-key")
        seen["body"] = req.content
        return httpx.Response(200, json={"request_id": "r1", "transcript": " Kal shaam se pain hai ", "language_code": "hi-IN"})

    stt = SarvamSTT("k-123", transport=httpx.MockTransport(handler))
    res = stt.transcribe(b"RIFFfake", "speech.webm", "audio/webm;codecs=opus", "auto")
    assert b"Content-Type: audio/webm\r\n" in seen["body"] and b"codecs" not in seen["body"]
    assert seen["url"] == SARVAM_STT_URL and seen["key"] == "k-123"
    assert b'name="model"' in seen["body"] and b"saaras:v4" in seen["body"] and b"unknown" in seen["body"] and b'name="file"' in seen["body"]
    assert res.transcript == "Kal shaam se pain hai" and res.language == "hi-IN" and res.provider == "sarvam"


def test_sarvam_stt_language_mapping():
    assert sarvam_stt_params("en")["language_code"] == "en-IN"
    assert sarvam_stt_params("hi") == {"model": "saaras:v4", "mode": "codemix", "language_code": "hi-IN"}


@pytest.mark.parametrize("handler", [
    lambda r: httpx.Response(403, json={"error": {"message": "bad key", "code": "x"}}),
    lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")),
])
def test_sarvam_stt_errors_raise(handler):
    with pytest.raises(STTError):
        SarvamSTT("k", transport=httpx.MockTransport(handler)).transcribe(b"x", "a.webm", "audio/webm")


def test_sarvam_tts_request_and_decode():
    seen = {}
    wav = b"RIFF....WAVEfmt "

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["json"] = json.loads(req.content)
        return httpx.Response(200, json={"request_id": "r", "audios": [base64.b64encode(wav).decode()]})

    out = SarvamTTS("k", transport=httpx.MockTransport(handler)).synthesize("Estimate ₹85,000.", "hi-IN")
    assert out == wav and seen["url"] == SARVAM_TTS_URL
    assert seen["json"]["language_code"] == "hi-IN" and seen["json"]["model"] == "bulbul:v3" and "₹" not in seen["json"]["text"]


def test_sarvam_tts_error_and_clip():
    with pytest.raises(TTSError):
        SarvamTTS("k", transport=httpx.MockTransport(lambda r: httpx.Response(500))).synthesize("hi")
    long = ("This is a sentence. " * 200).strip()
    assert len(clip_text(long)) <= 2500 and clip_text(long).endswith(".")


def test_voice_endpoints_without_key_return_503(client):
    assert client.post("/api/voice/speak", json={"text": "hello"}).status_code == 503
    r = client.post("/api/voice/transcribe", files={"file": ("a.webm", b"x", "audio/webm")})
    assert r.status_code == 503


def test_voice_endpoints_with_mocked_sarvam(client, monkeypatch):
    from app.api import voice as voice_api

    stt = SarvamSTT("k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"transcript": "bed 204", "language_code": "en-IN"})))
    tts = SarvamTTS("k", transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"audios": [base64.b64encode(b"RIFFwav").decode()]})))
    monkeypatch.setattr(voice_api, "get_server_stt", lambda: stt)
    monkeypatch.setattr(voice_api, "get_server_tts", lambda: tts)
    r = client.post("/api/voice/transcribe", files={"file": ("a.webm", b"audio" * 400, "audio/webm")}, data={"language": "en"})
    assert r.json() == {"transcript": "bed 204", "language": "en-IN", "provider": "sarvam"}
    r = client.post("/api/voice/transcribe", files={"file": ("a.webm", b"tiny", "audio/webm")})
    assert r.json()["provider"] == "skipped"  # never sent to the paid API
    r = client.post("/api/voice/speak", json={"text": "hello", "language": "en-IN"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav" and r.content == b"RIFFwav"
    bad = SarvamTTS("k", transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    monkeypatch.setattr(voice_api, "get_server_tts", lambda: bad)
    assert client.post("/api/voice/speak", json={"text": "hello"}).status_code == 502


# ---------- LLM ----------


def _openai_reply(obj) -> httpx.MockTransport:
    content = obj if isinstance(obj, str) else json.dumps(obj)
    return httpx.MockTransport(lambda r: httpx.Response(200, json={"choices": [{"message": {"content": content}}]}))


def test_openai_coordinator_parse_filters_unknown_keys():
    plan = {"intent": "provide_info", "fields": [
        {"key": "policy_number", "value": "SUR-HLT-2026-004512", "snippet": "SUR HLT 2026 004512"},
        {"key": "made_up_field", "value": "x", "snippet": "x"},
    ]}
    g = GuardedLLM(OpenAIChat("k", "gpt-test", transport=_openai_reply(plan)))
    p = g.parse_coordinator("Policy number SUR HLT 2026 004512")
    assert p.intent == "provide_info" and [f.key for f in p.fields] == ["policy_number"] and g.last_used == "openai"


def test_invalid_json_retries_once_then_falls_back_to_rules():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": "sorry, not json"}}]})

    g = GuardedLLM(OpenAIChat("k", "gpt-test", transport=httpx.MockTransport(handler)))
    p = g.parse_coordinator("Create a cashless case for bed 204")
    assert calls["n"] == 2 and g.last_used == "rules"
    assert p.intent == "create_case" and p.bed_number == "204"


def test_llm_yes_needs_deterministic_yes():
    g = GuardedLLM(OpenAIChat("k", "gpt-test", transport=_openai_reply({"decision": "yes", "values": []})))
    assert g.parse_doctor("haan, sahi hai", ["symptom_duration"], True).decision == "yes"
    # The model claims "yes" but the doctor didn't say it: rules decide.
    assert g.parse_doctor("hmm let me think", ["symptom_duration"], True).decision == "unclear"


def test_anthropic_and_gemini_wire_formats():
    seen = {}

    def anth(req):
        seen["anth"] = (req.headers.get("x-api-key"), req.headers.get("anthropic-version"), json.loads(req.content)["model"])
        return httpx.Response(200, json={"content": [{"type": "text", "text": '{"values": [{"key": "provisional_diagnosis", "value": "Acute appendicitis", "snippet": "Imp: Acute appendicitis"}]}'}]})

    def gem(req):
        seen["gem"] = (str(req.url), req.headers.get("x-goog-api-key"))
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": '{"decision": "skip", "values": []}'}]}}]})

    a = GuardedLLM(AnthropicChat("ak", "claude-haiku-5-5", transport=httpx.MockTransport(anth)))
    vals = a.extract_document("Imp: Acute appendicitis", "clinical_notes")
    assert vals[0].key == "provisional_diagnosis" and seen["anth"] == ("ak", "2023-06-01", "claude-haiku-5-5")
    g = GuardedLLM(GeminiChat("gk", "gemini-2.5-flash", transport=httpx.MockTransport(gem)))
    assert g.parse_doctor("hmm", [], False).decision == "skip"  # rules unclear -> the model's skip is used
    assert seen["gem"][0].endswith("/models/gemini-2.5-flash:generateContent") and seen["gem"][1] == "gk"


def test_http_error_falls_back(monkeypatch):
    g = GuardedLLM(AnthropicChat("k", "m", transport=httpx.MockTransport(lambda r: httpx.Response(529))))
    assert g.extract_document("Imp: ? Acute appendicitis", "clinical_notes") is not None and g.last_used == "rules"


def test_get_llm_picks_keyed_provider(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "g-key")
    get_settings.cache_clear()
    llmmod._cache.clear()
    try:
        assert llmmod.get_llm().name == "gemini"
        assert get_settings().demo_mode is False
    finally:
        monkeypatch.delenv("GEMINI_API_KEY")
        get_settings.cache_clear()
        llmmod._cache.clear()
    assert llmmod.get_llm().name == "rules"


# ---------- regressions found testing a live OpenRouter model ----------


class _Trickle(httpx.SyncByteStream):
    """A gateway that keeps the connection alive with whitespace while the model 'thinks'."""

    def __init__(self, chunks: int, delay: float) -> None:
        self.chunks, self.delay = chunks, delay

    def __iter__(self):
        import time

        for _ in range(self.chunks):
            time.sleep(self.delay)
            yield b" "
        yield json.dumps({"choices": [{"message": {"content": '{"intent": "help"}'}}]}).encode()


def test_hard_deadline_covers_keepalive_trickle_and_is_not_retried():
    import time

    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, stream=_Trickle(chunks=20, delay=0.05))

    g = GuardedLLM(OpenAIChat("k", "slow", timeout_s=0.3, transport=httpx.MockTransport(handler)))
    t = time.monotonic()
    p = g.parse_coordinator("Create a cashless case for bed 204")
    assert time.monotonic() - t < 0.8 and calls["n"] == 1
    assert g.last_used == "rules" and p.intent == "create_case"


def test_fast_trickle_within_deadline_still_succeeds():
    g = GuardedLLM(OpenAIChat("k", "ok", timeout_s=2, transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=_Trickle(3, 0.01)))))
    assert g.parse_coordinator("hello").intent == "help" and g.last_used == "openai"


def test_llm_structured_values_use_rules_normalization():
    plan = {"intent": "provide_info", "fields": [
        {"key": "policy_number", "value": "SUR HLT 2026 004512", "snippet": "SUR HLT 2026 004512"},
        {"key": "insurer_name", "value": "Suraksha Insurance", "snippet": "Suraksha Insurance"},
        {"key": "estimated_cost_total", "value": "85,000", "snippet": "eighty-five thousand"},
    ]}
    g = GuardedLLM(OpenAIChat("k", "m", transport=_openai_reply(plan)))
    got = {f.key: f.value for f in g.parse_coordinator("Policy number SUR HLT 2026 004512, Suraksha Insurance. Expected stay three days, estimate around eighty-five thousand.").fields}
    assert got["policy_number"] == "SUR-HLT-2026-004512" and got["insurer_name"] == "Suraksha Insurance (mock)"
    assert got["estimated_cost_total"] == "85000" and got["expected_length_of_stay_days"] == "3"  # stay added from rules
    g = GuardedLLM(OpenAIChat("k", "m", transport=_openai_reply({"intent": "provide_info", "fields": [{"key": "policy_number", "value": "abc 123 / 9", "snippet": "abc 123 9"}]})))
    assert g.parse_coordinator("member id abc 123 9").fields[0].value == "ABC-123-9"


def test_document_diagnosis_is_not_accepted_as_justification():
    vals = {"values": [
        {"key": "provisional_diagnosis", "value": "Acute appendicitis", "snippet": "Imp: ? Acute appendicitis"},
        {"key": "medical_justification", "value": "Acute appendicitis", "snippet": "Imp: ? Acute appendicitis"},
        {"key": "symptom_duration", "value": "unknown", "snippet": "c/o pain abdomen"},
    ]}
    g = GuardedLLM(OpenAIChat("k", "m", transport=_openai_reply(vals)))
    keys = [v.key for v in g.extract_document("Imp: ? Acute appendicitis. c/o pain abdomen", "clinical_notes")]
    assert "provisional_diagnosis" in keys and "medical_justification" not in keys and "symptom_duration" not in keys
    vals = {"values": [{"key": "medical_justification", "value": "Rebound tenderness and guarding", "snippet": "rebound tenderness and guarding present"}]}
    g = GuardedLLM(OpenAIChat("k", "m", transport=_openai_reply(vals)))
    assert "medical_justification" in [v.key for v in g.extract_document("O/E: rebound tenderness and guarding present", "clinical_notes")]


def test_llm_timeout_setting(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_S", "7.5")
    get_settings.cache_clear()
    try:
        assert get_settings().llm_timeout_s == 7.5
        monkeypatch.setenv("LLM_TIMEOUT_S", "nonsense")
        get_settings.cache_clear()
        assert get_settings().llm_timeout_s == 20.0
    finally:
        monkeypatch.delenv("LLM_TIMEOUT_S")
        get_settings.cache_clear()


def test_reasoning_switch_only_sent_to_openrouter():
    seen = []

    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"intent": "help"}'}}]})

    t = httpx.MockTransport(handler)
    GuardedLLM(OpenAIChat("k", "m", base_url="https://openrouter.ai/api/v1", transport=t)).parse_coordinator("hi")
    GuardedLLM(OpenAIChat("k", "m", base_url="https://openrouter.ai/api/v1", reasoning="on", transport=t)).parse_coordinator("hi")
    GuardedLLM(OpenAIChat("k", "m", base_url="http://127.0.0.1:8000/v1", transport=t)).parse_coordinator("hi")
    assert seen[0]["reasoning"] == {"enabled": False}
    assert "reasoning" not in seen[1] and "reasoning" not in seen[2]


def test_llm_understands_with_context_and_guard_rails_apply():
    prompts = []
    replies = iter([
        {"intent": "create_case", "bed_number": None, "fields": []},
        {"intent": "create_case", "bed_number": "204", "fields": []},
        {"intent": "create_case", "bed_number": "bed 204", "fields": [
            {"key": "provisional_diagnosis", "value": "Acute appendicitis", "snippet": "acute appendicitis"},
            {"key": "presenting_symptoms", "value": "acute appendicitis", "snippet": "acute appendicitis"},
            {"key": "policy_number", "value": "SUR HLT 2026 004512", "snippet": "SUR HLT 2026 004512"},
        ]},
        {"intent": "generate_package", "fields": []},
    ])

    def handler(req):
        prompts.append(json.loads(req.content)["messages"][1]["content"])
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(next(replies))}}]})

    g = GuardedLLM(OpenAIChat("k", "m", transport=httpx.MockTransport(handler)))
    g.parse_coordinator("create a cashless case")
    ctx = {"case": None, "recent_turns": [{"coordinator": "create a cashless case", "assistant": "Sure. Which bed number is the patient in?"}], "awaiting": "Which bed number is the patient in?"}
    p = g.parse_coordinator("204", ctx)
    assert p.intent == "create_case" and p.bed_number == "204"
    assert "Which bed number is the patient in?" in prompts[1] and "Coordinator: create a cashless case" in prompts[1]
    p = g.parse_coordinator("Create a cashless case for beds 204, acute appendicitis, policy number SUR HLT 2026 004512")
    got = {f.key: f.value for f in p.fields}
    assert p.bed_number == "204" and got["policy_number"] == "SUR-HLT-2026-004512"  # rule formatting
    assert "presenting_symptoms" not in got  # same value under a second key is dropped
    assert g.parse_coordinator("form bana do").intent == "generate_package"  # the model's understanding is used


def test_doctor_llm_values_used_but_yes_stays_deterministic():
    body = {"decision": "answer", "values": [
        {"key": "symptom_duration", "value": "2 days", "snippet": "two days"},
        {"key": "clinical_findings", "value": "Tenderness in RIF", "snippet": "tenderness in RIF"},
    ]}
    g = GuardedLLM(OpenAIChat("k", "m", transport=_openai_reply(body)))
    got = {v.key: v.value for v in g.parse_doctor("Two days, and tenderness in RIF", ["symptom_duration"], False).values}
    assert got == {"symptom_duration": "2 days", "clinical_findings": "Tenderness in RIF"}
    # "yes, but ..." with new values must never become a confirmation, whatever the model says.
    g = GuardedLLM(OpenAIChat("k", "m", transport=_openai_reply({"decision": "yes", "values": []})))
    p = g.parse_doctor("yes but it was two days, not since yesterday", ["symptom_duration"], True)
    assert p.decision == "correction" and p.values[0].value.startswith("2 days")


def test_rate_limit_is_not_retried_and_starts_cooldown():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    g = GuardedLLM(OpenAIChat("k", "m", transport=httpx.MockTransport(handler)))
    assert g.parse_coordinator("Create a cashless case for bed 204").intent == "create_case"
    assert calls["n"] == 1 and g.last_used == "rules"
    g.parse_coordinator("Create a cashless case for bed 112")
    assert calls["n"] == 1  # cooling down: no round-trip
    g.cooldown_until = 0
    g.parse_coordinator("Create a cashless case for bed 112")
    assert calls["n"] == 2


def test_server_error_not_retried_but_invalid_answer_is():
    counts = {"5xx": 0, "bad": 0}

    def five(req):
        counts["5xx"] += 1
        return httpx.Response(503)

    def bad(req):
        counts["bad"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"intent": 42}'}}]})

    GuardedLLM(OpenAIChat("k", "m", transport=httpx.MockTransport(five))).parse_coordinator("Create a cashless case for bed 204")
    GuardedLLM(OpenAIChat("k", "m", transport=httpx.MockTransport(bad))).parse_coordinator("Create a cashless case for bed 204")
    assert counts == {"5xx": 1, "bad": 2}
