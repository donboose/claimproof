"""The doctor's tools. Nothing clinical is saved by a tool: values are staged on a doctor question with a readback,
and only the doctor's own spoken yes (checked in code, not by the model) saves and confirms them."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ..models import Case, ConversationTurn, DoctorQuestion, utcnow
from ..requirements import FIELD_CATALOG, spoken_label
from ..seed.patients import BY_BED
from ..services import case_state, documents, nlu
from ..services.doctor_queue import _merge_duration, _readback, build_question_text, doctor_name
from ..services.tools import ToolError
from .core import digits_bed, BED, KEYS, READ, STAGED, VALUES, WRITE, TurnCtx, need_case, resolve, tool

DOC = ("doctor",)
OPEN = ("pending", "answered_awaiting_confirmation", "skipped")


def _surname(name: str) -> str:
    parts = name.replace("Dr.", "").replace(",", " ").split()
    return parts[1].lower() if len(parts) > 1 else (parts[0].lower() if parts else "")


def is_my_patient(ctx: TurnCtx, case: Case | None, bed: str) -> bool:
    mine = _surname(ctx.user_name)
    doc = doctor_name(case) if case is not None else ""
    if doc == "Doctor" or not doc:
        his = BY_BED.get(bed)
        doc = his.doctor if his else ""
    return bool(mine) and _surname(doc) == mine


def my_questions(ctx: TurnCtx) -> list[DoctorQuestion]:
    out = []
    for q in ctx.db.scalars(select(DoctorQuestion).where(DoctorQuestion.status.in_(OPEN)).order_by(DoctorQuestion.asked_at, DoctorQuestion.id)).all():
        case = ctx.db.get(Case, q.case_id)
        if case is not None and is_my_patient(ctx, case, case.bed_number):
            out.append(q)
    return out


def _q_view(ctx: TurnCtx, q: DoctorQuestion) -> dict[str, Any]:
    case = ctx.db.get(Case, q.case_id)
    assert case is not None
    confirm = []
    for k in q.confirm_keys or []:
        f = case.field(k)
        if f is not None and f.value:
            confirm.append({"key": k, "label": spoken_label(k), "value": f.value})
    return {
        "question_id": q.id,
        "bed": case.bed_number,
        "patient": case.patient_name,
        "status": q.status,
        "asks": [{"key": k, "label": spoken_label(k)} for k in q.field_keys],
        "confirm_from_notes": confirm,
        "question_text": build_question_text(case, q.field_keys, q.confirm_keys, "hi" if ctx.lang == "hi" else "en"),
    }


def _own_case(ctx: TurnCtx, bed: Any) -> Case:
    case = need_case(ctx, bed)
    if not is_my_patient(ctx, case, case.bed_number):
        raise ToolError(f"Bed {case.bed_number} is not your patient ({doctor_name(case)} is treating). You can read it, but not change it.")
    return case


def _stage(ctx: TurnCtx, q: DoctorQuestion, values: dict[str, tuple[str, str]], *, merge: bool) -> dict[str, Any]:
    case = ctx.db.get(Case, q.case_id)
    assert case is not None
    proposed = dict(q.proposed_values or {}) if merge else {}
    snippets = dict(q.proposed_snippets or {}) if merge else {}
    for key, (value, evidence) in values.items():
        if key == "symptom_duration":
            value = _merge_duration(proposed.get(key) or (case.field(key).value if case.field(key) else None), value)  # type: ignore[union-attr]
        proposed[key] = value
        snippets[key] = {"turn_id": ctx.turn.id, "snippet": evidence}
    q.proposed_values, q.proposed_snippets = proposed, snippets
    q.answer_transcript = ctx.transcript if not q.answer_transcript else f"{q.answer_transcript}\n{ctx.transcript}"
    q.answer_turn_id = ctx.turn.id
    q.status = "answered_awaiting_confirmation"
    lang = "hi" if ctx.lang == "hi" else "en"
    readback = _readback(case, q, lang) if q.purpose != "correction" or len(proposed) == 1 else _multi_readback(case, proposed, lang)
    readback = (f"बेड {case.bed_number}: " if lang == "hi" else f"For bed {case.bed_number}, {case.patient_name}: ") + readback
    missing = [k for k in q.field_keys if k not in proposed and q.purpose == "collect"]
    if missing:
        readback = f"I still don't have {', '.join(spoken_label(k) for k in missing)}; you can add it now, or say yes to save these. " + readback
    q.readback_text = readback
    ctx.session.active_question_id = q.id
    ctx.staged_readback = readback
    case_state.audit(ctx.db, case.id, "doctor", "doctor_answer_parsed", field_key=",".join(proposed), new=str(proposed), source=f"turn {ctx.turn.id}: “{ctx.transcript}”")
    case_state.emit(ctx.db, "doctor_question", case_id=case.id, question_id=q.id)
    return {"ok": True, "staged": proposed, "readback": readback, "next": "Read the readback to the doctor exactly and stop. Only the doctor's spoken yes saves it."}


def _multi_readback(case: Case, proposed: dict[str, str], lang: str) -> str:
    parts = [f"{spoken_label(k)} from '{case.field(k).value if case.field(k) and case.field(k).value else 'empty'}' to '{v}'" for k, v in proposed.items()]  # type: ignore[union-attr]
    if lang == "hi":
        return "मैं बदल रही हूँ: " + "; ".join(parts) + "। क्या यह सही है?"
    return "I'll update " + "; ".join(parts) + f" for bed {case.bed_number}. Is that correct?"


def _grounded_values(ctx: TurnCtx, case: Case, raw: Any) -> dict[str, tuple[str, str]]:
    values: dict[str, tuple[str, str]] = {}
    bad = []
    for v in raw or []:
        if not isinstance(v, dict):
            continue
        key, value, ev = str(v.get("key", "")), str(v.get("value", "")).strip(), str(v.get("evidence", ""))
        if key not in FIELD_CATALOG or case.field(key) is None or not value:
            bad.append(key)
            continue
        if not nlu.ground(ev.split(" … ")[0], ctx.transcript):
            bad.append(key)
            continue
        if value.lower() in ("not stated", "false", "none", "n/a", "unknown"):
            bad.append(key)
            continue
        values[key] = (value, ev)
    if not values:
        raise ToolError("None of these values are in what the doctor said" + (f" ({', '.join(bad)})" if bad else "") + ". Ask the doctor to repeat.")
    return values


# ---------------------------------------------------------------- queue


@tool("get_my_queue", "The doctor's own pending questions (oldest first), with what each asks.", roles=DOC, targets_patient=False)
def get_my_queue(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    qs = my_questions(ctx)
    return {"ok": True, "count": len(qs), "questions": [{"question_id": q.id, "bed": ctx.db.get(Case, q.case_id).bed_number, "status": q.status, "asks": [spoken_label(k) for k in q.field_keys], "confirms": len(q.confirm_keys)} for q in qs]}  # type: ignore[union-attr]


@tool("open_question", "Open one of the doctor's questions (by id, or the open one for a bed) and get the text to read aloud.", {"question_id": {"type": "integer"}, "bed": BED}, roles=DOC)
def open_question_tool(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    q = None
    if a.get("question_id"):
        q = ctx.db.get(DoctorQuestion, int(a["question_id"]))
    else:
        case = need_case(ctx, a.get("bed"))
        q = next((x for x in my_questions(ctx) if x.case_id == case.id), None)
    if q is None or q.status not in OPEN:
        raise ToolError("No open question for that patient.")
    case = ctx.db.get(Case, q.case_id)
    if not is_my_patient(ctx, case, case.bed_number):  # type: ignore[union-attr]
        raise ToolError("That question is for another doctor.")
    ctx.session.active_question_id = q.id
    ctx.session.active_bed, ctx.session.active_case_id = case.bed_number, case.id  # type: ignore[union-attr]
    ctx.data["question_id"] = q.id
    return {"ok": True, **_q_view(ctx, q)}


@tool("next_question", "Move to the doctor's next open question after the current one.", roles=DOC, targets_patient=False)
def next_question(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    qs = [q for q in my_questions(ctx) if q.status != "skipped"] or my_questions(ctx)
    if not qs:
        return {"ok": True, "done": True, "say": "No questions are waiting for you."}
    cur = ctx.session.active_question_id
    ids = [q.id for q in qs]
    q = qs[(ids.index(cur) + 1) % len(qs)] if cur in ids and len(qs) > 1 else qs[0]
    return open_question_tool(ctx, {"question_id": q.id})


# ---------------------------------------------------------------- staged writes


@tool("answer_question", "Stage the doctor's answer to an open question of theirs (by question_id, or by bed, or the open one). Use this whenever the doctor's words answer what a question asks. Nothing is saved until the doctor says yes to the readback.", {"question_id": {"type": "integer"}, "bed": BED, "values": VALUES}, roles=DOC, kind=STAGED, required=["values"])
def answer_question(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    q = ctx.db.get(DoctorQuestion, int(a["question_id"])) if a.get("question_id") else None
    bed = digits_bed(a.get("bed"))
    if q is None and bed:
        q = next((x for x in my_questions(ctx) if ctx.db.get(Case, x.case_id).bed_number == bed), None)  # type: ignore[union-attr]
    if q is None and ctx.session.active_question_id:
        q = ctx.db.get(DoctorQuestion, ctx.session.active_question_id)
    if q is None or q.status not in OPEN:
        raise ToolError("No open question is selected. Use open_question or correct_field.")
    case = ctx.db.get(Case, q.case_id)
    if not is_my_patient(ctx, case, case.bed_number):  # type: ignore[union-attr]
        raise ToolError("That question is for another doctor.")
    values = _grounded_values(ctx, case, a.get("values"))  # type: ignore[arg-type]
    return _stage(ctx, q, values, merge=q.status == "answered_awaiting_confirmation")


@tool("correct_field", "Stage a correction to a clinical field of the doctor's own patient that no open question asks for (otherwise use answer_question). Saved only after the doctor's yes to the readback.", {"bed": BED, "values": VALUES}, roles=DOC, kind=STAGED, required=["values"])
def correct_field(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = _own_case(ctx, a.get("bed"))
    values = _grounded_values(ctx, case, a.get("values"))
    q = DoctorQuestion(case_id=case.id, field_keys=list(values), confirm_keys=[], purpose="correction", question_text="Correction to " + ", ".join(spoken_label(k) for k in values), status="pending")
    ctx.db.add(q)
    ctx.db.flush()
    return _stage(ctx, q, values, merge=False)


@tool("confirm_from_notes", "Stage confirmation of clinical values already in the case (from documents or the coordinator) that the doctor reviewed and agrees with. Saved only after the doctor's yes.", {"bed": BED, "keys": KEYS}, roles=DOC, kind=STAGED, required=["keys"])
def confirm_from_notes(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = _own_case(ctx, a.get("bed"))
    keys = [k for k in a.get("keys") or [] if case.field(k) is not None and case.field(k).value and case.field(k).verification_status != "doctor_confirmed"]  # type: ignore[union-attr]
    if not keys:
        raise ToolError("Those fields are empty or already confirmed.")
    q = DoctorQuestion(case_id=case.id, field_keys=[], confirm_keys=keys, purpose="review", question_text="Review of " + ", ".join(spoken_label(k) for k in keys), status="answered_awaiting_confirmation")
    ctx.db.add(q)
    ctx.db.flush()
    lines = "; ".join(f"{spoken_label(k)}: {case.field(k).value}" for k in keys)  # type: ignore[union-attr]
    readback = (f"I'll mark these as confirmed by you for bed {case.bed_number}: {lines}. Is that correct?") if ctx.lang != "hi" else f"बेड {case.bed_number} के लिए ये आपके द्वारा कन्फ़र्म होंगे: {lines}। क्या यह सही है?"
    q.readback_text = readback
    ctx.session.active_question_id = q.id
    ctx.staged_readback = readback
    case_state.emit(ctx.db, "doctor_question", case_id=case.id, question_id=q.id)
    return {"ok": True, "readback": readback, "next": "Read the readback and stop."}


# ---------------------------------------------------------------- other doctor writes


@tool("dispute_field", "Mark a value (from documents or the coordinator) as wrong, with the doctor's reason.", {"bed": BED, "key": {"type": "string", "enum": sorted(FIELD_CATALOG)}, "reason": {"type": "string"}}, roles=DOC, kind=WRITE, required=["key", "reason"])
def dispute_field(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = _own_case(ctx, a.get("bed"))
    case_state.dispute_field(ctx.db, case, str(a["key"]), actor="doctor", reason=str(a.get("reason", "")))
    say = f"Marked {spoken_label(a['key'])} for bed {case.bed_number} as disputed."
    ctx.says.append(say)
    return {"ok": True, "say": say}


@tool("skip_question", "The doctor can't answer now ('later', 'after the round'). Keeps the question pending and tells the desk.", {"question_id": {"type": "integer"}, "until": {"type": "string"}}, roles=DOC, kind=WRITE, targets_patient=False)
def skip_question(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    from ..services.doctor_queue import _skip

    qid = a.get("question_id") or ctx.session.active_question_id
    q = ctx.db.get(DoctorQuestion, int(qid)) if qid else None
    if q is None or q.status not in OPEN:
        raise ToolError("No open question to skip.")
    case = ctx.db.get(Case, q.case_id)
    _skip(ctx.db, case, q, ctx.transcript + (f" (until {a['until']})" if a.get("until") else ""), ctx.turn, ctx.lang)  # type: ignore[arg-type]
    ctx.session.active_question_id = None
    say = "No problem, I'll keep it pending" + (f" until {a['until']}" if a.get("until") else "") + " and let the desk know."
    ctx.says.append(say)
    return {"ok": True, "say": say}


@tool("dictate_note", "Save a clinical note the doctor dictates for their patient, as a doctor-authored document.", {"bed": BED, "text": {"type": "string", "description": "The note, in the doctor's words"}}, roles=DOC, kind=WRITE, required=["text"])
def dictate_note(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = _own_case(ctx, a.get("bed"))
    text = str(a.get("text", "")).strip()
    if not text or not nlu.ground(text[:120], ctx.transcript, threshold=0.7):
        raise ToolError("The note must be the doctor's own words from this turn.")
    stamp = utcnow().strftime("%Y%m%d-%H%M%S")
    body = f"DOCTOR'S NOTE (dictated by {ctx.user_name})\nBed: {case.bed_number}   Pt: {case.patient_name}\nDate: {case_state.fmt_dt(utcnow())}\n\n{text}\n"
    documents.attach_document(ctx.db, case, f"doctor_note_bed{case.bed_number}_{stamp}.txt", body.encode("utf-8"), "text/plain", actor="doctor", extracted=[])
    say = f"Saved your note for bed {case.bed_number}."
    ctx.says.append(say)
    return {"ok": True, "say": say}


@tool("message_desk", "Send the insurance desk a message about a patient ('tell the desk the CBC is done').", {"bed": BED, "text": {"type": "string"}}, roles=DOC, kind=WRITE, required=["text"])
def message_desk(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    bed, case = resolve(ctx, a.get("bed"))
    msg = f"{ctx.user_name} about bed {bed}: {str(a.get('text', '')).strip()}"
    ctx.db.add(ConversationTurn(case_id=case.id if case else None, channel="coordinator", speaker="system", language_detected="en", transcript="", agent_reply=msg))
    case_state.emit(ctx.db, "notification", case_id=case.id if case else None, message=msg, kind="info")
    say = "I've told the desk."
    ctx.says.append(say)
    return {"ok": True, "say": say}
