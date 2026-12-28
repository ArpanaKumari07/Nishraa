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
from candidate_profile import Profile, read_resume
from evidence import AreaScore, Report
from rerank import JobVerdict

client = TestClient(api.app)


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    """Clear in-memory rate limit buckets and client cookies before each test."""
    api._global_hits.clear()
    api._global_daily_hits.clear()
    api._user_hits.clear()
    api._guest_hits.clear()
    api._signup_hits.clear()
    api._login_fails.clear()
    client.cookies.clear()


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
            f1 = pool.submit(client.post, "/api/evidence", json={"repo": "a/b"})
            f2 = pool.submit(client.post, "/api/evidence", json={"repo": "a/b"})
            assert f1.result().status_code == 200
            assert f2.result().status_code == 200
        assert mock_inspect.call_args.kwargs == {"verbose": False}


def test_rate_limit_returns_429() -> None:
    # 1. Bad input (422) must not consume a guest's 2 daily tries.
    assert client.post("/api/evidence", json={"repo": "badrepo"}).status_code == 422
    assert client.post("/api/evidence", json={"repo": "badrepo"}).status_code == 422

    # 2. Invalid/expired cookie gives 401 before any AI call.
    client.cookies.set("access_token", "invalid.jwt.token")
    with patch.object(api, "inspect_repo", side_effect=AssertionError("Should not run!")):
        assert client.post("/api/evidence", json={"repo": "a/b"}).status_code == 401
    client.cookies.clear()

    # 3. Guest gets 2 evidence tries per day, 3rd returns 429.
    with patch.object(
        api,
        "inspect_repo",
        return_value={"repo": "a/b", "error": "Error: Repo not found or private (a/b).", "llm_calls": 0},
    ):
        guest_ev = [client.post("/api/evidence", json={"repo": "a/b"}).status_code for _ in range(3)]
    assert guest_ev == [404, 404, 429]

    # 4. Guest still has 2 separate match tries per day, 3rd returns 429.
    dummy_profile = Profile(
        skills=["Python"], years_experience=0, roles_wanted=["intern"],
        locations=[], remote_only=True, dealbreakers=[], summary="Student.",
    )
    pdf_bytes = _make_text_pdf_bytes("Computer Science student skilled in Python and SQL.")
    with (
        patch.object(api, "extract_profile", return_value=dummy_profile),
        patch.object(api, "search_with_dealbreakers", return_value=([], [])),
    ):
        guest_m = [
            client.post(
                "/api/match",
                files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
                data={"wishes": "backend intern"},
            ).status_code
            for _ in range(3)
        ]
    assert guest_m == [200, 200, 429]

    # 5. Logged-in user gets 10 requests/hour, 11th returns 429.
    assert client.post(
        "/api/auth/signup",
        json={"name": "User", "email": "limituser@example.com", "password": "Password123!"},
    ).status_code == 200
    with patch.object(
        api,
        "inspect_repo",
        return_value={"repo": "a/b", "error": "Error: Repo not found or private (a/b).", "llm_calls": 0},
    ):
        user_codes = [client.post("/api/evidence", json={"repo": "a/b"}).status_code for _ in range(11)]
    assert user_codes == [404] * 10 + [429]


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
        )
    assert resp.status_code == 200
    by_id = {m["job_id"]: m for m in resp.json()["matches"]}
    assert by_id[1]["quote"] == "Build REST APIs with Python and FastAPI."
    assert "quote not found" not in by_id[1]["what_to_check"]
    assert by_id[2]["quote"] == ""
    assert "quote not found" in by_id[2]["what_to_check"]


def test_spa_routes_with_and_without_dist(tmp_path) -> None:
    # When frontend/dist does not exist, SPA routes return 404.
    with patch.object(api, "FRONTEND_DIST", str(tmp_path / "missing_dist")):
        for path in ("/jobs", "/repo", "/login", "/signup", "/history", "/api/unknown"):
            assert client.get(path).status_code == 404

    # When frontend/dist/index.html exists, SPA routes return it, while unknown paths return 404.
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    (dist_dir / "index.html").write_text("<html><body>Nishraa</body></html>", encoding="utf-8")
    with patch.object(api, "FRONTEND_DIST", str(dist_dir)):
        for path in ("/jobs", "/repo", "/login", "/signup", "/history"):
            r = client.get(path)
            assert r.status_code == 200 and "Nishraa" in r.text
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


