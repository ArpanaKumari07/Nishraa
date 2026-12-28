"""FastAPI backend for Nishraa: auth, history, job matching, GitHub evidence, and static React serving."""
from contextlib import asynccontextmanager
import ipaddress
import json
import logging
import os
import re
import threading
import time

import psycopg
import uvicorn
from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import APIError, RateLimitError
from pydantic import BaseModel, Field, ValidationError
from starlette.formparsers import MultiPartParser

from agent import inspect_repo
from auth import (
    COOKIE_NAME,
    DUMMY_HASH,
    create_access_token,
    get_cookie_secure,
    get_current_user,
    get_optional_user,
    hash_password,
    validate_auth_config,
    verify_password,
)
from candidate_profile import extract_profile, read_resume
from common import get_conn
from evidence import score_repo, verify_report
from match import search_with_dealbreakers
from questions import generate_questions, verify_questions
from rerank import is_senior, rerank, verify_quote

MAX_PDF_BYTES = 5 * 1024 * 1024
MAX_REQUEST_BYTES = 6 * 1024 * 1024
MAX_WISHES_LEN = 500
REPO_PATTERN = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
FRONTEND_DIST = os.path.join("frontend", "dist")

# Keep multipart uploads up to 6 MB in memory so resumes never touch disk.
MultiPartParser.spool_max_size = MAX_REQUEST_BYTES

USER_LIMIT_PER_HOUR = 10
GUEST_DAILY_LIMIT = 2
GUEST_WINDOW_SECONDS = 86400
GLOBAL_LIMIT_PER_HOUR = 60
GLOBAL_LIMIT_PER_DAY = int(os.environ.get("GLOBAL_LIMIT_PER_DAY", "100"))
RATE_WINDOW_SECONDS = 3600
SIGNUP_LIMIT_PER_HOUR = 5
LOGIN_FAIL_LIMIT = 5
LOGIN_FAIL_WINDOW_SECONDS = 900

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("job_match_api")

_rate_lock = threading.Lock()
_user_hits: dict[int, list[float]] = {}
_guest_hits: dict[tuple[str, str], list[float]] = {}
_global_hits: list[float] = []
_global_daily_hits: list[float] = []
_signup_hits: dict[str, list[float]] = {}
_login_fails: dict[str, list[float]] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    validate_auth_config()
    yield


app = FastAPI(title="Nishraa API", lifespan=lifespan)


class EvidenceRequest(BaseModel):
    repo: str


class SignupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=128)


@app.middleware("http")
async def check_post_content_length(request: Request, call_next):
    """Reject POST requests missing Content-Length or exceeding 6 MB before reading body."""
    if request.method == "POST":
        raw_len = request.headers.get("content-length")
        if raw_len is None:
            return JSONResponse(status_code=411, content={"detail": "Content-Length header is required."})
        try:
            content_len = int(raw_len)
        except ValueError:
            return JSONResponse(status_code=400, content={"detail": "Invalid Content-Length header."})
        if content_len > MAX_REQUEST_BYTES:
            return JSONResponse(status_code=413, content={"detail": "Request body exceeds 6 MB limit."})
    return await call_next(request)


@app.exception_handler(RequestValidationError)
def validation_exception_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # Never echo raw input values so passwords cannot appear in 422 error responses.
    fields = []
    for err in exc.errors():
        loc = err.get("loc") or []
        if loc:
            fields.append(str(loc[-1]))
    detail = "Invalid input for: " + ", ".join(dict.fromkeys(fields)) if fields else "Invalid input."
    return JSONResponse(status_code=422, content={"detail": detail})


@app.exception_handler(Exception)
def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("endpoint=%s status=500 error_type=%s", request.url.path, exc.__class__.__name__)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


def _prune(timestamps: list[float], now: float, window: int = RATE_WINDOW_SECONDS) -> list[float]:
    cutoff = now - window
    return [ts for ts in timestamps if ts > cutoff]


def _client_ip(request: Request) -> str:
    header_name = (os.environ.get("CLIENT_IP_HEADER") or "").strip()
    if header_name:
        raw = (request.headers.get(header_name) or "").strip()
        if raw and "," not in raw:
            try:
                return str(ipaddress.ip_address(raw))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


