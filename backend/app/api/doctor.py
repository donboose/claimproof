"""Doctor console: question queue and voice answers (simulated channel; telephony is a stub)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Case, DoctorQuestion
from ..schemas import DoctorAnswerIn, DoctorReply
from ..services import doctor_queue
from .serializers import question_view

router = APIRouter(prefix="/api/doctor", tags=["doctor"])

VISIBLE = ("pending", "answered_awaiting_confirmation", "skipped")


def _mine(db: Session, doctor_id: int):
    """Filter questions to one doctor's patients (same rule the doctor's agent uses for write access)."""
    from types import SimpleNamespace

    from ..agent.tools_doctor import is_my_patient
    from ..models import User

    user = db.get(User, doctor_id)
    if user is None:
        return lambda q: True
    ctx = SimpleNamespace(user_name=user.name)

    def check(q: DoctorQuestion) -> bool:
        case = db.get(Case, q.case_id)
        return case is not None and is_my_patient(ctx, case, case.bed_number)  # type: ignore[arg-type]

    return check


@router.get("/queue")
def queue(doctor_id: int | None = None, db: Session = Depends(get_db)) -> dict:
    open_qs = db.scalars(select(DoctorQuestion).where(DoctorQuestion.status.in_(VISIBLE)).order_by(DoctorQuestion.status != "answered_awaiting_confirmation", DoctorQuestion.status == "skipped", DoctorQuestion.id.desc())).all()
    recent = db.scalars(select(DoctorQuestion).where(DoctorQuestion.status == "confirmed").order_by(DoctorQuestion.resolved_at.desc()).limit(20 if doctor_id else 5)).all()
    if doctor_id:
        mine = _mine(db, doctor_id)
        open_qs, recent = [q for q in open_qs if mine(q)], [q for q in recent if mine(q)][:5]
    return {
        "open": [question_view(q, db.get(Case, q.case_id)) for q in open_qs],
        "recent": [question_view(q, db.get(Case, q.case_id)) for q in recent],
    }


@router.get("/questions/{question_id}")
def get_question(question_id: int, db: Session = Depends(get_db)) -> dict:
    q = db.get(DoctorQuestion, question_id)
    if q is None:
        raise HTTPException(404, "Question not found")
    return question_view(q, db.get(Case, q.case_id))


@router.post("/answer", response_model=DoctorReply)
def answer(body: DoctorAnswerIn, db: Session = Depends(get_db)) -> DoctorReply:
    """Doctor's spoken (or typed) answer. Without question_id, answers the most relevant open question."""
    q = db.get(DoctorQuestion, body.question_id) if body.question_id else None
    if q is None:
        q = db.scalars(select(DoctorQuestion).where(DoctorQuestion.status.in_(VISIBLE)).order_by(DoctorQuestion.status != "answered_awaiting_confirmation", DoctorQuestion.id.desc())).first()
    if q is None:
        q = db.scalars(select(DoctorQuestion).where(DoctorQuestion.status == "confirmed").order_by(DoctorQuestion.resolved_at.desc())).first()
    if q is None:
        raise HTTPException(404, "No question for the doctor right now")
    if q.status in ("confirmed", "superseded"):
        # A newer open question for the same case (e.g. a pending correction) takes precedence.
        newer = db.scalars(
            select(DoctorQuestion).where(DoctorQuestion.case_id == q.case_id, DoctorQuestion.id > q.id, DoctorQuestion.status.in_(VISIBLE)).order_by(DoctorQuestion.id.desc())
        ).first()
        q = newer or q
    if q.status == "skipped":
        q.status = "pending"
    reply = doctor_queue.record_answer(db, q, body.text.strip(), language=body.language)
    db.commit()
    return reply


@router.get("/telephony")
def telephony_status() -> dict:
    return {"configured": False, "note": "Real phone calls (Exotel/Twilio) are out of scope for the prototype; the doctor console simulates the call."}