def test_saved_history_privacy_and_isolation() -> None:
    import os

    # 1. Guest has no history access.
    assert client.get("/api/history").status_code == 401

    # 2. User A signs up and runs /api/match (nothing private saved in DB).
    assert client.post(
        "/api/auth/signup",
        json={"name": "User A", "email": "a@example.com", "password": "Password123!"},
    ).status_code == 200
    dummy_profile = Profile(
        skills=["Python"], years_experience=0, roles_wanted=["intern"],
        locations=[], remote_only=True, dealbreakers=[], summary="Private resume summary.",
    )
    fake_jobs = [
        {"id": 10, "title": "Python Intern", "company": "Acme", "location": "Remote", "remote": True, "description": "Python"}
    ]
    fake_verdicts = [
        JobVerdict(job_id=0, score=9, level_fits=True, why_it_fits="Fit.", quote="Python", what_to_check="Check.")
    ]
    pdf_bytes = _make_text_pdf_bytes("Secret Resume Name and Phone 555-1234 Python SQL FastAPI Docker.")
    with (
        patch.object(api, "extract_profile", return_value=dummy_profile),
        patch.object(api, "search_with_dealbreakers", return_value=(fake_jobs, [])),
        patch.object(api, "rerank", return_value=fake_verdicts),
    ):
        r_m = client.post(
            "/api/match",
            files={"file": ("resume.pdf", pdf_bytes, "application/pdf")},
            data={"wishes": "secret wishes"},
        )
    assert r_m.status_code == 200

    # Verify saved_results contains only matches + set_aside (no profile, wishes, or resume text).
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        saved_row = conn.execute("SELECT type, result FROM saved_results").fetchone()
    assert saved_row[0] == "match"
    assert set(saved_row[1].keys()) == {"matches", "set_aside"}
    saved_json_str = str(saved_row[1])
    assert "Secret Resume Name" not in saved_json_str
    assert "secret wishes" not in saved_json_str
    assert "Private resume summary" not in saved_json_str

    # 3. Saving failure still returns 200 to the user.
    fake_report = Report(
        repo="a/b",
        areas=[AreaScore(area=a, score=None, evidence=[], summary="Not enough evidence.") for a in ("design", "edge_cases", "tests", "docs")],
    )
    with (
        patch.object(api, "inspect_repo", return_value={"repo": "a/b", "read_files": {}, "file_texts": {}, "error": None, "llm_calls": 1}),
        patch.object(api, "score_repo", return_value=fake_report),
        patch.object(api, "get_conn", side_effect=psycopg.OperationalError("save failed")),
    ):
        r_ev_fail_save = client.post("/api/evidence", json={"repo": "a/b"})
    assert r_ev_fail_save.status_code == 200

    # 4. User B signs up and saves an evidence report.
    assert client.post(
        "/api/auth/signup",
        json={"name": "User B", "email": "b@example.com", "password": "Password123!"},
    ).status_code == 200
    with (
        patch.object(api, "inspect_repo", return_value={"repo": "b/repo", "read_files": {}, "file_texts": {}, "error": None, "llm_calls": 1}),
        patch.object(api, "score_repo", return_value=fake_report),
    ):
        assert client.post("/api/evidence", json={"repo": "b/repo"}).status_code == 200

    hist_b = client.get("/api/history").json()["items"]
    assert len(hist_b) == 1
    b_item_id = hist_b[0]["id"]

    # 5. Log back in as User A: cannot see or delete User B's item (same 404 as missing ID).
    assert client.post(
        "/api/auth/login",
        json={"email": "a@example.com", "password": "Password123!"},
    ).status_code == 200
    hist_a = client.get("/api/history").json()["items"]
    assert len(hist_a) == 1 and hist_a[0]["type"] == "match"
    a_item_id = hist_a[0]["id"]

    r_del_b = client.delete(f"/api/history/{b_item_id}")
    r_del_missing = client.delete("/api/history/999999")
    assert r_del_b.status_code == 404 and r_del_missing.status_code == 404
    assert r_del_b.json() == r_del_missing.json()

    # User A can delete their own item.
    assert client.delete(f"/api/history/{a_item_id}").status_code == 200
    assert client.get("/api/history").json()["items"] == []


