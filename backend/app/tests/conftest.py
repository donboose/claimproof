"""Test setup: every test gets a fresh SQLite database seeded with demo data, in demo mode (no keys)."""

from __future__ import annotations

import os

for _k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "SARVAM_API_KEY", "LLM_PROVIDER"):
    os.environ.pop(_k, None)
os.environ["DATABASE_URL"] = "sqlite:///./.pytest-bootstrap.db"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import db as dbmod  # noqa: E402
from app import models  # noqa: E402,F401
from app.seed.demo import seed_all  # noqa: E402


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")  # e.g. a throwaway PostgreSQL, to catch dialect differences


@pytest.fixture(autouse=True)
def fresh_db(tmp_path):
    dbmod.configure(TEST_DATABASE_URL or f"sqlite:///{tmp_path / 'test.db'}")
    if TEST_DATABASE_URL:
        dbmod.Base.metadata.drop_all(dbmod.engine)
    dbmod.Base.metadata.create_all(dbmod.engine)
    with dbmod.SessionLocal() as s:
        seed_all(s)
    yield
    dbmod.engine.dispose()


@pytest.fixture
def db():
    with dbmod.SessionLocal() as s:
        yield s


@pytest.fixture
def client():
    from app.main import app

    with TestClient(app) as c:
        yield c
