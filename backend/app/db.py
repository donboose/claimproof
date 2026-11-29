"""Database engine and session helpers (PostgreSQL in compose, SQLite for local dev/tests)."""

from __future__ import annotations

import time
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


engine: Engine = _make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)


def configure(url: str) -> None:
    """Rebind the engine (used by tests to point at a temporary SQLite file)."""
    global engine
    engine = _make_engine(url)
    SessionLocal.configure(bind=engine)


def wait_for_db(attempts: int = 30, delay_s: float = 1.0) -> None:
    """Block until the database accepts connections (compose healthcheck covers most of this)."""
    for attempt in range(attempts):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception:  # noqa: BLE001 - any connection error means "not ready yet"
            if attempt == attempts - 1:
                raise
            time.sleep(delay_s)


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
