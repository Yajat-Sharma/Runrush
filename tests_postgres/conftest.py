"""
Tests on a real Postgres, built from migrations/ like the live database.

Point TEST_POSTGRES_URL at an empty, throwaway database on this machine:

    TEST_POSTGRES_URL=postgresql://postgres@127.0.0.1:5432/runrush_test python -m pytest tests_postgres

`python scripts/check.py --postgres` starts one for you.
"""

import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

URL = os.environ.get("TEST_POSTGRES_URL", "")
if not URL:
    pytest.exit("Set TEST_POSTGRES_URL to a throwaway local database (see tests_postgres/conftest.py).", returncode=2)
if urlsplit(URL).hostname not in ("localhost", "127.0.0.1", "::1"):
    pytest.exit("TEST_POSTGRES_URL must be on this machine: these tests erase the database.", returncode=2)

# Set before the app is imported, so a developer's .env can never win
os.environ.update(
    DATABASE_URL=URL, APPROVED_TEST_DB_URL=URL, TESTING="1", FLASK_ENV="testing", SECRET_KEY="test-only",
    GOOGLE_CLIENT_ID="test", GOOGLE_CLIENT_SECRET="test", ADMIN_USER_ID="0", CRON_SECRET="test-cron",
    GEMINI_API_KEY="", RESEND_API_KEY="", VAPID_PRIVATE_KEY="", VAPID_PUBLIC_KEY="",
)


def _build_from_migrations():
    import psycopg2
    conn = psycopg2.connect(URL)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
    for path in sorted((ROOT / "migrations").glob("[0-9]*.sql")):
        if "rollback" not in path.name:
            cur.execute(path.read_text(encoding="utf-8"))
    conn.close()


@pytest.fixture(scope="session")
def app():
    _build_from_migrations()
    import app as app_module
    import db
    from extensions import limiter
    assert db.DATABASE_URL == URL
    limiter.enabled = False
    flask_app = app_module.app
    flask_app.config.update(TESTING=True, WTF_CSRF_ENABLED=False, PROPAGATE_EXCEPTIONS=False)
    os.environ.pop("TESTING")  # the live server tops up its tables when it starts
    try:
        with flask_app.app_context():
            app_module._apply_startup_schema_updates()
    finally:
        os.environ["TESTING"] = "1"
    return flask_app


@pytest.fixture
def sql(app):
    def run(statement, params=()):
        from db import get_db
        with app.app_context():
            conn = get_db()
            cursor = conn.execute(statement, params)
            found = [dict(r) for r in cursor.fetchall()] if cursor._cursor.description else None
            conn.commit()
            return found
    return run


@pytest.fixture
def sign_up(app):
    def make(username, **onboarding):
        client = app.test_client()
        client.post("/register", data={"username": username, "pin": "1234"})
        client.post("/onboarding", data={"display_name": username, "profile_emoji": "🏃🏻", **onboarding})
        return client
    return make
