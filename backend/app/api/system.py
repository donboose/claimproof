"""System status endpoints."""

from fastapi import APIRouter

from ..config import provider_status

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/status")
def status() -> dict:
    return {"app": "ClaimProof", "ok": True, **provider_status()}
