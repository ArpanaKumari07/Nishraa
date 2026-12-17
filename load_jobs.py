"""Load 5,000 sampled jobs from data/postings.csv into Postgres."""
import csv
import hashlib
import os
import random

import psycopg
from dotenv import load_dotenv

CSV_PATH = "data/postings.csv"
TARGET_COUNT = 5000
RANDOM_SEED = 42
MIN_DESCRIPTION_LEN = 200


def parse_remote(value: str | None) -> bool | None:
    """Return True/False if remote_allowed is stated, otherwise None."""
    cleaned = (value or "").strip().lower()
    if cleaned in ("1", "1.0", "true", "yes"):
        return True
    if cleaned in ("0", "0.0", "false", "no"):
        return False
    return None


def make_content_hash(title: str, company: str | None, description: str) -> str:
    """Hash trimmed, lowercase title + company + description to deduplicate jobs."""
    text = "\n".join([
        title.strip().lower(),
        (company or "").strip().lower(),
        description.strip().lower(),
    ])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sample_jobs(csv_path: str, limit: int, seed: int) -> list[dict]:
    """Stream the CSV and reservoir-sample eligible jobs across the whole file."""
    rng = random.Random(seed)
    sample: list[dict] = []
    seen = 0

    with open(csv_path, mode="r", encoding="utf-8", errors="replace", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            title = (row.get("title") or "").strip()
            description = (row.get("description") or "").strip()
            if not title or len(description) < MIN_DESCRIPTION_LEN:
                continue

            company = (row.get("company_name") or "").strip() or None
            location = (row.get("location") or "").strip() or None
            remote = parse_remote(row.get("remote_allowed"))

            job = {
                "content_hash": make_content_hash(title, company, description),
                "title": title,
                "company": company,
                "location": location,
                "remote": remote,
                "description": description,
            }

            # Reservoir sampling keeps memory O(limit) while sampling evenly across the file.
            if len(sample) < limit:
                sample.append(job)
            else:
                pick = rng.randint(0, seen)
                if pick < limit:
                    sample[pick] = job
            seen += 1

    return sample


def insert_jobs(jobs: list[dict]) -> int:
    """Insert jobs into Postgres, skipping duplicates by content_hash."""
    load_dotenv()
    sql = """
        INSERT INTO jobs (content_hash, title, company, location, remote, description)
        VALUES (%(content_hash)s, %(title)s, %(company)s, %(location)s, %(remote)s, %(description)s)
        ON CONFLICT (content_hash) DO NOTHING
    """
    inserted = 0
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        with conn.cursor() as cur:
            for job in jobs:
                cur.execute(sql, job)
                inserted += cur.rowcount
    return inserted


def main() -> None:
    jobs = sample_jobs(CSV_PATH, TARGET_COUNT, RANDOM_SEED)
    inserted = insert_jobs(jobs)
    print(f"Sampled {len(jobs)} eligible jobs, inserted {inserted} new rows.")


if __name__ == "__main__":
    main()
