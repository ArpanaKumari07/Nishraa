"""GitHub REST API tools for listing files, reading code with line numbers, and viewing commits."""
import base64
import os
from urllib.parse import quote

import requests
from dotenv import load_dotenv

GITHUB_API = "https://api.github.com"
MAX_PATHS = 300
MAX_LINES = 300

SKIP_DIRS = {"node_modules", ".git", "dist", "build", "__pycache__", ".venv", "venv"}
SKIP_FILES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "pipfile.lock",
    "cargo.lock",
    "uv.lock",
    "composer.lock",
}
SKIP_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".bmp",
    ".pdf", ".zip", ".tar", ".gz", ".7z", ".rar", ".whl", ".jar",
    ".exe", ".dll", ".so", ".dylib", ".pyc", ".pyo", ".class",
    ".woff", ".woff2", ".ttf", ".eot", ".otf",
    ".mp3", ".mp4", ".wav", ".avi", ".mov",
    ".bin", ".db", ".sqlite", ".sqlite3", ".onnx", ".lock",
}


def _headers() -> dict[str, str]:
    load_dotenv()
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "job-match-evidence-agent",
    }
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _github_get(url: str, params: dict | None = None) -> tuple[requests.Response | None, str | None]:
    """Perform a GET request and return (response, error_message)."""
    try:
        resp = requests.get(url, headers=_headers(), params=params, timeout=15)
    except requests.RequestException as exc:
        return None, f"Error: network failure contacting GitHub ({exc})."

    if resp.status_code in (403, 429):
        remaining = resp.headers.get("X-RateLimit-Remaining", "")
        if remaining == "0" or "rate limit" in resp.text.lower():
            return None, "Error: GitHub API rate limit hit. Add a read-only GITHUB_TOKEN to .env."
        return None, "Error: access denied by GitHub (repo may be private or token invalid)."

    if resp.status_code == 401:
        return None, "Error: GitHub authentication failed (check GITHUB_TOKEN in .env)."

    return resp, None


def _should_skip(path: str) -> bool:
    parts = [p.lower() for p in path.split("/")]
    if any(part in SKIP_DIRS for part in parts[:-1]):
        return True
    filename = parts[-1]
    if filename in SKIP_FILES:
        return True
    _, ext = os.path.splitext(filename)
    return ext in SKIP_EXTS


def list_files(repo: str) -> str:
    """List up to 300 non-binary file paths from the repo's git tree."""
    url = f"{GITHUB_API}/repos/{repo}/git/trees/HEAD"
    resp, err = _github_get(url, params={"recursive": "1"})
    if err:
        return err
    if resp.status_code == 404:
        return f"Error: Repo not found or private ({repo})."
    if resp.status_code == 409:
        return f"Error: Repository '{repo}' is empty."
    if not resp.ok:
        return f"Error: GitHub returned HTTP {resp.status_code} for '{repo}'."

    tree = resp.json().get("tree", [])
    paths = [
        item["path"]
        for item in tree
        if item.get("type") == "blob" and not _should_skip(item["path"])
    ]
    if not paths:
        return "No readable files found in repository."

    shown = paths[:MAX_PATHS]
    result = "\n".join(shown)
    if len(paths) > MAX_PATHS:
        result += f"\n... (truncated to {MAX_PATHS} of {len(paths)} files)"
    return result


def read_file(repo: str, path: str) -> str:
    """Read up to the first 300 lines of a file from GitHub with line numbers."""
    clean_path = path.lstrip("/")
    encoded_path = quote(clean_path, safe="/")
    url = f"{GITHUB_API}/repos/{repo}/contents/{encoded_path}"
    resp, err = _github_get(url)
    if err:
        return err
    if resp.status_code == 404:
        # Check whether the repo itself is missing/private vs just the file.
        repo_resp, repo_err = _github_get(f"{GITHUB_API}/repos/{repo}")
        if repo_err:
            return repo_err
        if repo_resp.status_code == 404:
            return f"Error: Repo not found or private ({repo})."
        return f"Error: File '{clean_path}' not found in '{repo}'."
    if not resp.ok:
        return f"Error: GitHub returned HTTP {resp.status_code} reading '{clean_path}'."

    data = resp.json()
    if isinstance(data, list):
        return f"Error: '{clean_path}' is a directory, not a file."

    encoded = data.get("content", "")
    if not encoded and data.get("size", 0) > 0:
        return f"Error: '{clean_path}' is too large to read via GitHub contents API."

    try:
        raw = base64.b64decode(encoded)
        text = raw.decode("utf-8")
    except (ValueError, UnicodeDecodeError):
        return f"Error: '{clean_path}' appears to be binary or non-UTF-8."

    lines = text.splitlines()[:MAX_LINES]
    if not lines:
        return "(empty file)"
    return "\n".join(f"{i}: {line}" for i, line in enumerate(lines, start=1))


def get_commits(repo: str) -> str:
    """Return the last 30 commits for a repo (date and first line of message)."""
    url = f"{GITHUB_API}/repos/{repo}/commits"
    resp, err = _github_get(url, params={"per_page": 30})
    if err:
        return err
    if resp.status_code == 404:
        return f"Error: Repo not found or private ({repo})."
    if resp.status_code == 409:
        return f"Error: Repository '{repo}' has no commits yet."
    if not resp.ok:
        return f"Error: GitHub returned HTTP {resp.status_code} for commits in '{repo}'."

    commits = resp.json()
    if not commits:
        return "No commits found."

    lines = []
    for item in commits:
        commit = item.get("commit", {})
        date = (commit.get("author") or {}).get("date", "")[:10]
        msg = (commit.get("message") or "").strip()
        first_line = msg.splitlines()[0].strip() if msg else "(no message)"
        lines.append(f"{date} - {first_line}")
    return "\n".join(lines)


if __name__ == "__main__":
    print("=== list_files('octocat/Hello-World') ===")
    print(list_files("octocat/Hello-World"))
    print("\n=== read_file('octocat/Hello-World', 'README') ===")
    print(read_file("octocat/Hello-World", "README"))
    print("\n=== get_commits('octocat/Hello-World') ===")
    print(get_commits("octocat/Hello-World"))
    print("\n=== missing repo check ===")
    print(list_files("octocat/this-repo-definitely-does-not-exist-99999"))