def _check_signup_limit(ip: str) -> None:
    now = time.monotonic()
    with _rate_lock:
        hits = _prune(_signup_hits.get(ip, []), now, RATE_WINDOW_SECONDS)
        if len(hits) >= SIGNUP_LIMIT_PER_HOUR:
            _signup_hits[ip] = hits
            raise HTTPException(
                status_code=429,
                detail="Too many signup attempts. Please try again later.",
            )
        hits.append(now)
        _signup_hits[ip] = hits


def _acquire_login_slot(key: str) -> float:
    """Atomically check and record a login attempt inside the lock before password verification."""
    now = time.monotonic()
    with _rate_lock:
        hits = _prune(_login_fails.get(key, []), now, LOGIN_FAIL_WINDOW_SECONDS)
        if len(hits) >= LOGIN_FAIL_LIMIT:
            _login_fails[key] = hits
            raise HTTPException(
                status_code=429,
                detail="Too many failed login attempts. Please try again in 15 minutes.",
            )
        hits.append(now)
        _login_fails[key] = hits
    return now


def _release_login_slot(key: str, ts: float) -> None:
    with _rate_lock:
        hits = _login_fails.get(key, [])
        if ts in hits:
            hits.remove(ts)


def _clear_login_fails(key: str) -> None:
    with _rate_lock:
        _login_fails.pop(key, None)


def _acquire_request_slot(user: dict | None, ip: str, kind: str) -> float:
    """Atomically check all limits before counting, then record global + user/guest hits."""
    now = time.monotonic()
    with _rate_lock:
        global _global_hits, _global_daily_hits
        _global_hits = _prune(_global_hits, now, RATE_WINDOW_SECONDS)
        if len(_global_hits) >= GLOBAL_LIMIT_PER_HOUR:
            raise HTTPException(
                status_code=429,
                detail="Global hourly request limit reached. Please try again later.",
            )

        _global_daily_hits = _prune(_global_daily_hits, now, GUEST_WINDOW_SECONDS)
        if len(_global_daily_hits) >= GLOBAL_LIMIT_PER_DAY:
            raise HTTPException(
                status_code=429,
                detail="Nishraa has reached its limit for today. Please try again tomorrow.",
            )

        if user is not None:
            uid = user["id"]
            hits = _prune(_user_hits.get(uid, []), now, RATE_WINDOW_SECONDS)
            if len(hits) >= USER_LIMIT_PER_HOUR:
                _user_hits[uid] = hits
                raise HTTPException(
                    status_code=429,
                    detail=f"Rate limit exceeded ({USER_LIMIT_PER_HOUR} requests/hour). Please try again later.",
                )
            hits.append(now)
            _user_hits[uid] = hits
        else:
            key = (ip, kind)
            hits = _prune(_guest_hits.get(key, []), now, GUEST_WINDOW_SECONDS)
            if len(hits) >= GUEST_DAILY_LIMIT:
                _guest_hits[key] = hits
                raise HTTPException(
                    status_code=429,
                    detail=f"Guest daily limit reached ({GUEST_DAILY_LIMIT} {kind} checks/day). Log in for higher limits.",
                )
            hits.append(now)
            _guest_hits[key] = hits

        _global_hits.append(now)
        _global_daily_hits.append(now)
    return now


def _release_request_slot(user: dict | None, ip: str, kind: str, ts: float) -> None:
    """Refund a user/guest try after a 429/500/502/503 failure while keeping the global count."""
    with _rate_lock:
        if user is not None:
            hits = _user_hits.get(user["id"], [])
            if ts in hits:
                hits.remove(ts)
        else:
            hits = _guest_hits.get((ip, kind), [])
            if ts in hits:
                hits.remove(ts)


def _save_result(user_id: int, kind: str, payload: dict) -> None:
    """Save a match or evidence result for a logged-in user; log only error type on failure."""
    try:
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO saved_results (user_id, type, result) VALUES (%s, %s, %s::jsonb)",
                (user_id, kind, json.dumps(payload)),
            )
    except Exception as exc:
        logger.error("save_result_failed error_type=%s", exc.__class__.__name__)


def _log_request(
    endpoint: str, status: int, start: float, llm_calls: int, error_type: str | None = None
) -> None:
    """Log only endpoint, status, duration, LLM calls, and optional error type — never personal data."""
    elapsed = time.perf_counter() - start
    if error_type:
        logger.error(
            "endpoint=%s status=%d duration=%.2fs llm_calls=%d error_type=%s",
            endpoint, status, elapsed, llm_calls, error_type,
        )
    else:
        logger.info("endpoint=%s status=%d duration=%.2fs llm_calls=%d", endpoint, status, elapsed, llm_calls)


