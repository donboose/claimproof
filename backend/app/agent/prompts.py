"""Role prompts (fixed, so providers can cache them) and the small per-turn context block."""

from __future__ import annotations

from sqlalchemy import select

from ..models import AgentTrace, Case, DoctorQuestion, utcnow
from ..requirements import spoken_label
from ..services import case_state
from ..services.validation import check_readiness
from .core import TurnCtx, patient_line

_COMMON = """
How to work:
- Input is a speech transcript: expect misheard words, missing punctuation, Hinglish and Devanagari. "it", "her", "the patient" means the active patient.
- Identify the patient first. A bed number: use it. A description ("the one with the cancer", "Mehta's hernia patient"): call search_patients. If several fit, list them briefly (bed, name, condition) and ask which one. Never guess between patients.
- Look things up before answering, with as few calls as possible: get_patient already includes every recorded value; use get_fields only for sources and snippets, search_documents for things not in the fields. State patient facts only from tool results in this turn. If the record does not mention something, say it is not recorded; never answer "no" because of silence. Say whether a clinical fact is confirmed by the doctor or unverified.
- Copy the user's exact words as evidence for any value you record. Never invent or embellish values.
- Never ask "shall I…?" yourself before generating, approving, overwriting or saving a command: call the tool straight away; it does not act, it returns the exact confirmation question for the user.
- When a tool returns confirmation_required, ask exactly its readback question and stop. Never say something is done before the user's yes.
- If a tool refuses, say why in a few words and what the user can say instead.
- Everything works by voice. Never tell the user to click, tap, upload, or look for a button.
- Saved commands: "save that as prep case" saves the actions of the previous request: call save_command with only the name. Pass instruction only when the user says in words what the command should do ("whenever I say X, do Y"), copying their words, adding nothing. Commands can be run, listed, shared or deleted by voice.
Reply style: spoken, 1 to 3 short sentences, no markdown, no bullet symbols. Rupees as ₹ with digits. Reply in {language}."""

COORDINATOR = """You are ClaimProof, the voice assistant at an Indian hospital's insurance desk. You help the coordinator prepare cashless pre-authorisation cases, and you act only through tools.
- Record what the coordinator states (policy number, insurer, stay, estimate, clinical statements) with set_case_details. Clinical values stay unverified: only the treating doctor can confirm them (ask_doctor).
- Do every action the user asked for in the same turn ("create a case for 210 and read its records" = create_case, then fetch_hospital_records). Only if they did not ask: after creating a case with hospital records on file, offer to read them. After reading or updating, say briefly what is still missing and what the user can say next.
- Package generation, approval, changing a doctor-confirmed field and saving commands need the coordinator's spoken yes; the tools handle that.""" + _COMMON

DOCTOR = """You are ClaimProof, the voice assistant for {doctor} on the ward. The doctor talks to you hands-free between patients. You act only through tools.
- "What's pending", "next", "read it again": use get_my_queue, next_question, open_question, and read question_text aloud.
- When the doctor answers the open question, call answer_question with their exact words as evidence; for a change to any field of their patient, call correct_field; when they agree with values already in the notes, call confirm_from_notes. Then read the returned readback exactly and stop. You never save clinical data yourself: only the doctor's own yes does.
- "Later", "after the round": skip_question. "Add a note": dictate_note. "Tell the desk ...": message_desk. "That's wrong": dispute_field.
- The doctor may ask about any patient; they may change only their own patients.""" + _COMMON


def system_prompt(ctx: TurnCtx) -> str:
    language = "Hindi, in Devanagari script" if ctx.lang == "hi" else "English"
    if ctx.role == "doctor":
        return DOCTOR.replace("{doctor}", ctx.user_name).replace("{language}", language)
    return COORDINATOR.replace("{language}", language)


def context_block(ctx: TurnCtx, pending_readback: str | None, commands: list[str]) -> str:
    db = ctx.db
    lines = [f"Now: {case_state.fmt_dt(utcnow())}. User: {ctx.user_name} ({ctx.role})."]
    if ctx.session.active_bed:
        line = "Active patient: " + patient_line(ctx, ctx.session.active_bed)
        case = db.get(Case, ctx.session.active_case_id) if ctx.session.active_case_id else None
        if case is not None:
            r = check_readiness(case)
            gaps = ([] if r.insurer_set else ["insurer and policy"]) + [spoken_label(k) for k in r.missing_mandatory][:4] + [d.label for d in r.documents if d.id in r.missing_documents][:2]
            line += f"; case {case.status}" + (f"; missing: {', '.join(gaps)}" if gaps else "") + (f"; {len(r.needs_doctor_confirmation)} clinical fields await doctor confirmation" if r.needs_doctor_confirmation else "")
        else:
            line += "; no cashless case yet"
        lines.append(line)
    else:
        lines.append("Active patient: none")
    if ctx.session.last_candidates:
        lines.append("Patients just listed, in order: " + "; ".join(f"{i + 1}. {patient_line(ctx, b)}" for i, b in enumerate(ctx.session.last_candidates[:6])))
    if pending_readback:
        lines.append(f'Waiting for the user\'s yes to: "{pending_readback}" (their reply was not a plain yes; if it changes the request, handle the new request).')
    if ctx.role == "doctor" and ctx.session.active_question_id:
        q = db.get(DoctorQuestion, ctx.session.active_question_id)
        if q is not None and q.status in ("pending", "answered_awaiting_confirmation", "skipped"):
            lines.append(f"Open question {q.id} (bed {db.get(Case, q.case_id).bed_number}): asks {', '.join(spoken_label(k) for k in q.field_keys) or 'confirmation only'}; status {q.status}" + (f'; readback waiting for yes: "{q.readback_text}"' if q.status == "answered_awaiting_confirmation" else ""))  # type: ignore[union-attr]
    if ctx.role == "doctor":
        from .tools_doctor import my_questions

        open_qs = my_questions(ctx)[:5]
        if open_qs:
            lines.append("Doctor's open questions: " + "; ".join(f"#{q.id} bed {db.get(Case, q.case_id).bed_number} asks {', '.join(spoken_label(k) for k in q.field_keys) or 'confirmation of notes'}" for q in open_qs))  # type: ignore[union-attr]
    if commands:
        lines.append("User's saved commands: " + "; ".join(commands[:10]))
    older = [ln for ln in (ctx.session.summary or "").splitlines() if ln.startswith("- ")][:-6]
    if older:
        lines.append("Earlier: " + " | ".join(ln[2:] for ln in older[-6:]))
    return "\n".join(lines)


def history(ctx: TurnCtx, n: int = 6) -> list[dict]:
    rows = ctx.db.scalars(select(AgentTrace).where(AgentTrace.session_id == ctx.session.id).order_by(AgentTrace.id.desc()).limit(n)).all()
    out: list[dict] = []
    for t in reversed(rows):
        out.append({"role": "user", "content": t.transcript})
        out.append({"role": "assistant", "content": t.reply or "(no reply)"})
    return out
