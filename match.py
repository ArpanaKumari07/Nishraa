"""Match a resume PDF + wishes against jobs, filtering out dealbreakers."""
import re
import sys

from common import get_conn
from hybrid_search import hybrid_search
from candidate_profile import Profile, extract_profile, profile_to_query, read_resume

RESUME_PATH = "data/resume.pdf"


def _load_descriptions(job_ids: list[int]) -> dict[int, str]:
    """Fetch job descriptions for candidate IDs so we can check dealbreakers."""
    if not job_ids:
        return {}
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT id, description FROM jobs WHERE id = ANY(%s)",
            (job_ids,),
        ).fetchall()
    return {job_id: desc for job_id, desc in rows}


def find_dealbreaker(job: dict, description: str, dealbreakers: list[str]) -> str | None:
    """Return the first dealbreaker word found in title, company, or description, else None."""
    if not dealbreakers:
        return None
    haystack = f"{job.get('title') or ''} {job.get('company') or ''} {description}"
    for word in dealbreakers:
        term = word.strip()
        if term and re.search(rf"\b{re.escape(term)}\b", haystack, flags=re.IGNORECASE):
            return term
    return None


def has_dealbreaker(job: dict, description: str, dealbreakers: list[str]) -> bool:
    """Return True if any dealbreaker appears as a whole word in title, company, or description."""
    return find_dealbreaker(job, description, dealbreakers) is not None

def limit_per_company(jobs, max_per=2):
    counts = {}
    kept = []
    for job in jobs:
        key = (job["company"] or "").lower().replace(" ", "")
        if counts.get(key, 0) < max_per:
            kept.append(job)
            counts[key] = counts.get(key, 0) + 1
    return kept

def search_with_dealbreakers(profile: Profile, limit: int = 20) -> tuple[list[dict], list[dict]]:
    """Search for matching jobs, separating dealbreaker hits into set_aside."""
    query = profile_to_query(profile)
    # Fetch extra candidates so filtering dealbreakers still leaves enough results.
    candidates = hybrid_search(query, limit=max(limit * 3, 50), remote_only=profile.remote_only)
    descriptions = _load_descriptions([job["id"] for job in candidates])

    matches = []
    set_aside = []
    for job in candidates:
        desc = descriptions.get(job["id"], "")
        term = find_dealbreaker(job, desc, profile.dealbreakers)
        if term:
            set_aside.append({
                "job_id": job["id"],
                "title": job["title"],
                "company": job["company"],
                "reason": f"dealbreaker: {term}",
            })
        else:
            job["description"] = desc
            matches.append(job)

    matches = limit_per_company(matches)
    return matches[:limit], set_aside


def find_matches(profile: Profile, limit: int = 20) -> list[dict]:
    """Search for matching jobs and remove any that contain a dealbreaker."""
    matches, _ = search_with_dealbreakers(profile, limit=limit)
    return matches                     


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: .venv\\Scripts\\python match.py "your wishes here"')
        sys.exit(1)

    wishes = " ".join(sys.argv[1:]).strip()
    resume_text = read_resume(RESUME_PATH)
    profile = extract_profile(resume_text, wishes)

    print("=== Profile ===")
    print(profile.model_dump_json(indent=2))

    matches = find_matches(profile, limit=20)
    print(f"\n=== Top {min(10, len(matches))} Matches ===")
    if not matches:
        print("No matching jobs found.")
        return
    for rank, job in enumerate(matches[:10], start=1):
        company = job["company"] or "Unknown company"
        location = job["location"] or "Unknown location"
        remote_tag = " [Remote]" if job["remote"] else ""
        print(f"{rank}. [{job['id']}] {job['title']} — {company} ({location}){remote_tag} | score={job['score']:.4f}")


if __name__ == "__main__":
    main()

