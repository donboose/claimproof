"""Coordinator conversational agent: transcript -> intent -> controlled tool calls -> spoken reply."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Case, ConversationTurn, PendingAction, utcnow
from ..requirements import get_format, spoken_label
from ..schemas import AgentReply, CoordinatorPlan
from . import case_state, nlu, tools
from .providers.llm import get_llm
from .tools import ToolContext, ToolError
from .validation import check_readiness

PENDING_TTL = timedelta(minutes=15)

_SAY = {
    "policy_number": ("policy number {v}", "पॉलिसी नंबर {v}"),
    "insurer_name": ("insurer {v}", "इंश्योरर {v}"),
    "expected_length_of_stay_days": ("expected stay {v} days", "{v} दिन का स्टे"),
    "estimated_cost_total": ("estimate {inr}", "अनुमानित खर्च {inr}"),
    "estimated_cost_breakdown": ("the cost breakdown", "खर्च का ब्रेकअप"),
    "room_category": ("room category {v}", "रूम {v}"),
    "provisional_diagnosis": ("diagnosis {lv}", "डायग्नोसिस {v}"),
    "proposed_treatment": ("that surgery is advised", "सर्जरी की सलाह"),
    "symptom_duration": ("symptom duration {v}", "तकलीफ़ {v}"),
    "patient_name": ("patient name {v}", "मरीज़ का नाम {v}"),
    "age": ("age {v}", "उम्र {v}"),
    "gender": ("gender {v}", "{v}"),
    "treating_doctor": ("treating doctor {v}", "डॉक्टर {v}"),
}


class Reply:
    """Accumulates bilingual reply parts; picks the language at the end."""

    def __init__(self, lang: str) -> None:
        self.lang = lang
        self.en: list[str] = []
        self.hi: list[str] = []

    def add(self, en: str, hi: str | None = None) -> None:
        if en:
            self.en.append(en)
        if hi or en:
            self.hi.append(hi or en)

    def text(self) -> str:
        return " ".join(self.hi if self.lang == "hi" else self.en).strip()


def _join(items: list[str], conj: str = "and") -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + f" {conj} " + items[-1]


def _bed(case: Case) -> str:
    return f"bed {case.bed_number}" if case.bed_number else f"case {case.id}"


def _say_value(key: str, value: str, lang: str) -> str:
    en, hi = _SAY.get(key, ("{label} {v}", "{label} {v}"))
    tpl = hi if lang == "hi" else en
    inr = nlu.format_inr(value) if key == "estimated_cost_total" and value.isdigit() else value
    return tpl.format(v=value, lv=value.lower(), inr=inr, label=key.replace("_", " "))


# ---------------------------------------------------------------- context

def _resolve_case(db: Session, case_id: int | None) -> Case | None:
    if case_id:
        return db.get(Case, case_id)
    last = db.scalars(
        select(ConversationTurn).where(ConversationTurn.channel == "coordinator", ConversationTurn.case_id.is_not(None), ConversationTurn.speaker == "coordinator").order_by(ConversationTurn.id.desc())
    ).first()
    return db.get(Case, last.case_id) if last and last.case_id else None


def _pending(db: Session) -> PendingAction | None:
    p = db.scalars(select(PendingAction).where(PendingAction.channel == "coordinator", PendingAction.resolved.is_(False)).order_by(PendingAction.id.desc())).first()
    if p is None:
        return None
    created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=utcnow().tzinfo)
    if utcnow() - created > PENDING_TTL:
        p.resolved = True
        return None
    return p


def _llm_context(db: Session, case: Case | None, pending: PendingAction | None, current_turn_id: int) -> dict[str, Any]:
    """What the model needs to understand a follow-up: the open case, the last few turns, and any question still open."""
    turns = db.scalars(
        select(ConversationTurn)
        .where(ConversationTurn.channel == "coordinator", ConversationTurn.speaker == "coordinator", ConversationTurn.id != current_turn_id)
        .order_by(ConversationTurn.id.desc())
        .limit(4)
    ).all()
    summary = None
    if case is not None:
        r = check_readiness(case)
        missing = ([] if r.insurer_set else ["insurer and policy number"]) + [spoken_label(k) for k in r.missing_mandatory][:8] + r.missing_documents
        summary = {"bed": case.bed_number, "patient": case.patient_name, "status": case.status, "missing": missing}
    return {
        "case": summary,
        "recent_turns": [{"coordinator": t.transcript, "assistant": t.agent_reply or ""} for t in reversed(turns)],
        "awaiting": pending.prompt if pending else None,
    }


def _set_pending(db: Session, case: Case | None, action: str, prompt: str, payload: dict[str, Any] | None = None) -> None:
    for old in db.scalars(select(PendingAction).where(PendingAction.channel == "coordinator", PendingAction.resolved.is_(False))).all():
        old.resolved = True
    db.add(PendingAction(channel="coordinator", case_id=case.id if case else None, action=action, payload=payload or {}, prompt=prompt))


# ---------------------------------------------------------------- entry point

def handle_message(db: Session, text: str, *, case_id: int | None = None, language: str = "auto") -> AgentReply:
    lang = nlu.detect_language(text) if language == "auto" else language
    case = _resolve_case(db, case_id)
    turn = ConversationTurn(case_id=case.id if case else None, channel="coordinator", speaker="coordinator", language_detected=lang, transcript=text)
    db.add(turn)
    db.flush()
    ctx = ToolContext(actor="agent", channel="coordinator", turn_id=turn.id, transcript=text)
    reply = Reply(lang)
    data: dict[str, Any] = {}
    changed: list[str] = []
    awaiting = False

    pending = _pending(db)
    yn = nlu.yes_no(text) if len(text.split()) <= 6 else None
    plan: CoordinatorPlan | None = None
    intent = "unknown"
    llm_context = _llm_context(db, case, pending, turn.id)
    if pending and pending.action == "need_bed" and (nlu.extract_bed(text) or nlu.bare_number(text)):
        # The answer to "Which bed number?": finish the original request with both turns as the coordinator's words.
        pending.resolved = True
        bed = nlu.extract_bed(text) or nlu.bare_number(text)
        original = str(pending.payload.get("text", ""))
        ctx.transcript = f"{original} {text}".strip()
        plan = get_llm().parse_coordinator(f"{original} Bed {bed}.", llm_context)
        plan.intent, plan.bed_number = "create_case", bed
        intent = plan.intent
        try:
            case, awaiting = _dispatch(db, ctx, plan, case, reply, data, changed)
        except ToolError as exc:
            reply.add(str(exc))
    elif pending and pending.action != "need_bed" and yn in ("yes", "no"):
        pending.resolved = True
        intent = f"confirm_{pending.action}" if yn == "yes" else "cancel"
        if yn == "yes":
            case = db.get(Case, pending.case_id) if pending.case_id else case
            awaiting = _execute_pending(db, ctx, pending, case, reply, data, changed)
            if data.get("case_id"):
                case = db.get(Case, data["case_id"])
        else:
            reply.add("Okay, cancelled. Nothing was changed.", "ठीक है, रद्द कर दिया। कुछ नहीं बदला।")
    else:
        if pending:
            pending.resolved = True  # a new instruction replaces the unanswered confirmation
        try:
            plan = get_llm().parse_coordinator(text, llm_context)
        except Exception:  # noqa: BLE001 - provider failure falls back to rules inside get_llm; this is a last resort
            from .providers.rules import RuleBasedLLM

            plan = RuleBasedLLM().parse_coordinator(text)
        intent = plan.intent
        if plan.bed_number and intent != "create_case":
            by_bed = tools.find_case_by_bed(db, plan.bed_number)
            if by_bed:
                case = by_bed
        try:
            case, awaiting = _dispatch(db, ctx, plan, case, reply, data, changed)
        except ToolError as exc:
            reply.add(str(exc))

    if case is not None:
        turn.case_id = case.id
        case_state.refresh_status(db, case)
    turn.agent_reply = reply.text()
    db.flush()
    case_state.emit(db, "conversation", case_id=case.id if case else None, turn_id=turn.id)
    text_out = reply.text() or "Sorry, I didn't get that."
    return AgentReply(
        reply=text_out,
        speak=text_out.replace("₹", "rupees "),
        language="hi-IN" if lang == "hi" else "en-IN",
        case_id=case.id if case else None,
        intent=intent,
        turn_id=turn.id,
        awaiting_confirmation=awaiting,
        changed_fields=changed,
        data=data,
    )


# ---------------------------------------------------------------- intents

def _dispatch(db: Session, ctx: ToolContext, plan: CoordinatorPlan, case: Case | None, reply: Reply, data: dict, changed: list[str]) -> tuple[Case | None, bool]:
    intent = plan.intent
    if intent == "create_case":
        return _create(db, ctx, plan, case, reply, changed)
    if intent in ("list_pending_cases",):
        _pending_cases(db, ctx, reply, data)
        return case, False
    if intent == "list_doctor_followups":
        return case, _followups(db, ctx, reply, data)
    if intent == "unknown" and nlu.bare_number(ctx.transcript):
        bed = nlu.bare_number(ctx.transcript)
        prompt = f"Did you mean bed {bed}? Say yes and I'll open its cashless case."
        reply.add(prompt, f"क्या आपका मतलब बेड {bed} है? हाँ बोलिए तो मैं उसका कैशलेस केस खोल दूँगी।")
        _set_pending(db, None, "create_case_for_bed", prompt, {"bed": bed})
        return case, True
    if intent in ("help", "unknown") or (intent in ("yes", "no") and not plan.fields):
        if intent in ("yes", "no"):
            reply.add("There's nothing waiting for your confirmation right now.", "अभी कोई कन्फ़र्मेशन बाकी नहीं है।")
        else:
            reply.add(
                "I can create a cashless case, note policy and cost details, read clinical documents, ask the doctor, check readiness, generate the pre-auth draft and help with TPA queries. Try: 'Create a cashless case for bed 204'.",
                "मैं कैशलेस केस बना सकती हूँ, पॉलिसी और खर्च नोट कर सकती हूँ, डॉक्यूमेंट पढ़ सकती हूँ, डॉक्टर से पूछ सकती हूँ और प्री-ऑथ ड्राफ़्ट बना सकती हूँ। बोलिए: ‘बेड 204 के लिए कैशलेस केस बनाओ’।",
            )
        return case, False
    if case is None:
        if intent == "check_status":
            _pending_cases(db, ctx, reply, data)
            return None, False
        raise ToolError("Which case? Say the bed number, for example 'bed 204', or create a new case first.")
    if intent == "provide_info":
        awaiting = _apply_fields(db, ctx, case, plan, reply, changed, announce=True)
        if not awaiting:
            _next_step(db, case, reply)
        return case, awaiting
    if intent == "check_status":
        _status(db, case, reply, data)
        return case, False
    if intent == "ask_doctor":
        _ask_doctor(db, ctx, case, reply, data)
        return case, False
    if intent == "generate_package":
        return case, _generate_request(db, case, reply)
    if intent == "approve":
        return case, _approve_request(db, case, reply)
    if intent == "tpa_query":
        _tpa(db, ctx, case, plan, reply, data)
        return case, False
    if intent == "mark_document_attached":
        _mark_attached(db, ctx, case, plan, reply)
        return case, False
    if intent == "load_samples":
        from .samples import load_sample_documents

        result = load_sample_documents(db, case)
        reply.add(result["reply"], result.get("reply_hi"))
        changed.extend(result["filled"])
        return case, False
    return case, False


def _create(db: Session, ctx: ToolContext, plan: CoordinatorPlan, case: Case | None, reply: Reply, changed: list[str]) -> tuple[Case | None, bool]:
    if not plan.bed_number:
        prompt = "Sure. Which bed number is the patient in?"
        reply.add(prompt, "ज़रूर। मरीज़ किस बेड नंबर पर है?")
        _set_pending(db, None, "need_bed", prompt, {"text": ctx.transcript})
        return case, True  # the mic reopens for the answer
    result = tools.create_case(db, ctx, bed_number=plan.bed_number)
    case = case_state.get_case(db, result["case_id"])
    if result["existing"]:
        reply.add(f"There's already an open case for bed {plan.bed_number}; I'll continue with it.", f"बेड {plan.bed_number} का केस पहले से खुला है, मैं उसी में आगे बढ़ रही हूँ।")
    else:
        adm = result["admission"]
        if adm:
            reply.add(
                f"Created a cashless case for bed {plan.bed_number}: {adm['name']}, {adm['age']}, {adm['gender'].lower()}, from the admission register.",
                f"बेड {plan.bed_number} के लिए कैशलेस केस बना दिया: {adm['name']}, {adm['age']} साल, एडमिशन रजिस्टर से।",
            )
        else:
            reply.add(f"Created a cashless case for bed {plan.bed_number}. I couldn't find the bed in the admission register, so please tell me the patient's name, age and gender.", f"बेड {plan.bed_number} का केस बना दिया। मरीज़ का नाम, उम्र और जेंडर बताइए।")
    awaiting = _apply_fields(db, ctx, case, plan, reply, changed, announce=False)
    stated = [k for k in changed if case.field(k) and case.field(k).requires_doctor_confirmation]  # type: ignore[union-attr]
    if stated:
        said = _join([_say_value(k, case.field(k).value or "", "en") for k in stated])  # type: ignore[union-attr]
        reply.add(f"I've noted {said}, as stated by you; clinical details still need the doctor's confirmation.", "आपकी बताई क्लिनिकल जानकारी नोट कर ली है; इसे डॉक्टर से कन्फ़र्म करवाना होगा।")
    if not awaiting:
        _next_step(db, case, reply)
    return case, awaiting


def _apply_fields(db: Session, ctx: ToolContext, case: Case, plan: CoordinatorPlan, reply: Reply, changed: list[str], *, announce: bool) -> bool:
    noted: list[tuple[str, str]] = []
    insurer_before = case.insurer_id
    for sv in sorted(plan.fields, key=lambda v: v.key != "insurer_name"):
        try:
            res = tools.set_field(db, ctx, case_id=case.id, key=sv.key, value=sv.value, snippet=sv.snippet)
        except ToolError as exc:
            reply.add(str(exc))
            continue
        if res.get("needs_confirmation"):
            label = spoken_label(sv.key)
            prompt = f"{label.capitalize()} is already confirmed by the doctor as '{res['old']}'. Do you want to change it to '{res['new']}'? It will need the doctor's confirmation again."
            _set_pending(db, case, "overwrite_field", prompt, {"key": sv.key, "value": sv.value, "snippet": sv.snippet, "transcript": ctx.transcript, "turn_id": ctx.turn_id})
            reply.add(prompt, f"{label} डॉक्टर ने ‘{res['old']}’ कन्फ़र्म किया है। क्या इसे ‘{res['new']}’ करना है? हाँ या ना बोलिए।")
            return True
        if res.get("changed"):
            changed.append(sv.key)
            noted.append((sv.key, case.field(sv.key).value or sv.value))  # type: ignore[union-attr]
        if res.get("insurer_hint"):
            reply.add(f"The policy prefix looks like {res['insurer_hint']}; please confirm the insurer.", f"पॉलिसी नंबर {res['insurer_hint']} जैसा लगता है; इंश्योरर कन्फ़र्म कीजिए।")
    if announce and noted:
        reply.add("Noted: " + _join([_say_value(k, v, "en") for k, v in noted]) + ".", "नोट कर लिया: " + ", ".join(_say_value(k, v, "hi") for k, v in noted) + "।")
    elif announce and not noted and plan.fields:
        reply.add("Those details were already recorded.", "ये जानकारी पहले से दर्ज है।")
    if case.insurer_id and case.insurer_id != insurer_before:
        fmt = get_format(case.insurer_id)
        assert fmt is not None
        n = sum(1 for f in fmt.required_fields if f.mandatory)
        reply.add(f"I'm using the {fmt.name} format, which needs {n} mandatory fields.", f"मैं {fmt.name} का फ़ॉर्मेट इस्तेमाल कर रही हूँ, जिसमें {n} ज़रूरी फ़ील्ड हैं।")
    return False


def _next_step(db: Session, case: Case, reply: Reply) -> None:
    r = check_readiness(case)
    if not case.insurer_id:
        reply.add("Please tell me the policy number and the insurer or TPA, and upload the clinical notes and investigation reports.", "पॉलिसी नंबर और इंश्योरर/TPA बताइए, और क्लिनिकल नोट्स व रिपोर्ट अपलोड कीजिए।")
    elif not case.documents:
        reply.add("Next, upload the clinical notes and investigation reports, or click 'Load sample documents'.", "अब क्लिनिकल नोट्स और रिपोर्ट अपलोड कीजिए, या ‘Load sample documents’ दबाइए।")
    elif r.ready:
        reply.add("The case is ready: say 'generate the pre-auth form' when you're ready.", "केस तैयार है: ‘प्री-ऑथ फ़ॉर्म बनाओ’ बोलिए।")
    elif r.missing_mandatory or r.needs_doctor_confirmation:
        admin_missing = [k for k in r.missing_mandatory if not (case.field(k) and case.field(k).requires_doctor_confirmation)]  # type: ignore[union-attr]
        if admin_missing:
            labels = _join([spoken_label(k) for k in admin_missing])  # type: ignore[union-attr]
            reply.add(f"Still needed from you: {labels}.", f"आपसे अभी चाहिए: {labels}।")
        if any(case.field(k) and case.field(k).requires_doctor_confirmation for k in r.missing_mandatory) or r.needs_doctor_confirmation:  # type: ignore[union-attr]
            reply.add("Say 'ask the doctor' to get the clinical details filled and confirmed.", "क्लिनिकल जानकारी के लिए ‘डॉक्टर से पूछो’ बोलिए।")
    elif r.missing_documents:
        names = _join([d.label for d in r.documents if d.id in r.missing_documents])
        reply.add(f"Still missing: {names}.", f"अभी बाकी है: {names}।")


def _status(db: Session, case: Case, reply: Reply, data: dict) -> None:
    case_state.refresh_status(db, case)
    r = check_readiness(case)
    data["readiness"] = r.to_dict()
    if case.status == "approved_by_coordinator":
        reply.add(f"{_bed(case).capitalize()} is already approved by the coordinator. Submit it through your existing TPA portal.", f"{_bed(case)} पहले से अप्रूव्ड है।")
        return
    reply.add(r.summary, r.summary_hi)
    from .doctor_queue import open_question

    q = open_question(db, case.id)
    if q is not None and r.needs_doctor_confirmation:
        reply.add(f"I'm waiting on {nlu_doctor(case)} for {len(q.field_keys) + len(q.confirm_keys)} items.", "डॉक्टर के जवाब का इंतज़ार है।")
    elif r.missing_mandatory or r.needs_doctor_confirmation:
        _next_step(db, case, reply)
    elif r.missing_documents:
        reply.add("Upload it, or say for example 'mark the CBC report as attached' if you have the physical copy.", "अपलोड कीजिए, या ‘CBC रिपोर्ट अटैच्ड मार्क करो’ बोलिए।")


def nlu_doctor(case: Case) -> str:
    from .doctor_queue import doctor_name

    return doctor_name(case)


def _ask_doctor(db: Session, ctx: ToolContext, case: Case, reply: Reply, data: dict) -> None:
    res = tools.queue_doctor_question(db, ctx, case_id=case.id)
    data["doctor_question"] = res
    if not res["question_id"]:
        reply.add("Nothing needs the doctor right now: every clinical field is already doctor-confirmed.", "अभी डॉक्टर से कुछ पूछने की ज़रूरत नहीं है।")
        return
    asks = [spoken_label(k) for k in res["ask"]]  # type: ignore[union-attr]
    parts = []
    if asks:
        parts.append(_join(asks))
    if res["confirm"]:
        parts.append(f"confirmation of {len(res['confirm'])} clinical field{'s' if len(res['confirm']) != 1 else ''} from the notes")
    reply.add(
        f"I've sent {res['doctor']} a voice request for {_bed(case)}: {_join(parts)}. This screen will update when the doctor answers.",
        f"मैंने {res['doctor']} को {_bed(case)} के लिए अनुरोध भेज दिया है। डॉक्टर के जवाब देते ही स्क्रीन अपडेट होगी।",
    )


def _generate_request(db: Session, case: Case, reply: Reply) -> bool:
    r = check_readiness(case)
    if not r.ready:
        reply.add("I can't generate the pre-auth draft yet. " + r.summary, "अभी प्री-ऑथ ड्राफ़्ट नहीं बन सकता। " + r.summary_hi)
        return False
    fmt = get_format(case.insurer_id)
    prompt = f"Shall I generate the pre-authorisation draft package for {_bed(case)} in the {fmt.name if fmt else ''} format? Say yes to confirm."
    _set_pending(db, case, "generate_package", prompt)
    reply.add(prompt, f"क्या मैं {_bed(case)} का प्री-ऑथ ड्राफ़्ट पैकेज बना दूँ? कन्फ़र्म करने के लिए ‘हाँ’ बोलिए।")
    return True


def _approve_request(db: Session, case: Case, reply: Reply) -> bool:
    r = check_readiness(case)
    if not r.ready:
        reply.add("This case can't be approved yet. " + r.summary, "यह केस अभी अप्रूव नहीं हो सकता। " + r.summary_hi)
        return False
    if case.package_generated_at is None:
        reply.add("Please generate the pre-auth draft package first; then you can approve it.", "पहले प्री-ऑथ ड्राफ़्ट पैकेज बनाइए, फिर अप्रूव कीजिए।")
        return False
    prompt = f"Do you approve the pre-authorisation draft for {_bed(case)}? ClaimProof won't submit it; you'll submit it through your TPA portal. Say yes to confirm."
    _set_pending(db, case, "approve", prompt)
    reply.add(prompt, f"क्या आप {_bed(case)} का प्री-ऑथ ड्राफ़्ट अप्रूव करते हैं? ‘हाँ’ बोलिए।")
    return True


def _tpa(db: Session, ctx: ToolContext, case: Case, plan: CoordinatorPlan, reply: Reply, data: dict) -> None:
    text = plan.tpa_query_text or ctx.transcript
    reg = tools.register_tpa_query(db, ctx, case_id=case.id, text=text)
    res = tools.draft_tpa_response(db, ctx, query_id=reg["query_id"])
    data["tpa"] = res
    reply.add(f"Logged the TPA query for {_bed(case)}.", f"{_bed(case)} की TPA क्वेरी दर्ज कर ली।")
    reply.add(res["reply"], res["reply_hi"] or None)


def _mark_attached(db: Session, ctx: ToolContext, case: Case, plan: CoordinatorPlan, reply: Reply) -> None:
    if not plan.document_id:
        reply.add("Which document should I mark as attached? For example 'mark the CBC report as attached'.", "कौन सा डॉक्यूमेंट अटैच मार्क करूँ?")
        return
    res = tools.mark_document_attached(db, ctx, case_id=case.id, document_id=plan.document_id)
    reply.add(f"Marked the {res['label']} as attached for {_bed(case)}.", f"{res['label']} अटैच्ड मार्क कर दिया।")
    r = check_readiness(case)
    if r.ready:
        reply.add("The case is now ready for pre-authorisation review. Say 'generate the pre-auth form' when you're ready.", "केस अब तैयार है। ‘प्री-ऑथ फ़ॉर्म बनाओ’ बोलिए।")
    else:
        reply.add(r.summary, r.summary_hi)


def _pending_cases(db: Session, ctx: ToolContext, reply: Reply, data: dict) -> None:
    res = tools.list_pending_cases(db, ctx)
    data["cases"] = res["cases"]
    cases = res["cases"]
    if not cases:
        reply.add("No cases are pending. Everything is approved.", "कोई केस पेंडिंग नहीं है।")
        return
    bits = []
    for c in cases:
        dx = (c["diagnosis"] or "no diagnosis yet").replace(" (provisional)", "").lower()
        if c["status"] == "ready_for_review":
            bits.append(f"bed {c['bed']}, {dx}, is ready for your review")
        elif c["status"] in ("query_raised", "query_response_ready"):
            bits.append(f"bed {c['bed']}, {dx}, has a TPA query {'with a draft response' if c['status'] == 'query_response_ready' else 'open'}")
        else:
            bits.append(f"bed {c['bed']}, {dx}, has {c['pending_items']} pending item{'s' if c['pending_items'] != 1 else ''}")
    n = len(cases)
    reply.add(f"{n} case{'s are' if n != 1 else ' is'} still pending: " + "; ".join(bits) + ".", f"{n} केस पेंडिंग हैं: " + "; ".join(f"बेड {c['bed']}" for c in cases) + "।")


def _followups(db: Session, ctx: ToolContext, reply: Reply, data: dict) -> bool:
    res = tools.list_doctor_followups(db, ctx)
    data["followups"] = res["followups"]
    items = res["followups"]
    if not items:
        reply.add("No doctor follow-ups are pending.", "किसी डॉक्टर से फ़ॉलो-अप बाकी नहीं है।")
        return False
    status_words = {"pending": "waiting for an answer", "answered_awaiting_confirmation": "answered, waiting for their yes", "skipped": "skipped the question"}
    bits = [f"{i['doctor']} for bed {i['bed']} — {status_words.get(i['status'], i['status'])}, {i['items']} item{'s' if i['items'] != 1 else ''}" for i in items]
    reply.add("You need to follow up with: " + "; ".join(bits) + ".", "इन डॉक्टरों से फ़ॉलो-अप करना है: " + "; ".join(f"{i['doctor']} (बेड {i['bed']})" for i in items) + "।")
    skipped = next((i for i in items if i["status"] == "skipped"), None)
    if skipped:
        case = db.get(Case, skipped["case_id"])
        prompt = f"Would you like me to contact {skipped['doctor']} again for bed {skipped['bed']}?"
        _set_pending(db, case, "contact_doctor_again", prompt, {"case_id": skipped["case_id"]})
        reply.add(prompt, f"क्या मैं {skipped['doctor']} से फिर से संपर्क करूँ?")
        return True
    return False


# ---------------------------------------------------------------- confirmed sensitive actions

def _execute_pending(db: Session, ctx: ToolContext, pending: PendingAction, case: Case | None, reply: Reply, data: dict, changed: list[str]) -> bool:
    if pending.action == "create_case_for_bed":
        plan = CoordinatorPlan(intent="create_case", bed_number=str(pending.payload.get("bed")))
        try:
            new_case, awaiting = _create(db, ctx, plan, case, reply, changed)
        except ToolError as exc:
            reply.add(str(exc))
            return False
        data["case_id"] = new_case.id if new_case else None
        return awaiting
    try:
        if case is None:
            raise ToolError("That case no longer exists.")
        if pending.action == "generate_package":
            res = tools.generate_preauth_package(db, ctx, case_id=case.id, confirmed=True)
            data["package"] = res
            reply.add(
                f"Done. The draft package for {_bed(case)} is ready to download: the pre-auth form, document checklist and source appendix, merged with the attached documents. Please review it before approving.",
                f"हो गया। {_bed(case)} का ड्राफ़्ट पैकेज डाउनलोड के लिए तैयार है। अप्रूव करने से पहले रिव्यू कर लीजिए।",
            )
        elif pending.action == "approve":
            tools.approve_case(db, ctx, case_id=case.id, confirmed=True)
            reply.add(
                f"{_bed(case).capitalize()} is marked approved by coordinator. Please submit it through your existing TPA portal; ClaimProof doesn't submit anything.",
                f"{_bed(case)} कोऑर्डिनेटर द्वारा अप्रूव्ड है। इसे अपने TPA पोर्टल से सबमिट कीजिए।",
            )
        elif pending.action == "overwrite_field":
            p = pending.payload
            octx = ToolContext(actor="agent", channel="coordinator", turn_id=p.get("turn_id"), transcript=p.get("transcript", ""))
            res = tools.set_field(db, octx, case_id=case.id, key=p["key"], value=p["value"], snippet=p["snippet"], allow_overwrite_confirmed=True)
            changed.append(p["key"])
            label = spoken_label(p["key"])
            reply.add(f"Updated {label} to '{res['value']}'. It needs the doctor's confirmation again; say 'ask the doctor' to send it.", f"{label} अपडेट कर दिया। इसे फिर से डॉक्टर से कन्फ़र्म करवाना होगा।")
        elif pending.action == "contact_doctor_again":
            res = tools.queue_doctor_question(db, ctx, case_id=case.id)
            data["doctor_question"] = res
            if res["question_id"]:
                reply.add(f"I've contacted {res['doctor']} again for {_bed(case)}.", f"मैंने {res['doctor']} से फिर संपर्क किया है।")
            else:
                reply.add("Nothing is pending with the doctor any more.", "डॉक्टर के पास अब कुछ पेंडिंग नहीं है।")
        else:
            reply.add("That request has expired. Please say it again.")
    except ToolError as exc:
        reply.add(str(exc))
    return False
