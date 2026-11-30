"""Finding patients by description and reading their hospital records, all by voice (keyless rules mode)."""

from __future__ import annotations

from app.tests.test_flow import fields, say


def test_the_one_with_the_cancer_lists_both_and_picks_by_order(client):
    j = say(client, "the one with the cancer")
    assert j["intent"] == "find_patient" and j["awaiting_confirmation"]
    assert "Meena Shah" in j["reply"] and "Suresh Iyer" in j["reply"] and "Which one" in j["reply"]
    assert [c["bed"] for c in j["data"]["candidates"]] == ["305", "404"]
    j = say(client, "the first one")
    assert "Bed 305 is Meena Shah, 58, carcinoma left breast" in j["reply"] and "no cashless case yet" in j["reply"] and j["awaiting_confirmation"]
    j = say(client, "yes")
    assert j["case_id"] and "Created a cashless case for bed 305" in j["reply"]
    assert "hospital system has the clinical note" in j["reply"] and j["awaiting_confirmation"]
    cid = j["case_id"]
    j = say(client, "haan")
    f = fields(client, cid)
    assert f["policy_number"]["value"] == "ACM-TPA-90417-01"
    assert f["provisional_diagnosis"]["value"].startswith("Carcinoma left breast")
    assert f["investigation_findings"]["value"].startswith("Histopathology")
    assert client.get(f"/api/cases/{cid}").json()["insurer_id"] == "acme_health_tpa"
    assert "doctor" in j["reply"].lower()


def test_choice_by_name_or_detail(client):
    say(client, "cancer wala patient")
    j = say(client, "Suresh")
    assert "bed 404" in j["reply"].lower()
    say(client, "the one with the cancer")
    j = say(client, "the breast one")
    assert "bed 305" in j["reply"].lower()


def test_described_patient_with_open_case_switches_to_it(client):
    j = say(client, "status of the patient with gall bladder stones")
    seeded = client.get("/api/cases").json()
    c112 = next(c for c in seeded if c["bed_number"] == "112")
    assert j["case_id"] == c112["id"] and "112" in j["reply"]


def test_unknown_description_says_so(client):
    j = say(client, "find the patient with malaria")
    assert j["intent"] == "find_patient" and "couldn't find" in j["reply"]


def test_bed_without_case_offers_to_create(client):
    j = say(client, "fetch the records for bed 402")
    assert "Arjun Reddy" in j["reply"] and "no cashless case yet" in j["reply"]
    j = say(client, "yes")
    assert j["case_id"] and "Created a cashless case for bed 402" in j["reply"]


def test_no_reply_asks_to_click(client):
    j = say(client, "Create a cashless case for bed 210")
    cid = j["case_id"]
    j2 = say(client, "Policy number SUR HLT 2026 007731, Suraksha Insurance, estimate one lakh twenty thousand, stay two days", cid)
    for r in (j["reply"], j2["reply"]):
        assert "click" not in r.lower() and "upload" not in r.lower()
    assert "fetch the records" in j2["reply"]


def test_question_about_history_is_answered_not_a_status_dump(client):
    j = say(client, "Does the patient in bed 112 have any diseases like hypertension?")
    assert j["intent"] == "answer_question"
    reply = j["reply"]
    assert "not ready" not in reply and "fetch the records" not in reply
    assert "Past history is not recorded for bed 112" in reply
    assert "skipped this question earlier" in reply and j["awaiting_confirmation"]
    j = say(client, "yes")
    assert "contacted" in j["reply"] and "again" in j["reply"]


def test_question_answered_from_confirmed_field(client):
    j = say(client, "since when has the patient in bed 307 had symptoms?")
    assert j["intent"] == "answer_question" and "6 months" in j["reply"] and "confirmed by the doctor" in j["reply"]


def test_question_about_bed_without_case_uses_hospital_records(client):
    j = say(client, "does the patient in bed 404 have diabetes?")
    assert "type 2 diabetes" in j["reply"] and "not yet confirmed" in j["reply"]
    assert "no cashless case" not in j["reply"]
    j = say(client, "who is the doctor for bed 305?")
    assert "Neha Kapoor" in j["reply"]
