"""Mock hospital information system (HIS): the clinical notes, reports and policy cards already on file for each bed.

The coordinator never has to upload or click for these: the agent offers to read them, and "fetch the records" pulls them by voice.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy.orm import Session

from ..models import Case, utcnow
from ..seed.demo import DEFAULT_SAMPLE_SET, SAMPLE_DOCUMENTS, sample_text
from ..seed.patients import BY_BED, render_records
from . import case_state, documents

_LABELS = {
    "clinical_note": "clinical note",
    "usg_report": "ultrasound report",
    "investigation_report": "investigation report",
    "cbc_report": "CBC report",
    "policy_card": "policy card",
    "id_proof": "ID proof",
}


def all_records(bed: str) -> dict[str, tuple[str, str]]:
    """Every record the HIS will ever have for this bed: key -> (filename, text)."""
    date = case_state.fmt_dt(utcnow())[:10]
    if bed == "204":
        return {k: (SAMPLE_DOCUMENTS[k], sample_text(k)) for k in SAMPLE_DOCUMENTS}
    p = BY_BED.get(bed)
    return render_records(p, date) if p else {}


def on_file(bed: str) -> dict[str, tuple[str, str]]:
    """Records in the HIS right now. Bed 204's CBC report is still with the lab, so the missing-document check has something to find."""
    recs = all_records(bed)
    if bed == "204":
        return {k: v for k, v in recs.items() if k in DEFAULT_SAMPLE_SET}
    return recs


def label(key: str) -> str:
    return _LABELS.get(key, key.replace("_", " "))


def not_yet_read(case: Case) -> dict[str, tuple[str, str]]:
    attached = {d.filename for d in case.documents}
    return {k: v for k, v in on_file(case.bed_number).items() if v[0] not in attached}


def fetch(db: Session, case: Case, keys: tuple[str, ...] | None = None) -> dict[str, Any]:
    """Read records for the case's bed into the case (all on file, or the named keys even if not yet on file)."""
    from .samples import upload_summary

    recs = {k: v for k, v in all_records(case.bed_number).items() if k in keys} if keys else on_file(case.bed_number)
    attached = {d.filename for d in case.documents}
    todo = [(name, text) for name, text in recs.values() if name not in attached]
    # The model reads all records at once (one call's wait instead of one per document); storing them stays sequential.
    with ThreadPoolExecutor(max_workers=6) as pool:
        values = list(pool.map(lambda nt: documents.extract_fields(nt[1], documents.classify(nt[0], nt[1])), todo))
    results = [documents.attach_document(db, case, name, text.encode("utf-8"), "text/plain", actor="coordinator", extracted=vals) for (name, text), vals in zip(todo, values)]
    case_state.refresh_status(db, case)
    if not recs:
        return {
            "reply": f"There are no records for bed {case.bed_number} in the hospital system yet. You can tell me the details, or attach scanned papers on screen.",
            "reply_hi": f"बेड {case.bed_number} के रिकॉर्ड हॉस्पिटल सिस्टम में अभी नहीं हैं। आप जानकारी बोल सकते हैं।",
            "filled": [],
            "documents": [],
        }
    if not results:
        return {"reply": f"I've already read all the hospital records for bed {case.bed_number}.", "reply_hi": f"बेड {case.bed_number} के सारे रिकॉर्ड पहले ही पढ़ लिए हैं।", "filled": [], "documents": []}
    en, hi = upload_summary(case, results)
    return {"reply": en, "reply_hi": hi, "filled": [k for r in results for k in r.filled], "documents": [r.document.id for r in results]}
