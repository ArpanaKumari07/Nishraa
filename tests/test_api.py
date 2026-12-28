"""Pytest suite for api.py and app.py helpers (no AI calls)."""
import asyncio
import io
import tempfile
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import psycopg
import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

import api
import app
from candidate_profile import Profile, read_resume
from evidence import AreaScore, Report
from rerank import JobVerdict

client = TestClient(api.app)


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    """Clear in-memory rate limit buckets before each test."""
    api._global_hits.clear()
    api._visitor_hits.clear()
    api._signup_hits.clear()
    api._login_fails.clear()


def _make_text_pdf_bytes(text: str) -> bytes:
    """Build a minimal valid 1-page PDF with selectable text in memory."""
    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    font_ref = writer._add_object(font)
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})
    })
    stream = DecodedStreamObject()
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({safe}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_health() -> None:
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_non_pdf_upload_returns_400() -> None:
    resp = client.post(
        "/api/match",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
        data={"wishes": "backend intern"},
    )
    assert resp.status_code == 400


def test_over_5mb_upload_returns_400() -> None:
    big_pdf = b"%PDF-1.4\n" + b"a" * (5 * 1024 * 1024)
    resp = client.post(
        "/api/match",
        files={"file": ("big.pdf", big_pdf, "application/pdf")},
        data={"wishes": "backend intern"},
    )
    assert resp.status_code == 400


def test_3mb_upload_stays_in_memory() -> None:
    three_mb = b"%PDF-1.4\n" + b"a" * (3 * 1024 * 1024)
    with patch.object(
        tempfile.SpooledTemporaryFile,
        "rollover",
        side_effect=AssertionError("Upload rolled to disk!"),
    ):
        resp = client.post(
            "/api/match",
            files={"file": ("three.pdf", three_mb, "application/pdf")},
            data={"wishes": "backend intern"},
        )
    assert resp.status_code == 400


def test_content_length_checks() -> None:
    resp_big = client.post(
        "/api/match",
        content=b"x",
        headers={"Content-Length": str(7 * 1024 * 1024), "Content-Type": "multipart/form-data"},
    )
    assert resp_big.status_code == 413

    async def call_without_cl():
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(msg):
            sent.append(msg)

        await api.app(
            {"type": "http", "method": "POST", "path": "/api/match", "headers": [], "query_string": b""},
            receive,
            send,
        )
        return sent

    msgs = asyncio.run(call_without_cl())
    assert msgs[0]["status"] == 411


def test_wishes_validation_returns_422() -> None:
    r_empty = client.post(
        "/api/match",
        files={"file": ("r.pdf", b"%PDF-1.4", "application/pdf")},
        data={"wishes": "   "},
    )
    assert r_empty.status_code == 422

    r_long = client.post(
        "/api/match",
        files={"file": ("r.pdf", b"%PDF-1.4", "application/pdf")},
        data={"wishes": "a" * 501},
    )
    assert r_long.status_code == 422


def test_bad_repo_names_return_422() -> None:
    for bad in ("not-a-repo", "./repo", "../repo", "owner/.", "owner/..", "a/b/c"):
        resp = client.post("/api/evidence", json={"repo": bad})
        assert resp.status_code == 422, f"Expected 422 for {bad!r}"


def test_database_error_returns_503() -> None:
    dummy_profile = Profile(
        skills=["Python"],
        years_experience=0,
        roles_wanted=["intern"],
        locations=[],
        remote_only=True,
        dealbreakers=[],
        summary="Student.",
    )
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    writer.write(buf)

    with (
        patch.object(api, "read_resume", return_value="Python backend student resume text " * 3),
        patch.object(api, "extract_profile", return_value=dummy_profile),
        patch.object(api, "search_with_dealbreakers", side_effect=psycopg.ProgrammingError("db error")),
    ):
        resp = client.post(
            "/api/match",
            files={"file": ("resume.pdf", buf.getvalue(), "application/pdf")},
            data={"wishes": "backend intern"},
            headers={"X-Visitor-Id": "pytest-db"},
        )
    assert resp.status_code == 503


def test_concurrent_evidence_calls_and_verbose_false() -> None:
    fake_report = Report(
        repo="a/b",
        areas=[
            AreaScore(area=a, score=None, evidence=[], summary="Not enough evidence.")
            for a in ("design", "edge_cases", "tests", "docs")
        ],
    )
    with (
        patch.object(
            api,
            "inspect_repo",
            return_value={"repo": "a/b", "read_files": {}, "file_texts": {}, "error": None, "llm_calls": 2},
        ) as mock_inspect,
        patch.object(api, "score_repo", return_value=fake_report),
    ):
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(client.post, "/api/evidence", json={"repo": "a/b"}, headers={"X-Visitor-Id": "conc-a"})
            f2 = pool.submit(client.post, "/api/evidence", json={"repo": "a/b"}, headers={"X-Visitor-Id": "conc-b"})
            assert f1.result().status_code == 200
            assert f2.result().status_code == 200
        assert mock_inspect.call_args.kwargs == {"verbose": False}


def test_rate_limit_returns_429() -> None:
    with patch.object(
        api,
        "inspect_repo",
        return_value={"repo": "a/b", "error": "Error: Repo not found or private (a/b).", "llm_calls": 0},
    ):
        codes = [
            client.post("/api/evidence", json={"repo": "a/b"}, headers={"X-Visitor-Id": "pytest-rl"}).status_code
            for _ in range(11)
        ]
    assert codes == [404] * 10 + [429]


def test_editing_locked_vs_password_protected_pdf() -> None:
    raw = _make_text_pdf_bytes(
        "Computer Science student skilled in Python, SQL, FastAPI, Docker, and React."
    )
    base = PdfReader(io.BytesIO(raw))
    w_edit = PdfWriter()
    w_edit.append_pages_from_reader(base)
    w_edit.encrypt(user_password="", owner_password="owner123")
    b_edit = io.BytesIO()
    w_edit.write(b_edit)
    assert len(read_resume(b_edit.getvalue())) > 50

    w_pw = PdfWriter()
    w_pw.append_pages_from_reader(base)
    w_pw.encrypt(user_password="secret", owner_password="owner123")
    b_pw = io.BytesIO()
    w_pw.write(b_pw)
    try:
        read_resume(b_pw.getvalue())
        assert False, "Expected ValueError for password-protected PDF"
    except ValueError as exc:
        assert "password-protected" in str(exc)


def test_app_url_encoding_and_markdown_escaping() -> None:
    assert app.github_line_url("o/r", "dir/my file#1.py", 3, 9) == (
        "https://github.com/o/r/blob/HEAD/dir/my%20file%231.py#L3-L9"
    )
    escaped = app.esc("a $100 [link](x) !img *b* _i_ `code`")
    assert escaped == r"a \$100 \[link\](x) \!img \*b\* \_i\_ \`code\`"


def test_set_aside_reasons_and_duplicate_verdicts() -> None:
    dummy_profile = Profile(
        skills=["Python"],
        years_experience=0,
        roles_wanted=["intern"],
        locations=[],
        remote_only=True,
        dealbreakers=["fintech"],
        summary="Student.",
    )
    fake_jobs = [
        {"id": 100 + i, "title": title, "company": f"Co{i}", "location": "Remote", "remote": True, "description": "desc"}
        for i, title in enumerate([
            "Python Intern 1",
            "Python Intern 2",
            "Python Intern 3",
            "Python Intern 4",
            "Python Intern 5",
            "Python Intern 6 (extra good)",
            "Senior Python Engineer",
            "Backend Developer",
            "Junior Developer",
            "Unranked Developer",
        ])
    ]
    dealbreaker_aside = [{"job_id": 999, "title": "Fintech Dev", "company": "PayCo", "reason": "dealbreaker: fintech"}]
    fake_verdicts = [
        JobVerdict(job_id=0, score=9, level_fits=True, why_it_fits="Fit.", quote="q", what_to_check="c"),
        # Duplicate verdict for job_id=0 with lower score — must be ignored!
        JobVerdict(job_id=0, score=2, level_fits=False, why_it_fits="Dup.", quote="q", what_to_check="c"),
        JobVerdict(job_id=1, score=8, level_fits=True, why_it_fits="Fit.", quote="q", what_to_check="c"),
        JobVerdict(job_id=2, score=8, level_fits=True, why_it_fits="Fit.", quote="q", what_to_check="c"),
        JobVerdict(job_id=3, score=7, level_fits=True, why_it_fits="Fit.", quote="q", what_to_check="c"),
        JobVerdict(job_id=4, score=7, level_fits=True, why_it_fits="Fit.", quote="q", what_to_check="c"),
        JobVerdict(job_id=5, score=6, level_fits=True, why_it_fits="Fit.", quote="q", what_to_check="c"),
        JobVerdict(job_id=6, score=3, level_fits=False, why_it_fits="Senior.", quote="q", what_to_check="c"),
        JobVerdict(job_id=7, score=4, level_fits=False, why_it_fits="Needs exp.", quote="q", what_to_check="c"),
        JobVerdict(job_id=8, score=4, level_fits=True, why_it_fits="Weak.", quote="q", what_to_check="c"),
        # job_id=9 has no verdict -> "not ranked"
    ]
    pdf_bytes = _make_text_pdf_bytes("Computer Science student skilled in Python and SQL.")

    with (
        patch.object(api, "extract_profile", return_value=dummy_profile),
        patch.object(api, "search_with_dealbreakers", return_value=(fake_jobs, dealbreaker_aside)),
        patch.object(api, "rerank", return_value=fake_verdicts),
    ):
        resp = client.post(
            "/api/match",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
            data={"wishes": "backend intern"},
            headers={"X-Visitor-Id": "pytest-aside"},
        )
    assert resp.status_code == 200
    data = resp.json()
    match_ids = [m["job_id"] for m in data["matches"]]
    aside_by_id = {a["job_id"]: a["reason"] for a in data["set_aside"]}

    assert match_ids == [100, 101, 102, 103, 104]
    assert aside_by_id == {
        999: "dealbreaker: fintech",
        105: "good fit, but not in the top 5",
        106: "senior role",
        107: "level does not fit",
        108: "weak fit",
        109: "not ranked",
    }
    assert set(match_ids).isdisjoint(aside_by_id.keys())
    assert len(match_ids) + len(data["set_aside"]) == len(fake_jobs) + len(dealbreaker_aside)


def test_all_jobs_removed_by_dealbreakers() -> None:
    dummy_profile = Profile(
        skills=["Python"],
        years_experience=0,
        roles_wanted=["intern"],
        locations=[],
        remote_only=True,
        dealbreakers=["fintech"],
        summary="Student.",
    )
    dealbreaker_aside = [{"job_id": 500, "title": "Fintech Engineer", "company": "BankCo", "reason": "dealbreaker: fintech"}]
    pdf_bytes = _make_text_pdf_bytes("Computer Science student skilled in Python and SQL.")

    with (
        patch.object(api, "extract_profile", return_value=dummy_profile),
        patch.object(api, "search_with_dealbreakers", return_value=([], dealbreaker_aside)),
        patch.object(api, "rerank", side_effect=AssertionError("rerank should not be called")),
    ):
        resp = client.post(
            "/api/match",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
            data={"wishes": "backend intern"},
            headers={"X-Visitor-Id": "pytest-all-db"},
        )
    assert resp.status_code == 200
    data = resp.json()
    assert data["matches"] == []
    assert data["set_aside"] == dealbreaker_aside


def test_quote_verification_in_api() -> None:
    dummy_profile = Profile(
        skills=["Python"],
        years_experience=0,
        roles_wanted=["intern"],
        locations=[],
        remote_only=True,
        dealbreakers=[],
        summary="Student.",
    )
    fake_jobs = [
        {
            "id": 1,
            "title": "Python Intern",
            "company": "RealCo",
            "location": "Remote",
            "remote": True,
            "description": "Build REST APIs with Python and FastAPI.",
        },
        {
            "id": 2,
            "title": "Backend Intern",
            "company": "FakeQuoteCo",
            "location": "Remote",
            "remote": True,
            "description": "Work on backend services in Python.",
        },
    ]
    fake_verdicts = [
        JobVerdict(
            job_id=0,
            score=9,
            level_fits=True,
            why_it_fits="Matches Python.",
            quote="Build REST APIs with Python and FastAPI.",
            what_to_check="Check internship dates.",
        ),
        JobVerdict(
            job_id=1,
            score=8,
            level_fits=True,
            why_it_fits="Matches backend.",
            quote="Must know Rust and Kubernetes.",
            what_to_check="Check hours.",
        ),
    ]
    pdf_bytes = _make_text_pdf_bytes("Computer Science student skilled in Python and FastAPI.")

    with (
        patch.object(api, "extract_profile", return_value=dummy_profile),
        patch.object(api, "search_with_dealbreakers", return_value=(fake_jobs, [])),
        patch.object(api, "rerank", return_value=fake_verdicts),
    ):
        resp = client.post(
            "/api/match",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
            data={"wishes": "python intern"},
            headers={"X-Visitor-Id": "pytest-quote"},
        )
    assert resp.status_code == 200
    by_id = {m["job_id"]: m for m in resp.json()["matches"]}
    assert by_id[1]["quote"] == "Build REST APIs with Python and FastAPI."
    assert "quote not found" not in by_id[1]["what_to_check"]
    assert by_id[2]["quote"] == ""
    assert "quote not found" in by_id[2]["what_to_check"]


def test_spa_routes_with_and_without_dist(tmp_path) -> None:
    # When frontend/dist does not exist, /jobs and /repo return 404.
    with patch.object(api, "FRONTEND_DIST", str(tmp_path / "missing_dist")):
        assert client.get("/jobs").status_code == 404
        assert client.get("/repo").status_code == 404
        assert client.get("/api/unknown").status_code == 404

    # When frontend/dist/index.html exists, /jobs and /repo return it, while unknown paths return 404.
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>Nishraa</body></html>", encoding="utf-8")
    with patch.object(api, "FRONTEND_DIST", str(dist_dir)):
        r_jobs = client.get("/jobs")
        r_repo = client.get("/repo")
        assert r_jobs.status_code == 200 and "Nishraa" in r_jobs.text
        assert r_repo.status_code == 200 and "Nishraa" in r_repo.text
        assert client.get("/api/unknown").status_code == 404
        assert client.get("/nonexistent-file.js").status_code == 404


def test_signup_login_me_logout_and_password_never_in_errors() -> None:
    # 1. 422 validation error must never echo the password.
    secret_pw = "MySecretPass123!"
    r_bad = client.post(
        "/api/auth/signup",
        json={"name": "", "email": "alice@example.com", "password": secret_pw},
    )
    assert r_bad.status_code == 422
    assert secret_pw not in r_bad.text

    # 2. Signup sets HttpOnly session cookie (no token in JSON, no Max-Age).
    r_up = client.post(
        "/api/auth/signup",
        json={"name": "Alice", "email": "Alice@Example.com", "password": secret_pw},
    )
    assert r_up.status_code == 200
    assert r_up.json() == {"id": 1, "name": "Alice", "email": "alice@example.com"}
    assert "access_token" not in r_up.json()
    set_cookie = r_up.headers.get("set-cookie", "")
    assert "HttpOnly" in set_cookie and "SameSite=lax" in set_cookie
    assert "Max-Age" not in set_cookie

    # 3. /api/auth/me works with the cookie.
    r_me = client.get("/api/auth/me")
    assert r_me.status_code == 200
    assert r_me.json() == {"id": 1, "name": "Alice", "email": "alice@example.com"}

    # 4. Duplicate email (case-insensitive) returns 409.
    r_dup = client.post(
        "/api/auth/signup",
        json={"name": "Alice 2", "email": "alice@example.com", "password": secret_pw},
    )
    assert r_dup.status_code == 409

    # 5. Logout clears cookie and /api/auth/me returns 401.
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").status_code == 401

    # 6. Wrong email and wrong password return the exact same 401 message.
    r_bad_email = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": secret_pw},
    )
    r_bad_pw = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "wrong-password"},
    )
    assert r_bad_email.status_code == 401 and r_bad_pw.status_code == 401
    assert r_bad_email.json()["detail"] == "Email or password is incorrect"
    assert r_bad_pw.json()["detail"] == "Email or password is incorrect"

    # 7. Valid login succeeds.
    r_ok = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": secret_pw},
    )
    assert r_ok.status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_auth_rate_limits_and_bad_tokens() -> None:
    import datetime as dt
    import jwt
    import auth

    # 1. Expired token gives 401.
    expired = jwt.encode(
        {"sub": "1", "exp": dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)},
        auth.get_jwt_secret(),
        algorithm="HS256",
    )
    client.cookies.set(auth.COOKIE_NAME, expired)
    assert client.get("/api/auth/me").status_code == 401

    # 2. Unexpired token with tampered signature gives 401.
    valid = auth.create_access_token(1)
    tampered = valid[:-1] + ("A" if valid[-1] != "A" else "B")
    client.cookies.set(auth.COOKIE_NAME, tampered)
    assert client.get("/api/auth/me").status_code == 401

    # 3. Unexpired token signed with another secret gives 401.
    other_secret_token = jwt.encode(
        {"sub": "1", "exp": dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=1)},
        "another-secret-key-at-least-32-chars-long",
        algorithm="HS256",
    )
    client.cookies.set(auth.COOKIE_NAME, other_secret_token)
    assert client.get("/api/auth/me").status_code == 401

    # 4. Token with no exp claim gives 401.
    no_exp = jwt.encode({"sub": "1"}, auth.get_jwt_secret(), algorithm="HS256")
    client.cookies.set(auth.COOKIE_NAME, no_exp)
    assert client.get("/api/auth/me").status_code == 401
    client.cookies.clear()

    # 5. Concurrent wrong logins: at most 5 get 401, the rest get 429.
    with ThreadPoolExecutor(max_workers=20) as pool:
        futures = [
            pool.submit(
                TestClient(api.app).post,
                "/api/auth/login",
                json={"email": "race@y.com", "password": "bad"},
            )
            for _ in range(20)
        ]
        codes = [f.result().status_code for f in futures]
    assert len(codes) == 20
    assert codes.count(401) <= 5
    assert codes.count(429) == 20 - codes.count(401)

    # 6. NUL character in name or email returns 422.
    assert client.post(
        "/api/auth/signup",
        json={"name": "Bad\x00Name", "email": "nul@example.com", "password": "Password123!"},
    ).status_code == 422
    assert client.post(
        "/api/auth/signup",
        json={"name": "Good", "email": "nul\x00@example.com", "password": "Password123!"},
    ).status_code == 422

    # 7. Max 5 signups per IP -> 6th returns 429.
    for i in range(5):
        r = client.post(
            "/api/auth/signup",
            json={"name": f"User {i}", "email": f"u{i}@example.com", "password": "Password123!"},
        )
        assert r.status_code == 200
    r_6th = client.post(
        "/api/auth/signup",
        json={"name": "User 6", "email": "u6@example.com", "password": "Password123!"},
    )
    assert r_6th.status_code == 429


def test_cookie_secure_and_jwt_secret_validation(monkeypatch) -> None:
    import auth

    monkeypatch.setenv("COOKIE_SECURE", "maybe")
    with pytest.raises(RuntimeError):
        auth.get_cookie_secure()
    monkeypatch.setenv("COOKIE_SECURE", "false")
    assert auth.get_cookie_secure() is False

    monkeypatch.setenv("JWT_SECRET", "too-short")
    with pytest.raises(RuntimeError):
        auth.get_jwt_secret()
