"""Required-field check, supporting-document checklist and readiness summary."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..models import Case, CaseField, Document
from ..requirements import InsurerFormat, RequiredDocument, get_format


@dataclass
class DocStatus:
    id: str
    label: str
    mandatory: bool
    attached: bool
    how: str  # "uploaded: <filename>" | "marked attached" | ""


@dataclass
class Readiness:
    ready: bool
    insurer_set: bool
    complete_fields: list[str] = field(default_factory=list)
    missing_mandatory: list[str] = field(default_factory=list)
    needs_doctor_confirmation: list[str] = field(default_factory=list)
    disputed: list[str] = field(default_factory=list)
    documents: list[DocStatus] = field(default_factory=list)
    missing_documents: list[str] = field(default_factory=list)
    required_total: int = 0
    required_verified: int = 0
    summary: str = ""
    summary_hi: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def document_matches(req: RequiredDocument, doc: Document) -> bool:
    if doc.doc_type not in req.doc_types:
        return False
    if not req.keywords:
        return True
    haystack = f"{doc.filename}\n{doc.extracted_text[:600]}".lower()
    return any(k in haystack for k in req.keywords)


def document_checklist(case: Case, fmt: InsurerFormat | None) -> list[DocStatus]:
    if fmt is None:
        return []
    out: list[DocStatus] = []
    dx = case.field("provisional_diagnosis")
    for req in fmt.required_documents:
        if not req.applies_to(dx.value if dx else None):
            continue
        match = next((d for d in case.documents if document_matches(req, d)), None)
        if match:
            out.append(DocStatus(req.id, req.label, req.mandatory, True, f"uploaded: {match.filename}"))
        elif req.id in (case.marked_attached or []):
            out.append(DocStatus(req.id, req.label, req.mandatory, True, "marked attached by coordinator"))
        else:
            out.append(DocStatus(req.id, req.label, req.mandatory, False, ""))
    return out


def field_is_verified(f: CaseField) -> bool:
    """Admin/patient fields count once filled; clinical fields only once doctor-confirmed."""
    if not f.value or f.verification_status == "disputed":
        return False
    return f.verification_status == "doctor_confirmed" if f.requires_doctor_confirmation else True


def check_readiness(case: Case) -> Readiness:
    fmt = get_format(case.insurer_id)
    in_scope = [f for f in case.fields if f.in_format]
    required = [f for f in in_scope if f.mandatory]
    r = Readiness(ready=False, insurer_set=fmt is not None)
    r.complete_fields = [f.key for f in in_scope if f.value]
    r.missing_mandatory = [f.key for f in required if not f.value]
    r.needs_doctor_confirmation = [
        f.key for f in in_scope if f.value and f.requires_doctor_confirmation and f.verification_status not in ("doctor_confirmed", "disputed")
    ]
    r.disputed = [f.key for f in in_scope if f.verification_status == "disputed"]
    r.documents = document_checklist(case, fmt)
    r.missing_documents = [d.id for d in r.documents if d.mandatory and not d.attached]
    r.required_total = len(required)
    r.required_verified = sum(1 for f in required if field_is_verified(f))
    r.ready = bool(
        fmt is not None
        and required
        and not r.missing_mandatory
        and not r.needs_doctor_confirmation
        and not r.disputed
        and not r.missing_documents
    )
    r.summary, r.summary_hi = spoken_summary(case, r)
    return r


def _labels(case: Case, keys: list[str]) -> list[str]:
    out = []
    for k in keys:
        f = case.field(k)
        out.append((f.label if f else k).lower())
    return out


def _join(items: list[str], conj: str = "and") -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + f" {conj} " + items[-1]


def spoken_summary(case: Case, r: Readiness) -> tuple[str, str]:
    bed = f"Bed {case.bed_number}" if case.bed_number else f"Case {case.id}"
    if not r.insurer_set:
        return (
            f"{bed}: I still need the insurer or TPA name so I can check its required fields.",
            f"{bed}: इंश्योरर या TPA का नाम बताइए, तभी मैं ज़रूरी फ़ील्ड चेक कर पाऊँगी।",
        )
    if r.ready:
        return (
            f"{bed} is ready for pre-authorisation review: all {r.required_total} required fields are complete and every clinical field is doctor-confirmed. Say 'generate the pre-auth form' when you're ready.",
            f"{bed} प्री-ऑथ रिव्यू के लिए तैयार है: सभी {r.required_total} ज़रूरी फ़ील्ड पूरे हैं और क्लिनिकल फ़ील्ड डॉक्टर ने कन्फ़र्म कर दिए हैं।",
        )
    docs = {d.id: d.label for d in r.documents}
    parts_en: list[str] = [f"{bed} is not ready yet. {r.required_verified} of {r.required_total} required fields are complete and verified."]
    parts_hi: list[str] = [f"{bed} अभी तैयार नहीं है। {r.required_total} में से {r.required_verified} ज़रूरी फ़ील्ड पूरे और वेरिफ़ाइड हैं।"]
    if r.missing_mandatory:
        names = _join(_labels(case, r.missing_mandatory[:4]))
        more = f" and {len(r.missing_mandatory) - 4} more" if len(r.missing_mandatory) > 4 else ""
        parts_en.append(f"Missing: {names}{more}.")
        parts_hi.append(f"बाकी है: {names}{more}।")
    if r.needs_doctor_confirmation:
        n = len(r.needs_doctor_confirmation)
        parts_en.append(f"{n} clinical field{'s' if n != 1 else ''} still need{'s' if n == 1 else ''} doctor confirmation.")
        parts_hi.append(f"{n} क्लिनिकल फ़ील्ड पर डॉक्टर का कन्फ़र्मेशन बाकी है।")
    if r.disputed:
        parts_en.append(f"Disputed: {_join(_labels(case, r.disputed))}.")
        parts_hi.append(f"विवादित: {_join(_labels(case, r.disputed))}।")
    if r.missing_documents:
        names = _join([docs[d] for d in r.missing_documents])
        parts_en.append(f"Documents not attached: {names}.")
        parts_hi.append(f"ये डॉक्यूमेंट अटैच नहीं हैं: {names}।")
    return " ".join(parts_en), " ".join(parts_hi)
