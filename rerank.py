import os
import re
import sys
from pydantic import BaseModel, Field
from common import get_llm
from match import find_matches, RESUME_PATH
from candidate_profile import extract_profile, read_resume


class JobVerdict(BaseModel):
    job_id: int
    score: int = Field(ge=0, le=10)
    level_fits: bool
    why_it_fits: str
    quote: str
    what_to_check: str


class Verdicts(BaseModel):
    verdicts: list[JobVerdict]


SYSTEM = """You help a student find jobs. Read the profile and the jobs, and give one verdict per job.
Use the ID shown for job_id.
1. Judge on skills, level (student, intern, 0 years) and the person's wishes.
2. Senior, Staff, Lead or Manager roles do not fit a student: give them a low score.
3. quote must be copied word for word from that job's text. Never make it up.
4. why_it_fits and what_to_check must each be ONE short sentence.
"""

SENIOR_WORDS = ["senior", "staff", "lead", "manager"]


def jobs_to_text(jobs):
    parts = []
    for i, job in enumerate(jobs):
        parts.append(
            f"ID: {i}\nTitle: {job['title']}\nCompany: {job['company']}\n"
            f"Location: {job['location']}\nText: {job['description'][:1500]}"
        )
    return "\n\n---\n\n".join(parts)


def rerank(profile, jobs):
    jobs_text = jobs_to_text(jobs)
    client = get_llm()
    resp = client.beta.chat.completions.parse(
        model=os.environ["LLM_MODEL"],
        messages=[
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"PROFILE:\n{profile}\n\nJOBS:\n{jobs_text}"},
        ],
        response_format=Verdicts,
    )
    parsed = resp.choices[0].message.parsed
    if parsed is None:
        raise RuntimeError("The model did not return valid verdicts. Please try again.")
    return parsed.verdicts


def clean(text):
    # lowercase + squash extra spaces
    return " ".join(text.lower().split())


def verify_quote(verdict: JobVerdict, job: dict) -> bool:
    """Clear verdict.quote if it does not appear in the job text; return True if found."""
    job_text = (job["title"] or "") + " " + (job["company"] or "") + " " + (job["description"] or "")
    if verdict.quote == "" or clean(verdict.quote) not in clean(job_text):
        verdict.quote = ""
        verdict.what_to_check = "quote not found. " + verdict.what_to_check
        return False
    return True


def check_verdicts(verdicts, jobs):
    good = []
    not_found = 0

    for v in verdicts:
        # 1. skip ids that were not sent
        if v.job_id < 0 or v.job_id >= len(jobs):
            continue

        job = jobs[v.job_id]

        # 2. is the quote really in the job text?
        if not verify_quote(v, job):
            not_found += 1

        # 3. keep only good scores
        if v.score >= 6:
            good.append(v)

    # 4. best first, max 5
    good.sort(key=lambda v: v.score, reverse=True)
    return good[:5], not_found


def is_senior(title):
    title = (title or "").lower()
    for word in SENIOR_WORDS:
        if re.search(rf"\b{re.escape(word)}\b", title):
            return True
    return False


def count_senior(titles):
    count = 0
    for t in titles:
        if is_senior(t):
            count += 1
    return count


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print('Usage: .venv\\Scripts\\python rerank.py "your wishes here"')
        sys.exit(1)

    wishes = " ".join(sys.argv[1:]).strip()
    resume_text = read_resume(RESUME_PATH)
    profile = extract_profile(resume_text, wishes)

    jobs = find_matches(profile, 20)
    if not jobs:
        print("No jobs found from search.")
        sys.exit(0)

    # ---------- BEFORE ----------
    print("=== BEFORE (top 10 from search) ===")
    for rank, job in enumerate(jobs[:10], start=1):
        print(f"{rank}. {job['title']} — {job['company'] or 'Unknown company'}")

    # ---------- AI + checks ----------
    try:
        verdicts = rerank(profile.model_dump_json(), jobs)
    except RuntimeError as exc:
        print(f"Error: {exc}")
        sys.exit(1)
    final, not_found = check_verdicts(verdicts, jobs)

    # ---------- AFTER ----------
    print("\n=== AFTER (AI ranked) ===")
    if not final:
        print("No good matches right now")
    for rank, v in enumerate(final, start=1):
        job = jobs[v.job_id]
        print(f"\n{rank}. {job['title']} — {job['company'] or 'Unknown company'}  (score {v.score}/10)")
        print(f"   Why:   {v.why_it_fits}")
        print(f'   Quote: "{v.quote}"')
        print(f"   Check: {v.what_to_check}")

    # ---------- numbers ----------
    before_titles = [job["title"] for job in jobs[:5]]
    after_titles = [jobs[v.job_id]["title"] for v in final]

    print("\n=== Numbers ===")
    print("Senior/Staff/Lead/Manager in top 5 BEFORE:", count_senior(before_titles))
    print("Senior/Staff/Lead/Manager in top 5 AFTER: ", count_senior(after_titles))
    print("Quotes not found:", not_found)