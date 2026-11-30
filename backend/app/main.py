"""FastAPI entrypoint: API routers, static frontend on the same port, startup DB init."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import db, models  # noqa: F401 - models registers tables
from .api import agent, cases, doctor, documents, events, system, tpa, voice
from .config import get_settings
from .seed.demo import seed_all

log = logging.getLogger("claimproof")


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.wait_for_db()
    db.Base.metadata.create_all(db.engine)
    with db.SessionLocal() as session:
        if seed_all(session):
            log.info("Seeded synthetic demo data")
    yield


app = FastAPI(title="ClaimProof", version="0.1.0", lifespan=lifespan)
for _router in (system.router, cases.router, agent.router, documents.router, doctor.router, tpa.router, events.router, voice.router):
    app.include_router(_router)


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception) -> JSONResponse:
    log.exception("Unhandled error: %s", exc)
    return JSONResponse(status_code=500, content={"error": "Something went wrong on the server. Please retry."})


_static = get_settings().static_dir
if (_static / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
def spa(full_path: str):
    """Serve the React app for every non-API path (client-side routing)."""
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"error": "Not found"})
    candidate = (_static / full_path).resolve()
    if full_path and candidate.is_file() and _static.resolve() in candidate.parents:
        return FileResponse(candidate)
    index = _static / "index.html"
    if index.is_file():
        return FileResponse(index)
    return HTMLResponse("<h1>ClaimProof</h1><p>Frontend not built. Run <code>npm run build</code> in frontend/.</p>")
