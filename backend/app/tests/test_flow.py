"""End-to-end demo flow (steps 1–11) through the HTTP API, in demo mode with no keys."""

from __future__ import annotations


def say(client, text: str, case_id: int | None = None) -> dict:
    r = client.post("/api/agent/message", json={"text": text, "case_id": case_id})
    assert r.status_code == 200, r.text
    return r.json()


def doctor(client, text: str, question_id: int | None = None) -> dict:
    r = client.post("/api/doctor/answer", json={"text": text, "question_id": question_id})
    assert r.status_code == 200, r.text
    return r.json()


def fields(client, case_id: int) -> dict[str, dict]:
    d = client.get(f"/api/cases/{case_id}").json()
    return {f["key"]: f for g in d["field_groups"] for f in g["fields"]}


def _setup_through_step5(client) -> tuple[int, dict]:
    j = say(client, "Create a cashless case for bed 204. Patient has acute appendicitis, doctor has recommended surgery.")
    cid = j["case_id"]
    say(client, "Policy number SUR HLT 2026 004512, Suraksha Insurance. Expected stay three days, estimate around eighty-five thousand.", cid)
    client.post(f"/api/cases/{cid}/documents/samples", json={})
    say(client, "Ask the doctor.", cid)
    q = client.get("/api/doctor/queue").json()["open"][0]
    return cid, q


def test_demo_flow_steps_1_to_11(client):
    # 1. create case by voice
    j = say(client, "Create a cashless case for bed 204. Patient has acute appendicitis, doctor has recommended surgery.")
    assert j["intent"] == "create_case" and j["case_id"]
    cid = j["case_id"]
    f = fields(client, cid)
    assert f["patient_name"]["value"] == "Ramesh Kumar"
    assert f["provisional_diagnosis"]["source_type"] == "coordinator_voice"
    assert f["provisional_diagnosis"]["verification_status"] == "stated_unverified"
    assert j["awaiting_confirmation"] and "hospital system has the clinical note" in j["reply"].lower()

    # 2. policy, insurer, stay, estimate
    j = say(client, "Policy number SUR HLT 2026 004512, Suraksha Insurance. Expected stay three days, estimate around eighty-five thousand.", cid)
    f = fields(client, cid)
    assert f["policy_number"]["value"] == "SUR-HLT-2026-004512"
    assert f["expected_length_of_stay_days"]["value"] == "3"
    assert f["estimated_cost_total"]["value"] == "85000"
    assert "please confirm the insurer" not in j["reply"]
    assert client.get(f"/api/cases/{cid}").json()["insurer_id"] == "suraksha_insurance"

    # 3. the hospital records, by voice -> extraction with snippets
    r = say(client, "Fetch the records.", cid)
    assert r["intent"] == "fetch_records"
    f = fields(client, cid)
    for key in ("clinical_findings", "investigation_findings", "proposed_treatment"):
        assert f[key]["source_type"] == "document" and f[key]["source_ref"]["snippet"]
        assert f[key]["verification_status"] == "extracted_unverified"

    # 4. agent says what's missing
    reply = r["reply"].lower()
    assert "symptom duration" in reply and "medical justification" in reply
    assert "cbc report is not attached" in reply
    assert "doctor confirmation" in reply

    # 5. ask the doctor -> question queued, asks only what's missing
    j = say(client, "Ask the doctor.", cid)
    assert j["intent"] == "ask_doctor"
    q = client.get("/api/doctor/queue").json()["open"][0]
    assert q["case_id"] == cid
    assert set(q["field_keys"]) == {"symptom_duration", "medical_justification"}
    assert "clinical_findings" in q["confirm_keys"]

    # 6. doctor answers in Hinglish, readback, yes
    a = doctor(client, "Kal shaam se pain hai, ab right lower side mein shift ho gaya hai. Rebound tenderness hai, guarding bhi hai.", q["id"])
    assert a["status"] == "answered_awaiting_confirmation"
    assert a["proposed_values"]["symptom_duration"].startswith("Since yesterday evening")
    assert "Is that correct" in a["reply"] or "क्या यह सही है" in a["reply"]
    assert fields(client, cid)["symptom_duration"]["verification_status"] == "missing"  # nothing saved before "yes"
    a = doctor(client, "Haan, sahi hai.", q["id"])
    assert a["status"] == "confirmed"
    f = fields(client, cid)
    assert all(f[k]["verification_status"] == "doctor_confirmed" for k in ("symptom_duration", "medical_justification", "clinical_findings", "provisional_diagnosis"))
    assert f["medical_justification"]["source_type"] == "doctor_voice"

    # 7. correction -> readback -> confirm -> audit entry
    a = doctor(client, "Actually, two days, not since yesterday.", q["id"])
    assert a["status"] == "answered_awaiting_confirmation" and a["proposed_values"]["symptom_duration"].startswith("2 days")
    a = doctor(client, "yes", q["id"])  # sent to the old (confirmed) question id: routed to the pending correction
    assert fields(client, cid)["symptom_duration"]["value"].startswith("2 days")
    audit = client.get(f"/api/cases/{cid}/audit").json()
    dur = [e for e in audit if e["field_key"] == "symptom_duration" and e["action"] == "field_set"]
    assert any(e["old_value"].startswith("Since yesterday evening") and e["new_value"].startswith("2 days") for e in dur)

    # 8. readiness: CBC still missing -> mark attached
    j = say(client, "Is the case ready for pre-authorization?", cid)
    assert "not ready" in j["reply"] and "CBC report" in j["reply"]
    j = say(client, "The CBC report is attached", cid)
    assert j["intent"] == "mark_document_attached"
    assert client.get(f"/api/cases/{cid}").json()["status"] == "ready_for_review"

    # 9. generate needs a spoken yes
    j = say(client, "Generate the pre-auth form.", cid)
    assert j["awaiting_confirmation"] and client.get(f"/api/cases/{cid}").json()["package_generated_at"] is None
    j = say(client, "yes", cid)
    assert j["intent"] == "confirm_generate_package"
    pdf = client.get(f"/api/cases/{cid}/package")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF" and len(pdf.content) > 5000

    # 10. TPA query answered from verified data
    j = say(client, "The TPA is asking for additional clinical justification for surgery.", cid)
    assert j["intent"] == "tpa_query"
    assert "rebound tenderness and guarding" in j["reply"] and "drafted" in j["reply"]
    d = client.get(f"/api/cases/{cid}").json()
    assert d["status"] == "query_response_ready"
    tq = d["tpa_queries"][0]
    assert "Rebound tenderness" in tq["response_draft"] and "does not make coverage decisions" in tq["response_draft"]
    assert client.get(f"/api/tpa-queries/{tq['id']}/letter").status_code == 200

    # 11. approve with confirmation
    j = say(client, "I approve this case.", cid)
    assert j["awaiting_confirmation"]
    j = say(client, "haan", cid)
    assert client.get(f"/api/cases/{cid}").json()["status"] == "approved_by_coordinator"
    assert "TPA portal" in j["reply"]


