"""Real speech is messy: misheard words, numbers read out digit by digit, Hindi numerals, short follow-up answers."""

from __future__ import annotations

import pytest

from app.services import nlu
from app.tests.test_flow import fields, say


@pytest.mark.parametrize("text,bed", [
    ("create a cashless case for beds 204", "204"),
    ("Create a cashless case for bed 2 0 4", "204"),
    ("new case bed number two zero four", "204"),
    ("cashless case for bed two hundred and four", "204"),
    ("bed no. 204 ka case banao", "204"),
    ("बेड २०४ का केस बनाओ", "204"),
    ("बेड दो सौ चार का केस बनाओ", "204"),
    ("bed 204 patient 34 years", "204"),
    ("create a cashless case for the patient in bad two oh four", "204"),
    ("bet number 204", "204"),
])
def test_bed_number_variants(text, bed):
    assert nlu.extract_bed(text) == bed


@pytest.mark.parametrize("text,num", [("204", "204"), ("two zero four", "204"), ("it's 204", "204"), ("दो सौ चार", "204"), ("2 0 4.", "204"), ("Which cases are still pending?", None)])
def test_bare_number(text, num):
    assert nlu.bare_number(text) == num


def test_follow_up_bed_answer_completes_the_request(client):
    j = say(client, "create a cashless case, patient has dengue")
    assert "Which bed number" in j["reply"] and j["awaiting_confirmation"]  # mic reopens for the answer
    j = say(client, "204")
    assert j["intent"] == "create_case" and j["case_id"]
    f = fields(client, j["case_id"])
    assert f["patient_name"]["value"] == "Ramesh Kumar"
    assert f["provisional_diagnosis"]["value"].lower().startswith("dengue")  # kept from the first turn


def test_described_patient_new_case_is_confirmed_first(client):
    j = say(client, "create a cashless case, patient has acute appendicitis")
    assert "Do you mean bed 204, Ramesh Kumar" in j["reply"] and j["awaiting_confirmation"] and not j["case_id"]
    j = say(client, "yes")
    assert j["intent"] == "create_case" and j["case_id"]
    assert fields(client, j["case_id"])["provisional_diagnosis"]["value"].lower().startswith("acute appendicitis")


def test_follow_up_can_be_replaced_by_a_new_instruction(client):
    say(client, "create a cashless case")
    j = say(client, "Which cases are still pending?")
    assert j["intent"] == "list_pending_cases" and "bed 112" in j["reply"]


def test_stray_number_asks_before_acting(client):
    j = say(client, "204")
    assert "Did you mean bed 204" in j["reply"] and j["awaiting_confirmation"] and j["case_id"] is None
    j = say(client, "haan")
    assert j["case_id"] and fields(client, j["case_id"])["patient_name"]["value"] == "Ramesh Kumar"


def test_the_reported_conversation(client):
    # Exactly what happened live: "beds" was not understood, then the bare "204" was ignored.
    j = say(client, "create a cashless case for beds 204")
    assert j["intent"] == "create_case" and j["case_id"]


def test_agent_gives_the_llm_the_conversation(client, monkeypatch):
    from app.services import agent
    from app.services.providers.rules import RuleBasedLLM

    seen = []

    class Recorder(RuleBasedLLM):
        def parse_coordinator(self, text, context=None):
            seen.append(context)
            return super().parse_coordinator(text, context)

    monkeypatch.setattr(agent, "get_llm", lambda: Recorder())
    j = say(client, "Create a cashless case for bed 204")
    say(client, "what's missing?", j["case_id"])
    ctx = seen[-1]
    assert ctx["case"]["bed"] == "204" and "policy number" in " ".join(ctx["case"]["missing"]).lower()
    assert ctx["recent_turns"][-1]["coordinator"] == "Create a cashless case for bed 204" and ctx["recent_turns"][-1]["assistant"]


def test_oh_and_bad_only_in_number_context():
    assert nlu.words_to_digits("oh, the patient is in pain") == "oh, the patient is in pain"
    assert nlu.extract_bed("that was a bad night for the patient") is None
