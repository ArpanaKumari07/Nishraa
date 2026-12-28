"""Streamlit UI for resume job matching and GitHub repository evidence."""
import os
import uuid
from urllib.parse import quote

import requests
import streamlit as st

API_URL = os.environ.get("API_URL", "http://127.0.0.1:8000").rstrip("/")
REQUEST_TIMEOUT = 180
MAX_UPLOAD_BYTES = 5 * 1024 * 1024


def get_visitor_id() -> str:
    if "visitor_id" not in st.session_state:
        st.session_state["visitor_id"] = uuid.uuid4().hex
    return st.session_state["visitor_id"]


def esc(text: str | None) -> str:
    """Escape Markdown and LaTeX characters in untrusted text."""
    out = text or ""
    for ch in ("\\", "`", "*", "_", "[", "]", "!", "$"):
        out = out.replace(ch, "\\" + ch)
    return out


def github_line_url(repo: str, file_path: str, start: int, end: int) -> str:
    encoded_path = quote(file_path.lstrip("/"), safe="/")
    return f"https://github.com/{repo}/blob/HEAD/{encoded_path}#L{start}-L{end}"


def _api_error(resp: requests.Response) -> str:
    try:
        detail = resp.json().get("detail")
        if detail:
            return str(detail)
    except ValueError:
        pass
    return f"Request failed with status {resp.status_code}."


def render_find_jobs_tab(headers: dict[str, str]) -> None:
    st.subheader("Find matching jobs")
    st.caption("Your resume text is sent to an AI provider and is not saved by this app.")

    uploaded = st.file_uploader("Upload your resume (PDF, max 5 MB)", type=["pdf"])
    wishes = st.text_input(
        "What are you looking for?",
        placeholder="e.g., backend or AI internship, remote, no fintech",
        max_chars=500,
    )

    if st.button("Find matches", type="primary"):
        if uploaded is None:
            st.warning("Please upload a PDF resume first.")
            return
        if uploaded.size > MAX_UPLOAD_BYTES:
            st.error("Resume PDF must be 5 MB or smaller.")
            return
        if not wishes.strip():
            st.warning("Please enter what kind of role you want.")
            return

        with st.spinner("Reading resume, searching jobs, and ranking matches..."):
            try:
                resp = requests.post(
                    f"{API_URL}/api/match",
                    files={"file": (uploaded.name, uploaded.getvalue(), "application/pdf")},
                    data={"wishes": wishes.strip()},
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                )
            except requests.RequestException:
                st.error("Could not reach the API server. Please try again.")
                return

        if not resp.ok:
            st.error(_api_error(resp))
            return

        data = resp.json()
        profile = data.get("profile", {})
        matches = data.get("matches", [])

        with st.expander("Extracted profile", expanded=True):
            st.write(esc(profile.get("summary", "")))
            st.write("**Roles wanted:**", esc(", ".join(profile.get("roles_wanted", []))) or "—")
            st.write("**Skills:**", esc(", ".join(profile.get("skills", []))) or "—")
            st.write("**Remote only:**", "Yes" if profile.get("remote_only") else "No")
            st.write("**Dealbreakers:**", esc(", ".join(profile.get("dealbreakers", []))) or "None")

        st.subheader("Top matches")
        if not matches:
            st.info("No good matches right now")
            return

        for idx, job in enumerate(matches[:5], start=1):
            company = esc(job.get("company") or "Unknown company")
            location = esc(job.get("location") or "Unknown location")
            remote_tag = " · Remote" if job.get("remote") else ""
            with st.container(border=True):
                st.markdown(
                    f"**{idx}. {esc(job['title'])}** — {company} ({location}{remote_tag}) · **Score: {job['score']}/10**"
                )
                st.write(f"**Why it fits:** {esc(job['why_it_fits'])}")
                if job.get("quote"):
                    st.caption(f'"{esc(job["quote"])}"')
                st.write(f"**What to check:** {esc(job['what_to_check'])}")


def render_github_tab(headers: dict[str, str]) -> None:
    st.subheader("Check a GitHub repository")
    repo = st.text_input("Public GitHub repository (owner/name)", placeholder="e.g., ArpanaKumari07/Nishraa")

    if st.button("Analyze repository", type="primary"):
        if not repo.strip():
            st.warning("Please enter a repository in owner/name format.")
            return

        with st.spinner("Inspecting repository files, commits, and generating questions..."):
            try:
                resp = requests.post(
                    f"{API_URL}/api/evidence",
                    json={"repo": repo.strip()},
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                )
            except requests.RequestException:
                st.error("Could not reach the API server. Please try again.")
                return

        if not resp.ok:
            st.error(_api_error(resp))
            return

        data = resp.json()
        repo_name = data["repo"]

        st.subheader(f"Evidence report: {esc(repo_name)}")
        for area in data.get("areas", []):
            score = f"{area['score']}/5" if area.get("score") is not None else "Not enough evidence"
            with st.container(border=True):
                st.markdown(f"**{esc(area['area'])}** — `{score}`")
                st.write(esc(area.get("summary", "")))
                for ev in area.get("evidence", []):
                    url = github_line_url(repo_name, ev["file"], ev["start_line"], ev["end_line"])
                    st.markdown(
                        f"- [{esc(ev['file'])}:{ev['start_line']}-{ev['end_line']}]({url}) — {esc(ev['note'])}"
                    )

        st.caption(f"Evidence dropped: {data.get('evidence_dropped', 0)}")

        st.subheader("Interview questions from the code")
        questions = data.get("questions", [])
        if not questions:
            st.info("No code-specific questions generated.")
        for idx, q in enumerate(questions, start=1):
            url = github_line_url(repo_name, q["file"], q["start_line"], q["end_line"])
            with st.container(border=True):
                st.markdown(f"**{idx}. {esc(q['question'])}**")
                st.markdown(f"Source: [{esc(q['file'])}:{q['start_line']}-{q['end_line']}]({url})")
                for point in q.get("good_answer_mentions", []):
                    st.markdown(f"- {esc(point)}")


def main() -> None:
    st.set_page_config(page_title="Job Match & GitHub Evidence", layout="centered")
    st.title("Job Match & GitHub Evidence")

    headers = {"X-Visitor-Id": get_visitor_id()}
    tab_jobs, tab_repo = st.tabs(["Find jobs", "Check a GitHub repo"])
    with tab_jobs:
        render_find_jobs_tab(headers)
    with tab_repo:
        render_github_tab(headers)


if __name__ == "__main__":
    main()