def test_skip_creates_reminder_and_recontact(client):
    cid, q = _setup_through_step5(client)
    a = doctor(client, "baad mein, abhi busy hoon", q["id"])
    assert a["status"] == "skipped"
    convo = client.get(f"/api/agent/conversation?case_id={cid}").json()
    assert any("Would you like me to contact the doctor again" in t["reply"] for t in convo)
    j = say(client, "yes", cid)
    assert j["intent"] == "confirm_contact_doctor_again"
    assert client.get("/api/doctor/queue").json()["open"][0]["status"] == "pending"


def test_changing_confirmed_field_needs_spoken_confirmation(client):
    cid, q = _setup_through_step5(client)
    doctor(client, "Kal shaam se pain hai. Rebound tenderness hai, guarding bhi hai.", q["id"])
    doctor(client, "haan", q["id"])
    j = say(client, "Actually the pain is since 3 days", cid)
    assert j["awaiting_confirmation"]
    assert fields(client, cid)["symptom_duration"]["value"] == "Since yesterday evening"
    j = say(client, "yes", cid)
    f = fields(client, cid)["symptom_duration"]
    assert f["value"] == "3 days" and f["verification_status"] == "stated_unverified"


def test_tpa_pre_existing_query_asks_doctor_then_drafts(client):
    cid, q = _setup_through_step5(client)
    doctor(client, "Kal shaam se pain hai. Rebound tenderness hai, guarding bhi hai.", q["id"])
    doctor(client, "haan", q["id"])
    j = say(client, "TPA has raised a query: clarify whether the condition is related to any pre-existing disease.", cid)
    assert "asked" in j["reply"].lower()
    q2 = client.get("/api/doctor/queue").json()["open"][0]
    assert "past_history" in q2["field_keys"]
    a = doctor(client, "No known pre-existing disease, no diabetes, no hypertension.", q2["id"])
    assert "past_history" in a["proposed_values"]
    doctor(client, "yes", q2["id"])
    d = client.get(f"/api/cases/{cid}").json()
    assert d["tpa_queries"][0]["status"] == "response_ready"
    assert "No known pre-existing disease" in d["tpa_queries"][0]["response_draft"]