def test_failed_ai_refunds_guest_try_but_keeps_global_limit(monkeypatch) -> None:
    monkeypatch.setattr(api, "GLOBAL_LIMIT_PER_HOUR", 3)
    fake_report = Report(
        repo="a/b",
        areas=[AreaScore(area=a, score=None, evidence=[], summary="Not enough evidence.") for a in ("design", "edge_cases", "tests", "docs")],
    )

    # Two 502 AI failures must refund the guest's tries, but still count toward global limit (2/3 used).
    with patch.object(api, "inspect_repo", side_effect=RuntimeError("AI down")):
        assert client.post("/api/evidence", json={"repo": "a/b"}).status_code == 502
        assert client.post("/api/evidence", json={"repo": "a/b"}).status_code == 502

    # Guest can still succeed on the 3rd request (global 3/3), then 4th is blocked by global limit (429).
    with (
        patch.object(api, "inspect_repo", return_value={"repo": "a/b", "read_files": {}, "file_texts": {}, "error": None, "llm_calls": 1}),
        patch.object(api, "score_repo", return_value=fake_report),
    ):
        assert client.post("/api/evidence", json={"repo": "a/b"}).status_code == 200
        r_4th = client.post("/api/evidence", json={"repo": "a/b"})
        assert r_4th.status_code == 429
        assert "Global" in r_4th.json()["detail"]


def test_client_ip_header_validation(monkeypatch) -> None:
    fake_report = Report(
        repo="a/b",
        areas=[AreaScore(area=a, score=None, evidence=[], summary="Not enough evidence.") for a in ("design", "edge_cases", "tests", "docs")],
    )
    with (
        patch.object(api, "inspect_repo", return_value={"repo": "a/b", "read_files": {}, "file_texts": {}, "error": None, "llm_calls": 1}),
        patch.object(api, "score_repo", return_value=fake_report),
    ):
        # Empty CLIENT_IP_HEADER ignores forwarded headers (both requests share testclient IP).
        monkeypatch.setenv("CLIENT_IP_HEADER", "")
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "1.1.1.1"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "2.2.2.2"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "3.3.3.3"}).status_code == 429

        # Configured CLIENT_IP_HEADER accepts a single valid IP per visitor.
        api._guest_hits.clear()
        api._global_hits.clear()
        api._global_daily_hits.clear()
        monkeypatch.setenv("CLIENT_IP_HEADER", "True-Client-IP")
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "1.1.1.1"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "1.1.1.1"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "1.1.1.1"}).status_code == 429
        # Different valid IP has its own guest quota.
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "2.2.2.2"}).status_code == 200

        # Comma-separated or invalid header values fall back to request.client.host.
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "4.4.4.4, 5.5.5.5"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "not-an-ip"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "6.6.6.6, 7.7.7.7"}).status_code == 429


def test_global_daily_limit_rules(monkeypatch) -> None:
    monkeypatch.setattr(api, "GLOBAL_LIMIT_PER_DAY", 3)
    monkeypatch.setenv("CLIENT_IP_HEADER", "True-Client-IP")
    fake_report = Report(
        repo="a/b",
        areas=[AreaScore(area=a, score=None, evidence=[], summary="Not enough evidence.") for a in ("design", "edge_cases", "tests", "docs")],
    )

    with (
        patch.object(api, "inspect_repo", return_value={"repo": "a/b", "read_files": {}, "file_texts": {}, "error": None, "llm_calls": 1}),
        patch.object(api, "score_repo", return_value=fake_report),
    ):
        # Guest 1 uses 2 tries -> 2/3 daily hits used.
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "10.0.0.1"}).status_code == 200
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "10.0.0.1"}).status_code == 200
        # Blocked by guest limit -> must NOT consume the 3rd daily hit.
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "10.0.0.1"}).status_code == 429
        assert len(api._global_daily_hits) == 2

    # Failed AI call (502) from Guest 2 still counts toward daily limit (3/3), while refunding Guest 2's try.
    with patch.object(api, "inspect_repo", side_effect=RuntimeError("AI down")):
        assert client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "10.0.0.2"}).status_code == 502
    assert len(api._global_daily_hits) == 3
    assert len(api._guest_hits.get(("10.0.0.2", "evidence"), [])) == 0

    # Next request from Guest 2 hits the site-wide daily limit with the exact friendly message.
    r_daily = client.post("/api/evidence", json={"repo": "a/b"}, headers={"True-Client-IP": "10.0.0.2"})
    assert r_daily.status_code == 429
    assert r_daily.json()["detail"] == "Nishraa has reached its limit for today. Please try again tomorrow."


def test_argon2_semaphore_limits_concurrency(monkeypatch) -> None:
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    import auth

    assert auth._argon2_sem._value == 2
    active = 0
    peak = 0
    count_lock = threading.Lock()

    class SlowHasher:
        def hash(self, pw: str) -> str:
            nonlocal active, peak
            with count_lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.05)
            with count_lock:
                active -= 1
            return "hashed-" + pw

        def verify(self, h: str, pw: str) -> bool:
            return True

    monkeypatch.setattr(auth, "_ph", SlowHasher())
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(auth.hash_password, ["pw123456"] * 6))
    assert results == ["hashed-pw123456"] * 6
    assert peak == 2
