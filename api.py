"""FastAPI backend for Nishraa: job matching, GitHub evidence, and static React serving."""
import logging
import os
import re
import threading
import time

import psycopg
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import APIError, RateLimitError
from pydantic import BaseModel, ValidationError
from starlette.formparsers import MultiPartParser

from agent import inspect_repo
from candidate_profile import extract_profile, read_resume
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

VISITOR_LIMIT_PER_HOUR = 10
GLOBAL_LIMIT_PER_HOUR = 60
RATE_WINDOW_SECONDS = 3600

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("job_match_api")

_rate_lock = threading.Lock()
_visitor_hits: dict[str, list[float]] = {}
_global_hits: list[float] = []

app = FastAPI(title="Nishraa API")


class EvidenceRequest(BaseModel):
    repo: str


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


@app.exception_handler(Exception)
def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.error("endpoint=%s status=500 error_type=%s", request.url.path, exc.__class__.__name__)
    return JSONResponse(status_code=500, content={"detail": "Internal server error."})


def _prune(timestamps: list[float], now: float) -> list[float]:
    cutoff = now - RATE_WINDOW_SECONDS
    return [ts for ts in timestamps if ts > cutoff]


def _check_rate_limit(visitor_id: str) -> None:
    """Enforce per-visitor and global hourly limits in memory."""
    now = time.monotonic()
    with _rate_lock:
        global _global_hits
        _global_hits = _prune(_global_hits, now)
        if len(_global_hits) >= GLOBAL_LIMIT_PER_HOUR:
            raise HTTPException(
                status_code=429,
                detail="Global hourly request limit reached. Please try again later.",
            )

        hits = _prune(_visitor_hits.get(visitor_id, []), now)
        if len(hits) >= VISITOR_LIMIT_PER_HOUR:
            _visitor_hits[visitor_id] = hits
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded ({VISITOR_LIMIT_PER_HOUR} requests/hour). Please try again later.",
            )

        hits.append(now)
        _visitor_hits[visitor_id] = hits
        _global_hits.append(now)


def _visitor_key(request: Request) -> str:
    header_id = (request.headers.get("X-Visitor-Id") or "").strip()
    if header_id:
        return f"hdr:{header_id[:64]}"
    host = request.client.host if request.client else "unknown"
    return f"ip:{host}"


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

    try:
        _check_rate_limit(_visitor_key(request))
    except HTTPException as exc:
        _log_request("/api/match", exc.status_code, start, llm_calls)
        raise

    try:
        profile = extract_profile(resume_text, cleaned_wishes)
        llm_calls += 1
        jobs, dealbreaker_aside = search_with_dealbreakers(profile, limit=20)
        if not jobs:
            _log_request("/api/match", 200, start, llm_calls)
            return {"profile": profile.model_dump(), "matches": [], "set_aside": dealbreaker_aside}

        verdicts = rerank(profile.model_dump_json(), jobs)
        llm_calls += 1
        matches, ai_aside = partition_verdicts(verdicts, jobs)
    except psycopg.Error as exc:
        _log_request("/api/match", 503, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=503,
            detail="Job database is unavailable. Please try again later.",
        ) from exc
    except RateLimitError as exc:
        _log_request("/api/match", 429, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=429,
            detail="AI provider rate limit hit. Please wait a moment and try again.",
        ) from exc
    except (APIError, ValidationError, RuntimeError) as exc:
        _log_request("/api/match", 502, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=502,
            detail="AI service returned an error. Please try again.",
        ) from exc
    except Exception as exc:
        _log_request("/api/match", 500, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(status_code=500, detail="Internal server error.") from exc

    set_aside = dealbreaker_aside + ai_aside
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

    try:
        _check_rate_limit(_visitor_key(request))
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
        _log_request("/api/evidence", 429, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=429,
            detail="AI provider rate limit hit. Please wait a moment and try again.",
        ) from exc
    except (APIError, ValidationError, RuntimeError) as exc:
        _log_request("/api/evidence", 502, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(
            status_code=502,
            detail="AI service returned an error. Please try again.",
        ) from exc
    except Exception as exc:
        _log_request("/api/evidence", 500, start, llm_calls, error_type=exc.__class__.__name__)
        raise HTTPException(status_code=500, detail="Internal server error.") from exc

    _log_request("/api/evidence", 200, start, llm_calls)
    return {
        "repo": report.repo,
        "areas": [area.model_dump() for area in report.areas],
        "evidence_dropped": dropped,
        "questions": [q.model_dump() for q in questions],
        "questions_dropped": questions_dropped,
    }


@app.get("/jobs")
@app.get("/repo")
def spa_routes():
    index_path = os.path.join(FRONTEND_DIST, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    raise HTTPException(status_code=404, detail="Not found")


if os.path.isdir(FRONTEND_DIST):
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")


if __name__ == "__main__":
    uvicorn.run("api:app", host="127.0.0.1", port=8000, access_log=False)
