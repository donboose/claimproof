"""Read tools for both roles, and the coordinator's write tools."""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select

from ..models import AuditLog, DoctorQuestion, TPAQuery
from ..requirements import FIELD_CATALOG, get_format, spoken_label
from ..schemas import StatedValue
from ..seed.patients import BY_BED
from ..services import case_state, hospital_records, nlu, patient_search, tools as v1
from ..services.doctor_queue import doctor_name, open_question
from ..services.providers.llm import _clean, _deduplicate
from ..services.tools import ToolContext, ToolError
from ..services.validation import check_readiness
from .core import BED, KEYS, READ, SENSITIVE, VALUES, WRITE, TurnCtx, admission, field_view, need_case, patient_line, resolve, tool


def _v1ctx(ctx: TurnCtx) -> ToolContext:
    return ToolContext(actor="agent" if ctx.role == "coordinator" else "doctor", channel=ctx.role, turn_id=ctx.turn.id, transcript=ctx.transcript)


def _readiness(case) -> dict[str, Any]:
    r = check_readiness(case)
    return {
        "ready": r.ready,
        "insurer_set": r.insurer_set,
        "missing_fields": [spoken_label(k) for k in r.missing_mandatory],
        "needs_doctor_confirmation": [spoken_label(k) for k in r.needs_doctor_confirmation],
        "missing_documents": [d.label for d in r.documents if d.id in r.missing_documents],
        "summary": r.summary,
    }


# ---------------------------------------------------------------- reads


