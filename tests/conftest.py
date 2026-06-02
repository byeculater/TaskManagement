import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

import app.handlers  # noqa: F401 — register built-in handlers
from app.db.session import SessionLocal, engine, get_db
from app.main import app

_TRUNCATE_SQL = text(
    "TRUNCATE TABLE worker_leases, task_log_chunks, task_checkpoints, "
    "task_runs, task_schedules, tasks, task_groups, workers CASCADE"
)


@pytest.fixture(scope="session", autouse=True)
def require_postgres() -> None:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        pytest.skip(f"PostgreSQL unavailable (integration tests skipped): {exc}")


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(autouse=True)
def clean_db() -> None:
    with engine.connect() as conn:
        conn.execute(_TRUNCATE_SQL)
        conn.commit()


@pytest.fixture
def client(db):
    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
