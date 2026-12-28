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

client = TestClient(api.app)


@pytest.fixture(autouse=True)
def reset_rate_limits() -> None:
    """Clear in-memory rate limit buckets before each test."""
    api._global_hits.clear()
    api._visitor_hits.clear()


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
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_non_pdf_upload_returns_400() -> None:
    resp = client.post(
        "/match",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
        data={"wishes": "backend intern"},
    )
    assert resp.status_code == 400


def test_over_5mb_upload_returns_400() -> None:
    big_pdf = b"%PDF-1.4\n" + b"a" * (5 * 1024 * 1024)
    resp = client.post(
        "/match",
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
            "/match",
            files={"file": ("three.pdf", three_mb, "application/pdf")},
            data={"wishes": "backend intern"},
        )
    assert resp.status_code == 400


def test_content_length_checks() -> None:
    resp_big = client.post(
        "/match",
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
            {"type": "http", "method": "POST", "path": "/match", "headers": [], "query_string": b""},
            receive,
            send,
        )
        return sent

    msgs = asyncio.run(call_without_cl())
    assert msgs[0]["status"] == 411


def test_wishes_validation_returns_422() -> None:
    r_empty = client.post(
        "/match",
        files={"file": ("r.pdf", b"%PDF-1.4", "application/pdf")},
        data={"wishes": "   "},
    )
    assert r_empty.status_code == 422

    r_long = client.post(
        "/match",
        files={"file": ("r.pdf", b"%PDF-1.4", "application/pdf")},
        data={"wishes": "a" * 501},
    )
    assert r_long.status_code == 422


def test_bad_repo_names_return_422() -> None:
    for bad in ("not-a-repo", "./repo", "../repo", "owner/.", "owner/..", "a/b/c"):
        resp = client.post("/evidence", json={"repo": bad})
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
        patch.object(api, "find_matches", side_effect=psycopg.ProgrammingError("db error")),
    ):
        resp = client.post(
            "/match",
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
            f1 = pool.submit(client.post, "/evidence", json={"repo": "a/b"}, headers={"X-Visitor-Id": "conc-a"})
            f2 = pool.submit(client.post, "/evidence", json={"repo": "a/b"}, headers={"X-Visitor-Id": "conc-b"})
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
            client.post("/evidence", json={"repo": "a/b"}, headers={"X-Visitor-Id": "pytest-rl"}).status_code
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
