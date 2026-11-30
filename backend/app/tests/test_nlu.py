import pytest

from app.services import nlu
from app.services.providers.rules import RuleBasedLLM, classify_intent, extract_document_rules
from app.seed.demo import sample_text


@pytest.mark.parametrize(
    "text,intent",
    [
        ("Create a cashless case for bed 204", "create_case"),
        ("bed 204 ke liye cashless case banao", "create_case"),
        ("बेड 204 का केस बनाओ", "create_case"),
        ("Is the case ready for pre-authorization?", "check_status"),
        ("case mein kya bacha hai", "check_status"),
        ("incomplete kyun hai", "check_status"),
        ("Ask the doctor.", "ask_doctor"),
        ("doctor se poochho", "ask_doctor"),
        ("Generate the pre-auth form.", "generate_package"),
        ("form bana do", "generate_package"),
        ("The TPA is asking for additional clinical justification for surgery.", "tpa_query"),
        ("TPA ki query aayi hai CBC ke liye", "tpa_query"),
        ("Which cases are still pending?", "list_pending_cases"),
        ("Which doctors do I need to follow up with?", "list_doctor_followups"),
        ("Mark the CBC report as attached", "mark_document_attached"),
        ("I approve this case", "approve"),
        ("haan", "yes"),
        ("nahi", "no"),
    ],
)
def test_intents(text, intent):
    assert classify_intent(text) == intent


def test_coordinator_values_english_and_number_words():
    plan = RuleBasedLLM().parse_coordinator("Policy number SUR HLT 2026 004512, Suraksha Insurance. Expected stay three days, estimate around eighty-five thousand.")
    vals = {v.key: v.value for v in plan.fields}
    assert vals["policy_number"] == "SUR-HLT-2026-004512"
    assert vals["insurer_name"] == "Suraksha Insurance (mock)"
    assert vals["expected_length_of_stay_days"] == "3"
    assert vals["estimated_cost_total"] == "85000"
    assert "symptom_duration" not in vals  # "three days" of stay is not a symptom duration


def test_hinglish_amounts_and_stay():
    vals = {v.key: v.value for v in RuleBasedLLM().parse_coordinator("teen din ka stay, kharcha pachasi hazaar").fields}
    assert vals == {"expected_length_of_stay_days": "3", "estimated_cost_total": "85000"}


def test_lakh_and_inr_format():
    assert nlu.parse_amount("1.2 lakh") == 120000
    assert nlu.format_inr(85000) == "₹85,000"
    assert nlu.format_inr(120000) == "₹1,20,000"


@pytest.mark.parametrize(
    "text,expected",
    [
        ("Kal shaam se pain hai, ab right lower side mein shift ho gaya hai", "Since yesterday evening"),
        ("pain since 2 days", "2 days"),
        ("do din se dard hai", "2 days"),
        ("Actually, two days, not since yesterday.", "2 days"),
        ("Actually not two days, three days", "3 days"),
        ("nahi, teen din", "3 days"),
        ("do din nahi, teen din se", "3 days"),
    ],
)
def test_duration_and_corrections(text, expected):
    assert nlu.extract_duration(text).value == expected


def test_doctor_parse_answer_then_yes_then_correction():
    brain = RuleBasedLLM()
    ans = brain.parse_doctor("Kal shaam se pain hai, ab right lower side mein shift ho gaya hai. Rebound tenderness hai, guarding bhi hai.", ["symptom_duration", "medical_justification"], False)
    vals = {v.key: v.value for v in ans.values}
    assert ans.decision == "answer"
    assert vals["symptom_duration"] == "Since yesterday evening; pain migrated to right lower abdomen"
    assert vals["medical_justification"] == "Rebound tenderness present, guarding present"
    assert brain.parse_doctor("Haan, sahi hai.", [], True).decision == "yes"
    assert brain.parse_doctor("हाँ सही है", [], True).decision == "yes"
    assert brain.parse_doctor("baad mein", [], False).decision == "skip"
    corr = brain.parse_doctor("Actually, two days, not since yesterday.", [], True)
    assert corr.decision == "correction" and corr.values[0].value == "2 days"


def test_negated_findings_are_not_justification():
    assert nlu.extract_justification("guarding nahi hai, rebound bhi nahi") is None
    assert nlu.extract_justification("rebound tenderness hai, guarding nahi hai").value == "Rebound tenderness present, no guarding"


def test_language_detection():
    assert nlu.detect_language("Kal shaam se pain hai, ab right lower side mein shift ho gaya hai") == "hi"
    assert nlu.detect_language("डॉक्टर से पूछो") == "hi"
    assert nlu.detect_language("Is the case ready for pre-authorization?") == "en"


def test_grounding_rejects_invented_snippets():
    src = "O/E: Temp 100.2F. P/A soft, tenderness RIF."
    assert nlu.ground("tenderness RIF", src)
    assert nlu.ground("p/a soft tenderness rif", src)  # normalized
    assert not nlu.ground("rebound tenderness and guarding", src)
    assert not nlu.ground("", src)


def test_document_rules_on_sample_note_are_grounded():
    note = sample_text("clinical_note")
    values = {v.key: v for v in extract_document_rules(note, "clinical_note")}
    assert {"presenting_symptoms", "clinical_findings", "provisional_diagnosis", "proposed_treatment", "procedure_name", "treating_doctor"} <= set(values)
    assert "symptom_duration" not in values and "medical_justification" not in values  # deliberately absent from the note
    for v in values.values():
        assert nlu.ground(v.snippet, note), v
    usg = {v.key: v for v in extract_document_rules(sample_text("usg_report"), "investigation_report")}
    assert "9 mm" in usg["investigation_findings"].value


def test_vitals_are_not_past_history():
    # "BP 124/80" is a vital sign, not a known case of hypertension.
    assert nlu.extract_past_history("O/E: Temp 100.2F, PR 96/min, BP 124/80 mmHg.") is None
    assert nlu.extract_past_history("koi purani bimari nahi, sugar nahi, bp nahi").value.startswith("No known pre-existing disease")
    assert nlu.extract_past_history("high BP for 5 years").value == "Known case of hypertension for 5 years"


def test_chrome_style_transcripts():
    from app.services.providers.rules import RuleBasedLLM

    r = RuleBasedLLM()
    plan = r.parse_coordinator("policy number s u r h l t 2026004512 suraksha insurance expected stay 3 days estimate around ₹85,000")
    got = {f.key: f.value for f in plan.fields}
    assert got["policy_number"] == "SUR-HLT-2026-004512" and got["estimated_cost_total"] == "85000"
    d = r.parse_doctor("कल शाम से पेन है, अब राइट लोअर साइड में शिफ्ट हो गया है। रिबाउंड टेंडरनेस है, गार्डिंग भी है।", ["symptom_duration", "medical_justification"], False)
    vals = {v.key: v.value for v in d.values}
    assert vals["symptom_duration"] == "Since yesterday evening; pain migrated to right lower abdomen"
    assert vals["medical_justification"] == "Rebound tenderness present, guarding present"
    d = r.parse_doctor("गार्डिंग नहीं है, रिबाउंड टेंडरनेस है", ["medical_justification"], False)
    assert {v.key: v.value for v in d.values}["medical_justification"] == "No guarding, rebound tenderness present"