@tool("search_patients", "Find admitted patients by anything the user said about them: bed, name, diagnosis or condition in lay words, doctor, ward, age, gender. If nothing matches by keyword, returns everyone admitted so you can match by meaning (cancer = carcinoma, stone = calculus, heart = coronary).", {"query": {"type": "string", "description": "The user's description, e.g. 'the one with the cancer'"}}, required=["query"], targets_patient=False)
def search_patients(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    entries = patient_search.roster(ctx.db)
    hits = patient_search.search(entries, str(a.get("query", "")))
    rows = [{"bed": e.bed, "name": e.name, "age": e.age, "gender": e.gender, "diagnosis": e.diagnosis, "ward": e.ward, "doctor": e.doctor, "case": e.case_status or "no case yet"} for e in (hits or entries)]
    if hits:
        ctx.session.last_candidates = [e.bed for e in hits]
        ctx.data["candidates"] = rows[:8]
        return {"ok": True, "matches": rows[:8], "count": len(hits)}
    return {"ok": True, "matches": [], "note": "No keyword match. All admitted patients follow; pick by meaning, and if several fit, ask which.", "admitted": rows}


@tool("get_patient", "Overview of one patient in one call: identity, diagnosis, case status, every recorded field value with its verification status, what is missing for pre-auth, documents, hospital records not yet read, open doctor question, TPA queries.", {"bed": BED})
def get_patient(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    bed, case = resolve(ctx, a.get("bed"))
    adm = admission(ctx.db, bed)
    his = BY_BED.get(bed)
    out: dict[str, Any] = {"ok": True, "bed": bed, "patient": f"{adm.patient_name}, {adm.age} {adm.gender}" if adm else None, "ward": his.ward if his else None, "admitting_diagnosis": his.diagnosis if his else None}
    if case is None:
        out["case"] = "no cashless case yet"
        out["hospital_records_on_file"] = [hospital_records.label(k) for k in hospital_records.on_file(bed)]
        return out
    case_state.refresh_status(ctx.db, case)
    out.update(
        case_status=case.status,
        insurer=get_format(case.insurer_id).name if case.insurer_id and get_format(case.insurer_id) else None,
        treating_doctor=doctor_name(case),
        readiness=_readiness(case),
        documents=[d.filename for d in case.documents],
        hospital_records_not_read=[hospital_records.label(k) for k in hospital_records.not_yet_read(case)],
        package_generated=case.package_generated_at is not None,
        recorded=[f"{spoken_label(f.key)}: {f.value} [{'doctor-confirmed' if f.verification_status == 'doctor_confirmed' else 'unverified' if f.verification_status in ('extracted_unverified', 'stated_unverified') else f.verification_status}]" for f in case.fields if f.value and f.key not in ("bed_number", "patient_name", "age", "gender")][:24],
    )
    q = open_question(ctx.db, case.id)
    if q:
        out["doctor_question"] = {"id": q.id, "status": q.status, "asks": [spoken_label(k) for k in q.field_keys], "confirms": len(q.confirm_keys)}
    tq = ctx.db.scalars(select(TPAQuery).where(TPAQuery.case_id == case.id).order_by(TPAQuery.id.desc())).first()
    if tq:
        out["tpa_query"] = {"id": tq.id, "status": tq.status, "text": tq.query_text[:160]}
    ctx.data["case_id"] = case.id
    return out


@tool("get_fields", "Case field values with their source, evidence snippet and verification status. Omit keys for every recorded field plus what is missing.", {"bed": BED, "keys": KEYS})
def get_fields(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    keys = [k for k in (a.get("keys") or []) if k in FIELD_CATALOG]
    fields = [case.field(k) for k in keys] if keys else [f for f in case.fields if f.value]
    out = [field_view(f) for f in fields if f is not None]
    missing = [spoken_label(f.key) for f in case.fields if f.mandatory and not f.value] if not keys else []
    return {"ok": True, "bed": case.bed_number, "fields": out, "not_recorded": missing}


def _passages(text: str, size: int = 420) -> list[str]:
    chunks, cur = [], ""
    for line in text.splitlines():
        if len(cur) + len(line) > size and cur:
            chunks.append(cur.strip())
            cur = ""
        cur += line + "\n"
    if cur.strip():
        chunks.append(cur.strip())
    return chunks


def _terms(query: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9/]+", query.lower()) if len(w) >= 3 and w not in patient_search._STOP]
    out: list[str] = []
    for w in words:
        out += patient_search._SYNONYMS.get(w, [w])
    return out


@tool("search_documents", "Search the patient's attached documents and hospital records; returns the best matching passages with the document name. Use for questions about history, findings, reports, medicines.", {"bed": BED, "query": {"type": "string"}}, required=["query"])
def search_documents(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    bed, case = resolve(ctx, a.get("bed"))
    docs: dict[str, tuple[str, str]] = {}
    if case is not None:
        for d in case.documents:
            docs[d.filename] = (d.extracted_text, "attached to the case")
    for name, text in hospital_records.on_file(bed).values():
        docs.setdefault(name, (text, "hospital record, not yet read into the case"))
    terms = _terms(str(a.get("query", "")))
    scored = []
    for name, (text, where) in docs.items():
        for p in _passages(text):
            low = p.lower()
            score = sum(1 for t in terms if re.search(rf"\b{t}", low))
            if score:
                scored.append((score, name, where, p))
    scored.sort(key=lambda x: -x[0])
    hits = [{"document": n, "where": w, "passage": p} for _, n, w, p in scored[:4]]
    return {"ok": True, "bed": bed, "passages": hits, "documents_searched": list(docs), "note": "" if hits else "Nothing in the documents mentions this. Say it is not recorded; do not answer yes or no."}


@tool("get_readiness", "What is still missing before the pre-auth package can be generated for this patient.", {"bed": BED})
def get_readiness(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    case_state.refresh_status(ctx.db, case)
    return {"ok": True, "bed": case.bed_number, **_readiness(case)}


@tool("list_pending_cases", "All open cashless cases with status and number of pending items.", targets_patient=False)
def list_pending_cases(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, **v1.list_pending_cases(ctx.db, _v1ctx(ctx))}


@tool("list_doctor_followups", "Doctor questions still waiting: which doctor, which bed, status (pending, answered awaiting yes, skipped).", targets_patient=False)
def list_doctor_followups(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, **v1.list_doctor_followups(ctx.db, _v1ctx(ctx))}


@tool("get_audit", "Who changed what and when for a patient (optionally one field).", {"bed": BED, "key": {"type": "string"}})
def get_audit(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    q = select(AuditLog).where(AuditLog.case_id == case.id)
    if a.get("key"):
        q = q.where(AuditLog.field_key == a["key"])
    rows = ctx.db.scalars(q.order_by(AuditLog.id.desc()).limit(10)).all()
    return {"ok": True, "entries": [{"when": case_state.fmt_dt(r.timestamp), "actor": r.actor, "action": r.action, "field": r.field_key, "old": r.old_value, "new": r.new_value} for r in rows]}


# ---------------------------------------------------------------- coordinator writes

DESK = ("coordinator",)


@tool("create_case", "Open a cashless case for a bed. Fills identity from the admission register.", {"bed": BED}, roles=DESK, kind=WRITE, required=["bed"])
def create_case(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    bed, _ = resolve(ctx, a.get("bed"), activate=False)
    res = v1.create_case(ctx.db, _v1ctx(ctx), bed_number=bed)
    case = case_state.get_case(ctx.db, res["case_id"])
    ctx.session.active_bed, ctx.session.active_case_id = bed, case.id
    ctx.data["case_id"] = case.id
    unread = [hospital_records.label(k) for k in hospital_records.not_yet_read(case)]
    if res["existing"]:
        say = f"Bed {bed} already has an open case; continuing with it."
    else:
        adm = res["admission"]
        say = f"Created a cashless case for bed {bed}: {adm['name']}, {adm['age']}, {adm['gender'].lower()}." if adm else f"Created a cashless case for bed {bed}."
    ctx.says.append(say)
    return {"ok": True, "case_id": case.id, "existing": res["existing"], "say": say, "hospital_records_on_file": unread, "next": "Offer to read the hospital records if any are on file."}


def _amount(evidence: str, value: str) -> str:
    """A rupee amount the user actually said: the model's number if it appears in their words, else the largest number they said (never a bed number)."""
    said = [int(float(n.replace(",", ""))) for n in re.findall(r"\d{1,3}(?:,\d{2,3})+|\d+(?:\.\d+)?", nlu.words_to_digits(evidence))]
    said = [n for n in said if n >= 500]
    v = nlu.parse_amount(value)
    if v and (v in said or not said):
        return str(v)
    return str(max(said)) if said else value


def _normalize(key: str, value: str, evidence: str) -> str:
    """Format values the way the rules do (policy numbers, rupees, days), using the user's own words."""
    stated, _ = nlu.extract_coordinator_fields(evidence)
    same = next((s for s in stated if s.key == key), None)
    if same:
        return same.value
    if key in ("estimated_cost_total",):
        return _amount(evidence, value)
    if key == "expected_length_of_stay_days":
        d = re.sub(r"\D", "", nlu.words_to_digits(value))
        return d or value
    return value.strip()


@tool(
    "set_case_details",
    "Record details the coordinator stated this turn (policy number, insurer, stay, estimate, room, or clinical statements). Clinical values are saved as stated and unverified; only the doctor can confirm them.",
    {"bed": BED, "values": VALUES},
    roles=DESK,
    kind=WRITE,
    required=["values"],
)
def set_case_details(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    raw = [StatedValue(key=str(v.get("key", "")), value=str(v.get("value", "")), snippet=str(v.get("evidence", ""))) for v in (a.get("values") or []) if isinstance(v, dict)]
    kept = _deduplicate(_clean(raw, check_judgment=True))
    rejected = [v.key for v in raw if v.key not in {k.key for k in kept}]
    saved, refused, overwrite = [], [], None
    for sv in sorted(kept, key=lambda v: v.key != "insurer_name"):
        value = _normalize(sv.key, sv.value, sv.snippet)
        try:
            res = v1.set_field(ctx.db, _v1ctx(ctx), case_id=case.id, key=sv.key, value=value, snippet=sv.snippet)
        except ToolError as exc:
            refused.append({"key": sv.key, "reason": str(exc)})
            continue
        if res.get("needs_confirmation"):
            overwrite = {"key": sv.key, "old": res["old"], "new": res["new"], "evidence": sv.snippet}
            continue
        if res.get("changed"):
            ctx.changed.append(sv.key)
            saved.append({"key": sv.key, "label": spoken_label(sv.key), "value": case.field(sv.key).value})  # type: ignore[union-attr]
    out: dict[str, Any] = {"ok": bool(saved) or not (refused or rejected), "saved": saved}
    if refused or rejected:
        out["not_saved"] = refused + [{"key": k, "reason": "not stated clearly enough in the user's words"} for k in rejected]
    if overwrite:
        out["needs_overwrite"] = overwrite
        out["next"] = "This field is doctor-confirmed. If the user wants to change it, call overwrite_confirmed_field."
    if saved:
        ctx.says.append("Noted: " + "; ".join(f"{s['label']} {s['value']}" for s in saved) + ".")
    if case.insurer_id:
        out["insurer_format"] = get_format(case.insurer_id).name  # type: ignore[union-attr]
    return out


def _prepare_overwrite(ctx: TurnCtx, a: dict[str, Any]) -> str:
    case = need_case(ctx, a.get("bed"))
    key = str(a.get("key", ""))
    f = case.field(key)
    if f is None or key not in FIELD_CATALOG:
        raise ToolError(f"Unknown field {key}.")
    if not nlu.ground(str(a.get("evidence", "")), ctx.transcript):
        raise ToolError("The new value is not in what the user said.")
    return f"{spoken_label(key).capitalize()} for bed {case.bed_number} is confirmed by the doctor as '{f.value}'. Change it to '{a.get('value')}'? It will need the doctor's confirmation again."


@tool("overwrite_confirmed_field", "Change a doctor-confirmed field. Needs the user's spoken yes; the field becomes unverified again.", {"bed": BED, "key": {"type": "string", "enum": sorted(FIELD_CATALOG)}, "value": {"type": "string"}, "evidence": {"type": "string"}}, roles=DESK, kind=SENSITIVE, required=["key", "value", "evidence"], prepare=_prepare_overwrite)
def overwrite_confirmed_field(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    v1ctx = ToolContext(actor="agent", channel="coordinator", turn_id=ctx.turn.id, transcript=str(a.get("evidence", "")))
    res = v1.set_field(ctx.db, v1ctx, case_id=case.id, key=a["key"], value=a["value"], snippet=a["evidence"], allow_overwrite_confirmed=True)
    ctx.changed.append(a["key"])
    say = f"Updated {spoken_label(a['key'])} to '{res['value']}'. It needs the doctor's confirmation again."
    ctx.says.append(say)
    return {"ok": True, "say": say}


@tool("fetch_hospital_records", "Read this patient's clinical notes, reports and policy card from the hospital system into the case (values are grounded in the documents and stay unverified).", {"bed": BED}, roles=DESK, kind=WRITE)
def fetch_hospital_records(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    res = hospital_records.fetch(ctx.db, case)
    ctx.changed.extend(res["filled"])
    ctx.says.append(res["reply"])
    return {"ok": True, "say": res["reply"], "filled": [spoken_label(k) for k in res["filled"]], "readiness": _readiness(case)}


@tool("mark_document_attached", "Mark a required document as attached (the coordinator has the physical or scanned copy).", {"bed": BED, "document": {"type": "string", "enum": ["clinical_notes", "usg_report", "cbc_report", "id_proof", "policy_card"]}}, roles=DESK, kind=WRITE, required=["document"])
def mark_document_attached(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    res = v1.mark_document_attached(ctx.db, _v1ctx(ctx), case_id=case.id, document_id=str(a.get("document")))
    say = f"Marked the {res['label']} as attached for bed {case.bed_number}."
    ctx.says.append(say)
    return {"ok": True, "say": say, "readiness": _readiness(case)}


@tool("ask_doctor", "Send the treating doctor a voice question for this patient: missing clinical fields plus confirmation of unverified ones. Optionally only specific fields.", {"bed": BED, "keys": KEYS}, roles=DESK, kind=WRITE)
def ask_doctor(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    keys = [k for k in (a.get("keys") or []) if k in FIELD_CATALOG] or None
    res = v1.queue_doctor_question(ctx.db, _v1ctx(ctx), case_id=case.id, field_keys=keys)
    if not res["question_id"]:
        say = "Nothing needs the doctor right now: every clinical field is doctor-confirmed."
    else:
        say = f"I've sent {res['doctor']} a voice request for bed {case.bed_number}: " + ", ".join(spoken_label(k) for k in res["ask"]) + (f", plus confirming {len(res['confirm'])} fields from the notes" if res["confirm"] else "") + "."
    ctx.says.append(say)
    return {"ok": True, "say": say, "question_id": res["question_id"]}


@tool("register_tpa_query", "Log a query the TPA or insurer raised, and draft a response from doctor-confirmed facts only (asks the doctor if something is missing).", {"bed": BED, "query_text": {"type": "string", "description": "The TPA's query in the user's words"}}, roles=DESK, kind=WRITE, required=["query_text"])
def register_tpa_query(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    reg = v1.register_tpa_query(ctx.db, _v1ctx(ctx), case_id=case.id, text=str(a.get("query_text") or ctx.transcript))
    res = v1.draft_tpa_response(ctx.db, _v1ctx(ctx), query_id=reg["query_id"])
    ctx.says.append(res["reply"])
    return {"ok": True, "say": res["reply"], "drafted": res["drafted"], "asked_doctor": bool(res["doctor_question_id"])}


def _prepare_generate(ctx: TurnCtx, a: dict[str, Any]) -> str:
    case = need_case(ctx, a.get("bed"))
    r = check_readiness(case)
    if not r.ready:
        raise ToolError("Not ready, so it can't be generated: " + r.summary)
    fmt = get_format(case.insurer_id)
    return f"Shall I generate the pre-authorisation draft package for bed {case.bed_number}, {case.patient_name}, in the {fmt.name if fmt else ''} format?"


@tool("generate_package", "Generate the pre-auth draft package (form, checklist, source appendix, documents). Needs the user's spoken yes.", {"bed": BED}, roles=DESK, kind=SENSITIVE, prepare=_prepare_generate)
def generate_package(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    v1.generate_preauth_package(ctx.db, _v1ctx(ctx), case_id=case.id, confirmed=True)
    say = f"Done. The draft package for bed {case.bed_number} is ready to download; say \"download the PDF\" to save it. Please review it before approving."
    ctx.says.append(say)
    return {"ok": True, "say": say}


@tool(
    "download_file",
    "Download a PDF that already exists to the user's computer: the pre-auth package (default) or the TPA response letter. Does not generate anything; if the file doesn't exist it says what to do.",
    {"bed": BED, "which": {"type": "string", "enum": ["package", "tpa_response"], "description": "package = pre-auth draft package; tpa_response = latest TPA response letter"}},
    roles=DESK,
    kind=READ,
)
def download_file(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    which = a.get("which") or v1.download_kind(ctx.transcript)
    f = v1.find_download(ctx.db, _v1ctx(ctx), case_id=case.id, kind=str(which))
    ctx.data["download"] = {"url": f["url"], "filename": f["filename"]}
    say = f"Downloading the {f['label']} for bed {case.bed_number}: {f['filename']}."
    ctx.says.append(say)
    return {"ok": True, "say": say, "filename": f["filename"]}


def _prepare_approve(ctx: TurnCtx, a: dict[str, Any]) -> str:
    case = need_case(ctx, a.get("bed"))
    r = check_readiness(case)
    if not r.ready:
        raise ToolError("Not ready for approval: " + r.summary)
    if case.package_generated_at is None:
        raise ToolError("Generate the pre-auth package first, then approve it.")
    return f"Do you approve the pre-authorisation draft for bed {case.bed_number}, {case.patient_name}? ClaimProof won't submit it; you'll submit it through your TPA portal."


@tool("approve_case", "Mark the case approved by the coordinator (after the package is generated). Needs the user's spoken yes.", {"bed": BED}, roles=DESK, kind=SENSITIVE, prepare=_prepare_approve)
def approve_case(ctx: TurnCtx, a: dict[str, Any]) -> dict[str, Any]:
    case = need_case(ctx, a.get("bed"))
    v1.approve_case(ctx.db, _v1ctx(ctx), case_id=case.id, confirmed=True)
    say = f"Bed {case.bed_number} is marked approved by coordinator. Please submit it through your existing TPA portal."
    ctx.says.append(say)
    return {"ok": True, "say": say}
