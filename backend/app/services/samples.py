"""'Load sample documents' for the demo, plus the spoken summary after any upload."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from ..models import Case, ConversationTurn
from ..seed.demo import DEFAULT_SAMPLE_SET, SAMPLE_DOCUMENTS, sample_text
from . import case_state, documents
from ..requirements import spoken_label
from .validation import check_readiness


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def upload_summary(case: Case, results: list[documents.DocumentResult]) -> tuple[str, str]:
    """Spoken summary: what was read, what was filled, what is still missing."""
    filled = list(dict.fromkeys(k for r in results for k in r.filled))
    r = check_readiness(case)
    labels = [spoken_label(k) for k in filled]  # type: ignore[union-attr]
    n_docs = len(results)
    en: list[str] = [f"I read {n_docs} document{'s' if n_docs != 1 else ''} and filled {len(filled)} field{'s' if len(filled) != 1 else ''} with source snippets" + (f": {_join(labels)}." if labels else ".")]
    hi: list[str] = [f"मैंने {n_docs} डॉक्यूमेंट पढ़े और {len(filled)} फ़ील्ड सोर्स के साथ भरे।"]
    notes = [r_.note for r_ in results if r_.note]
    if notes:
        en.append(" ".join(dict.fromkeys(notes)))
    clinical_missing = [k for k in r.missing_mandatory if case.field(k) and case.field(k).requires_doctor_confirmation]  # type: ignore[union-attr]
    other_missing = [k for k in r.missing_mandatory if k not in clinical_missing]
    if clinical_missing:
        names = _join([spoken_label(k) for k in clinical_missing])  # type: ignore[union-attr]
        en.append(f"Still missing: {names}.")
        hi.append(f"अभी बाकी है: {names}।")
    if other_missing:
        names = _join([spoken_label(k) for k in other_missing])  # type: ignore[union-attr]
        en.append(f"Also needed from you: {names}.")
        hi.append(f"आपसे यह भी चाहिए: {names}।")
    missing_docs = [d for d in r.documents if d.id in r.missing_documents]
    for d in missing_docs:
        keyword = d.label.split()[0].lower()
        mentioned = any(keyword in doc.extracted_text.lower() for doc in case.documents)
        if mentioned:
            en.append(f"The clinical note mentions a {d.label.split()[0]}, but the {d.label} is not attached.")
            hi.append(f"नोट में {d.label.split()[0]} का ज़िक्र है, लेकिन {d.label} अटैच नहीं है।")
        else:
            en.append(f"The {d.label} is not attached.")
            hi.append(f"{d.label} अटैच नहीं है।")
    if r.needs_doctor_confirmation:
        en.append(f"All {len(r.needs_doctor_confirmation)} clinical fields need doctor confirmation. Say 'ask the doctor' to send the questions.")
        hi.append(f"{len(r.needs_doctor_confirmation)} क्लिनिकल फ़ील्ड डॉक्टर से कन्फ़र्म करवाने हैं। ‘डॉक्टर से पूछो’ बोलिए।")
    return " ".join(en), " ".join(hi)


def load_sample_documents(db: Session, case: Case, keys: tuple[str, ...] = DEFAULT_SAMPLE_SET) -> dict[str, Any]:
    results = []
    existing = {d.filename for d in case.documents}
    for key in keys:
        name = SAMPLE_DOCUMENTS[key]
        if name in existing:
            continue
        results.append(documents.attach_document(db, case, name, sample_text(key).encode("utf-8"), "text/plain", actor="coordinator"))
    case_state.refresh_status(db, case)
    if not results:
        return {"reply": "The sample documents are already attached.", "reply_hi": "सैंपल डॉक्यूमेंट पहले से अटैच हैं।", "filled": [], "documents": []}
    en, hi = upload_summary(case, results)
    return {"reply": en, "reply_hi": hi, "filled": [k for r in results for k in r.filled], "documents": [r.document.id for r in results]}


def record_system_turn(db: Session, case: Case, label: str, reply: str, lang: str = "en") -> ConversationTurn:
    """Log a UI action (e.g. a document upload) in the coordinator conversation so the agent's summary is kept."""
    turn = ConversationTurn(case_id=case.id, channel="coordinator", speaker="coordinator_action", language_detected=lang, transcript=label, agent_reply=reply)
    db.add(turn)
    db.flush()
    case_state.emit(db, "conversation", case_id=case.id, turn_id=turn.id)
    return turn