def _is_valid_repo(repo: str) -> bool:
    if not REPO_PATTERN.match(repo):
        return False
    owner, name = repo.split("/", 1)
    return owner not in (".", "..") and name not in (".", "..")


def partition_verdicts(verdicts: list, jobs: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split ranked jobs into top 5 matches and set_aside using only the first verdict per job."""
    verdict_by_idx: dict[int, object] = {}
    for v in verdicts:
        if 0 <= v.job_id < len(jobs) and v.job_id not in verdict_by_idx:
            verdict_by_idx[v.job_id] = v

    good = [v for v in verdict_by_idx.values() if v.score >= 6]
    good.sort(key=lambda v: v.score, reverse=True)
    kept_verdicts = good[:5]
    kept_indices = {v.job_id for v in kept_verdicts}

    matches = []
    for v in kept_verdicts:
        job = jobs[v.job_id]
        verify_quote(v, job)
        matches.append({
            "job_id": job["id"],
            "title": job["title"],
            "company": job["company"],
            "location": job["location"],
            "remote": job["remote"],
            "score": v.score,
            "why_it_fits": v.why_it_fits,
            "quote": v.quote,
            "what_to_check": v.what_to_check,
        })

    set_aside = []
    for idx, job in enumerate(jobs):
        if idx in kept_indices:
            continue
        v = verdict_by_idx.get(idx)
        if v is None:
            reason = "not ranked"
        elif v.score >= 6:
            reason = "good fit, but not in the top 5"
        elif is_senior(job["title"]):
            reason = "senior role"
        elif not v.level_fits:
            reason = "level does not fit"
        else:
            reason = "weak fit"
        set_aside.append({
            "job_id": job["id"],
            "title": job["title"],
            "company": job["company"],
            "reason": reason,
        })

    return matches, set_aside


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.post("/api/auth/signup")
def signup(request: Request, body: SignupRequest, response: Response) -> dict:
    start = time.perf_counter()
    if "\x00" in body.name or "\x00" in body.email:
        _log_request("/api/auth/signup", 422, start, 0)
        raise HTTPException(status_code=422, detail="NUL characters are not allowed.")
    name = body.name.strip()
    email = body.email.strip().lower()
    if not name or not EMAIL_PATTERN.match(email):
        _log_request("/api/auth/signup", 422, start, 0)
        raise HTTPException(status_code=422, detail="Please enter a valid name and email.")

    try:
        _check_signup_limit(_client_ip(request))
    except HTTPException as exc:
        _log_request("/api/auth/signup", exc.status_code, start, 0)
        raise

    pw_hash = hash_password(body.password)
    try:
        with get_conn() as conn:
            row = conn.execute(
                """
                INSERT INTO users (name, email, password_hash)
                VALUES (%s, %s, %s)
                RETURNING id, name, email
                """,
                (name, email, pw_hash),
            ).fetchone()
    except psycopg.errors.UniqueViolation as exc:
        _log_request("/api/auth/signup", 409, start, 0)
        raise HTTPException(
            status_code=409,
            detail="An account with this email already exists.",
        ) from exc
    except psycopg.Error as exc:
        _log_request("/api/auth/signup", 503, start, 0, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable. Please try again later.",
        ) from exc

    token = create_access_token(row[0])
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=get_cookie_secure(),
    )
    _log_request("/api/auth/signup", 200, start, 0)
    return {"id": row[0], "name": row[1], "email": row[2]}


@app.post("/api/auth/login")
def login(request: Request, body: LoginRequest, response: Response) -> dict:
    start = time.perf_counter()
    if "\x00" in body.email:
        _log_request("/api/auth/login", 422, start, 0)
        raise HTTPException(status_code=422, detail="NUL characters are not allowed.")
    email = body.email.strip().lower()
    fail_key = f"{email}|{_client_ip(request)}"

    try:
        attempt_ts = _acquire_login_slot(fail_key)
    except HTTPException as exc:
        _log_request("/api/auth/login", exc.status_code, start, 0)
        raise

    try:
        with get_conn() as conn:
            row = conn.execute(
                "SELECT id, name, email, password_hash FROM users WHERE email = %s",
                (email,),
            ).fetchone()
    except psycopg.Error as exc:
        _release_login_slot(fail_key, attempt_ts)
        _log_request("/api/auth/login", 503, start, 0, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable. Please try again later.",
        ) from exc

    if not row:
        verify_password(body.password, DUMMY_HASH)
        _log_request("/api/auth/login", 401, start, 0)
        raise HTTPException(status_code=401, detail="Email or password is incorrect")

    if not verify_password(body.password, row[3]):
        _log_request("/api/auth/login", 401, start, 0)
        raise HTTPException(status_code=401, detail="Email or password is incorrect")

    _clear_login_fails(fail_key)
    token = create_access_token(row[0])
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=get_cookie_secure(),
    )
    _log_request("/api/auth/login", 200, start, 0)
    return {"id": row[0], "name": row[1], "email": row[2]}


@app.post("/api/auth/logout")
def logout(response: Response) -> dict:
    response.delete_cookie(
        key=COOKIE_NAME,
        httponly=True,
        samesite="lax",
        secure=get_cookie_secure(),
    )
    return {"ok": True}


@app.get("/api/auth/me")
def auth_me(user: dict = Depends(get_current_user)) -> dict:
    return {"id": user["id"], "name": user["name"], "email": user["email"]}


@app.post("/api/match")
def match_resume(
    request: Request,
    file: UploadFile = File(...),
    wishes: str = Form(...),
) -> dict:
    start = time.perf_counter()
    llm_calls = 0

    cleaned_wishes = wishes.strip()
    if not cleaned_wishes or len(cleaned_wishes) > MAX_WISHES_LEN:
        _log_request("/api/match", 422, start, llm_calls)
        raise HTTPException(
            status_code=422,
            detail=f"Wishes must be between 1 and {MAX_WISHES_LEN} characters.",
        )

    filename = (file.filename or "").lower()
    if not filename.endswith(".pdf"):
        _log_request("/api/match", 400, start, llm_calls)
        raise HTTPException(status_code=400, detail="Please upload a .pdf file.")

    raw = file.file.read(MAX_PDF_BYTES + 1)
    if len(raw) > MAX_PDF_BYTES:
        _log_request("/api/match", 400, start, llm_calls)
        raise HTTPException(status_code=400, detail="Resume PDF must be 5 MB or smaller.")

    if not raw.startswith(b"%PDF-"):
        _log_request("/api/match", 400, start, llm_calls)
        raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF.")

    try:
        resume_text = read_resume(raw)
    except ValueError as exc:
        _log_request("/api/match", 400, start, llm_calls)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    ip = _client_ip(request)
    try:
        user = get_optional_user(request)
        slot_ts = _acquire_request_slot(user, ip, "match")
    except HTTPException as exc:
        _log_request("/api/match", exc.status_code, start, llm_calls)
        raise

    try:
        profile = extract_profile(resume_text, cleaned_wishes)
        llm_calls += 1
        jobs, dealbreaker_aside = search_with_dealbreakers(profile, limit=20)
        if not jobs:
            if user is not None:
                _save_result(user["id"], "match", {"matches": [], "set_aside": dealbreaker_aside})
            _log_request("/api/match", 200, start, llm_calls)
            return {"profile": profile.model_dump(), "matches": [], "set_aside": dealbreaker_aside}

        verdicts = rerank(profile.model_dump_json(), jobs)
        llm_calls += 1
        matches, ai_aside = partition_verdicts(verdicts, jobs)
    except psycopg.Error as exc:
        _release_request_slot(user, ip, "match", slot_ts)
        _log_request("/api/match", 503, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=503,
            detail="Job database is unavailable. Please try again later.",
        ) from exc
    except RateLimitError as exc:
        _release_request_slot(user, ip, "match", slot_ts)
        _log_request("/api/match", 429, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=429,
            detail="AI provider rate limit hit. Please wait a moment and try again.",
        ) from exc
    except (APIError, ValidationError, RuntimeError) as exc:
        _release_request_slot(user, ip, "match", slot_ts)
        _log_request("/api/match", 502, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=502,
            detail="AI service returned an error. Please try again.",
        ) from exc
    except Exception as exc:
        _release_request_slot(user, ip, "match", slot_ts)
        _log_request("/api/match", 500, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(status_code=500, detail="Internal server error.") from exc

    set_aside = dealbreaker_aside + ai_aside
    if user is not None:
        _save_result(user["id"], "match", {"matches": matches, "set_aside": set_aside})
    _log_request("/api/match", 200, start, llm_calls)
    return {"profile": profile.model_dump(), "matches": matches, "set_aside": set_aside}


@app.post("/api/evidence")
def repo_evidence(request: Request, body: EvidenceRequest) -> dict:
    start = time.perf_counter()
    llm_calls = 0

    repo = body.repo.strip()
    if not _is_valid_repo(repo):
        _log_request("/api/evidence", 422, start, llm_calls)
        raise HTTPException(
            status_code=422,
            detail="Repository must be in 'owner/name' format.",
        )

    ip = _client_ip(request)
    try:
        user = get_optional_user(request)
        slot_ts = _acquire_request_slot(user, ip, "evidence")
    except HTTPException as exc:
        _log_request("/api/evidence", exc.status_code, start, llm_calls)
        raise

    try:
        data = inspect_repo(repo, verbose=False)
        llm_calls += data.get("llm_calls", 0)

        if data.get("error"):
            err = data["error"]
            status = 404 if "Repo not found or private" in err else 502
            if "rate limit" in err.lower():
                status = 429
            if status in (429, 502):
                _release_request_slot(user, ip, "evidence", slot_ts)
            _log_request("/api/evidence", status, start, llm_calls)
            raise HTTPException(status_code=status, detail=err)

        raw_report = score_repo(data)
        llm_calls += 1
        report, dropped = verify_report(raw_report, data["read_files"])

        questions = []
        questions_dropped = 0
        if data.get("file_texts"):
            raw_questions = generate_questions(data, report)
            llm_calls += 1
            questions, questions_dropped = verify_questions(raw_questions, data["read_files"])
    except HTTPException:
        raise
    except RateLimitError as exc:
        _release_request_slot(user, ip, "evidence", slot_ts)
        _log_request("/api/evidence", 429, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=429,
            detail="AI provider rate limit hit. Please wait a moment and try again.",
        ) from exc
    except (APIError, ValidationError, RuntimeError) as exc:
        _release_request_slot(user, ip, "evidence", slot_ts)
        _log_request("/api/evidence", 502, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=502,
            detail="AI service returned an error. Please try again.",
        ) from exc
    except Exception as exc:
        _release_request_slot(user, ip, "evidence", slot_ts)
        _log_request("/api/evidence", 500, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(status_code=500, detail="Internal server error.") from exc

    payload = {
        "repo": report.repo,
        "areas": [area.model_dump() for area in report.areas],
        "evidence_dropped": dropped,
        "questions": [q.model_dump() for q in questions],
        "questions_dropped": questions_dropped,
    }
    if user is not None:
        _save_result(user["id"], "evidence", payload)
    _log_request("/api/evidence", 200, start, llm_calls)
    return payload


@app.get("/api/history")
def list_history(user: dict = Depends(get_current_user)) -> dict:
    try:
        with get_conn() as conn:
            rows = conn.execute(
                """
                SELECT id, type, result, created_at
                FROM saved_results
                WHERE user_id = %s
                ORDER BY created_at DESC, id DESC
                LIMIT 20
                """,
                (user["id"],),
            ).fetchall()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable. Please try again later.",
        ) from exc

    return {
        "items": [
            {
                "id": row[0],
                "type": row[1],
                "result": row[2],
                "created_at": row[3].isoformat(),
            }
            for row in rows
        ]
    }


@app.delete("/api/history/{item_id}")
def delete_history(item_id: int, user: dict = Depends(get_current_user)) -> dict:
    try:
        with get_conn() as conn:
            row = conn.execute(
                "DELETE FROM saved_results WHERE id = %s AND user_id = %s RETURNING id",
                (item_id, user["id"]),
            ).fetchone()
    except psycopg.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Database is unavailable. Please try again later.",
        ) from exc

    if not row:
        raise HTTPException(status_code=404, detail="Saved item not found.")
    return {"ok": True}


@app.get("/jobs")
@app.get("/repo")
@app.get("/login")
@app.get("/signup")
@app.get("/history")
def spa_routes():
    index_path = os.path.join(FRONTEND_DIST, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    raise HTTPException(status_code=404, detail="Not found")


if os.path.isdir(FRONTEND_DIST):
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")


if __name__ == "__main__":
    uvicorn.run("api:app", host="127.0.0.1", port=8000, access_log=False)
