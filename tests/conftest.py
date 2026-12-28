"""Pytest configuration: force tests onto a *_test database and set fake auth env vars."""
import os
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
from dotenv import load_dotenv

load_dotenv()

# Tests wipe tables, so they ignore DATABASE_URL (Neon) and use the local Docker database.
_raw_url = os.environ.get("TEST_DATABASE_URL", "postgresql://fitproof:fitproof@127.0.0.1:5433/fitproof")
_parsed = urlparse(_raw_url)
_db_name = _parsed.path.lstrip("/")
if not _db_name.endswith("_test"):
    _db_name = "fitproof_test"
os.environ["DATABASE_URL"] = urlunparse(_parsed._replace(path=f"/{_db_name}"))

if not os.environ["DATABASE_URL"].rsplit("/", 1)[-1].endswith("_test"):
    raise RuntimeError("Refusing to run tests against a non-_test database!")

os.environ["JWT_SECRET"] = "test-only-jwt-secret-key-at-least-32-chars-long"
os.environ["COOKIE_SECURE"] = "false"


def _ensure_test_database() -> None:
    """Create the *_test database if missing and apply schema.sql to it."""
    test_url = os.environ["DATABASE_URL"]
    parsed = urlparse(test_url)
    test_db = parsed.path.lstrip("/")
    admin_url = urlunparse(parsed._replace(path="/postgres"))

    with psycopg.connect(admin_url, autocommit=True) as conn:
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (test_db,)).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{test_db}"')

    with open("schema.sql", mode="r", encoding="utf-8") as f:
        schema_sql = f.read()
    with psycopg.connect(test_url, autocommit=True) as conn:
        conn.execute(schema_sql)


_ensure_test_database()


@pytest.fixture(autouse=True)
def clean_test_users() -> None:
    """Reset users and saved_results in the *_test database before each test."""
    db_url = os.environ["DATABASE_URL"]
    assert db_url.rsplit("/", 1)[-1].endswith("_test")
    with psycopg.connect(db_url) as conn:
        conn.execute("TRUNCATE TABLE saved_results, users RESTART IDENTITY CASCADE")