def test_generate_refused_when_not_ready(client):
    j = say(client, "Create a cashless case for bed 210")
    j = say(client, "Generate the pre-auth form", j["case_id"])
    assert not j["awaiting_confirmation"] and "can't generate" in j["reply"]


def test_status_and_lists_without_case(client):
    j = say(client, "Which cases are still pending?")
    assert "bed 112" in j["reply"] and "bed 307" in j["reply"] and "bed 118" not in j["reply"]
    j = say(client, "Which doctors do I need to follow up with?")
    assert "Kavita Rao" in j["reply"]


def test_hindi_reply_for_hindi_input(client):
    j = say(client, "बेड 204 का केस बनाओ")
    assert j["language"] == "hi-IN" and "बेड 204" in j["reply"]


def test_system_status_demo_mode(client):
    s = client.get("/api/system/status").json()
    assert s["demo_mode"] is True and s["llm"]["provider"] == "rules" and s["stt"]["provider"] == "browser"


def test_spa_served_and_api_404(client):
    assert client.get("/api/nope").status_code == 404
    assert client.get("/doctor").status_code == 200


def test_download_by_voice(client):
    c307 = next(c for c in client.get("/api/cases").json() if c["bed_number"] == "307")
    j = say(client, "Download the PDF for bed 307.")
    assert j["intent"] == "download_file" and "download" not in j["data"] and "generate the pre-auth form" in j["reply"]  # nothing generated yet, and download never generates
    assert client.get(f"/api/cases/{c307['id']}").json()["package_generated_at"] is None
    say(client, "Generate the pre-auth form for bed 307.")
    assert "say 'download the PDF'" in say(client, "yes", c307["id"])["reply"]
    j = say(client, "PDF download karo", c307["id"])
    dl = j["data"]["download"]
    assert dl["url"] == f"/api/cases/{c307['id']}/package" and dl["filename"].endswith(".pdf") and dl["filename"] in j["reply"]
    r = client.get(dl["url"])
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    j = say(client, "download the TPA response letter", c307["id"])
    assert "download" not in j["data"] and "no TPA response letter" in j["reply"]
    say(client, "The TPA is asking for additional clinical justification for surgery.", c307["id"])
    dl = say(client, "download the TPA reply", c307["id"])["data"]["download"]
    assert dl["filename"].startswith("tpa_response_bed307") and client.get(dl["url"]).content.startswith(b"%PDF")


def test_doctor_yes_with_a_non_clinical_value_saves_it_without_confirming(client):
    """Regression: a doctor's answer that also mentioned the stay crashed on 'yes' (stay needs no doctor confirmation)."""
    from app.db import SessionLocal
    from app.models import Case, DoctorQuestion
    from app.services.doctor_queue import _confirm
    from app.models import ConversationTurn

    cid, q = _setup_through_step5(client)
    with SessionLocal() as db:
        dq = db.get(DoctorQuestion, q["id"])
        dq.proposed_values = {"symptom_duration": "2 months", "expected_length_of_stay_days": "15"}
        dq.status = "answered_awaiting_confirmation"
        turn = ConversationTurn(channel="doctor", case_id=cid, speaker="doctor", transcript="yes")
        db.add(turn)
        db.flush()
        _confirm(db, db.get(Case, cid), dq, turn, "en")
        db.commit()
    f = fields(client, cid)
    assert f["symptom_duration"]["verification_status"] == "doctor_confirmed"
    assert f["expected_length_of_stay_days"]["value"] == "15" and f["expected_length_of_stay_days"]["verification_status"] != "doctor_confirmed"
