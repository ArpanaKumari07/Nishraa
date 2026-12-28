"""Password hashing (Argon2) and JWT cookie authentication helpers."""
from datetime import datetime, timedelta, timezone
import os
import threading

import jwt
import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from dotenv import load_dotenv
from fastapi import HTTPException, Request

from common import get_conn

COOKIE_NAME = "access_token"
JWT_ALGORITHM = "HS256"
TOKEN_TTL_HOURS = 2
MIN_SECRET_LEN = 32

_ph = PasswordHasher()
# Cap concurrent Argon2 operations at 2 to stay within 512 MB RAM on free-tier hosting.
_argon2_sem = threading.Semaphore(2)
# Pre-computed dummy hash so unknown-email login checks take similar time to real checks.
DUMMY_HASH = _ph.hash("dummy-password-for-timing")


def get_jwt_secret() -> str:
    load_dotenv()
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < MIN_SECRET_LEN:
        raise RuntimeError(
            f"JWT_SECRET must be set and at least {MIN_SECRET_LEN} characters long."
        )
    return secret


def get_cookie_secure() -> bool:
    load_dotenv()
    raw = (os.environ.get("COOKIE_SECURE") or "").strip().lower()
    if raw == "true":
        return True
    if raw == "false":
        return False
    raise RuntimeError("COOKIE_SECURE must be set to 'true' or 'false'.")


def validate_auth_config() -> None:
    """Validate auth environment variables at API startup."""
    get_jwt_secret()
    get_cookie_secure()


def hash_password(password: str) -> str:
    with _argon2_sem:
        return _ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        with _argon2_sem:
            return _ph.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(hours=TOKEN_TTL_HOURS),
    }
    return jwt.encode(payload, get_jwt_secret(), algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> int:
    try:
        payload = jwt.decode(
            token,
            get_jwt_secret(),
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        return int(payload["sub"])
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Not authenticated.") from exc


def get_current_user(request: Request) -> dict:
    """FastAPI dependency that validates the HttpOnly JWT cookie and returns id, name, email."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated.")

    user_id = decode_access_token(token)
    try:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT id, name, email FROM users WHERE id = %s",
                (user_id,),
            ).fetchone()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable. Please try again later.",
        ) from exc

    if not row:
        raise HTTPException(status_code=401, detail="Not authenticated.")
    return {"id": row[0], "name": row[1], "email": row[2]}


def get_optional_user(request: Request) -> dict | None:
    """Return user dict if cookie is present and valid, None if no cookie, or 401 if invalid."""
    if not request.cookies.get(COOKIE_NAME):
        return None
    return get_current_user(request)
