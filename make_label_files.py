"""Generate blinded label CSVs in eval/to_label/ and save run order in eval/runs.json."""
import csv
import json
import os
import random
import sys
import time

from hybrid_search import vector_search
from match import _load_descriptions, find_matches
from candidate_profile import Profile, extract_profile, profile_to_query
from rerank import JobVerdict, check_verdicts, rerank

PROFILES_PATH = os.path.join("eval", "match_profiles.json")
RUNS_PATH = os.path.join("eval", "runs.json")
LABEL_DIR = os.path.join("eval", "to_label")
SEED = 42
SLEEP_SECONDS = 2


def load_json(path: str, default):
    if not os.path.exists(path):
        return default
    with open(path, mode="r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode="w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def ensure_no_existing_labels(label_dir: str) -> None:
    """Stop immediately if any CSV in label_dir already has values in 'good'."""
    if not os.path.isdir(label_dir):
        return
    for name in sorted(os.listdir(label_dir)):
        if not name.endswith(".csv"):
            continue
        path = os.path.join(label_dir, name)
        with open(path, mode="r", encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if (row.get("good") or "").strip():
                    print(f"Error: {path} already has labels in the 'good' column. Stopping without writing anything.")
                    sys.exit(1)


def write_label_csv(profile_id: str, jobs: list[dict], descriptions: dict[int, str]) -> str:
    """Write one shuffled, deduplicated CSV with an empty 'good' column."""
    os.makedirs(LABEL_DIR, exist_ok=True)
    out_path = os.path.join(LABEL_DIR, f"{profile_id}.csv")
    fieldnames = ["job_id", "title", "company", "location", "remote", "first_300_chars", "good"]

    with open(out_path, mode="w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for job in jobs:
            snippet = " ".join((descriptions.get(job["id"]) or "").split())[:300]
            writer.writerow({
                "job_id": job["id"],
                "title": job["title"],
                "company": job["company"] or "",
                "location": job["location"] or "",
                "remote": "" if job["remote"] is None else str(job["remote"]),
                "first_300_chars": snippet,
                "good": "",
            })
    return out_path


def main() -> None:
    ensure_no_existing_labels(LABEL_DIR)

    profiles_data = load_json(PROFILES_PATH, [])
    runs = load_json(RUNS_PATH, {})
    rng = random.Random(SEED)
    called_llm = False

    for idx, item in enumerate(profiles_data, start=1):
        pid = item["id"]
        cached = runs.get(pid, {})

        if "profile" in cached:
            profile = Profile(**cached["profile"])
        else:
            if called_llm:
                time.sleep(SLEEP_SECONDS)
            resume_text = f"Level: {item['level']}\nSkills: {', '.join(item['skills'])}"
            profile = extract_profile(resume_text, item["wishes"])
            called_llm = True

        query = profile_to_query(profile)
        vec_top5 = vector_search(query, limit=5, remote_only=profile.remote_only)
        hybrid_20 = find_matches(profile, limit=20)
        hybrid_20_ids = [j["id"] for j in hybrid_20]
        hybrid_top5 = hybrid_20[:5]

        if "ai_verdicts" in cached:
            if "hybrid_20" in cached and cached["hybrid_20"] != hybrid_20_ids:
                print(
                    f"Error: hybrid_20 job list changed for '{pid}'. "
                    "Saved AI verdicts no longer match those positions. Stopping."
                )
                sys.exit(1)
            verdicts = [JobVerdict(**v) for v in cached["ai_verdicts"]]
            ai_status = "cached"
        else:
            if not hybrid_20:
                verdicts = []
            else:
                if called_llm:
                    time.sleep(SLEEP_SECONDS)
                verdicts = rerank(profile.model_dump_json(), hybrid_20)
                called_llm = True
            ai_status = "fresh"

        ai_top5_verdicts, _ = check_verdicts(verdicts, hybrid_20)
        ai_top5_jobs = [hybrid_20[v.job_id] for v in ai_top5_verdicts]

        # Collect descriptions for all jobs (vector results might not be in hybrid_20).
        all_jobs_by_id: dict[int, dict] = {}
        descriptions: dict[int, str] = {}
        for job in hybrid_20:
            all_jobs_by_id[job["id"]] = job
            descriptions[job["id"]] = job.get("description", "")
        missing_desc_ids = [j["id"] for j in vec_top5 if j["id"] not in descriptions]
        if missing_desc_ids:
            descriptions.update(_load_descriptions(missing_desc_ids))
        for job in vec_top5:
            all_jobs_by_id.setdefault(job["id"], job)

        combined_ids = list({j["id"] for j in (vec_top5 + hybrid_top5 + ai_top5_jobs)})
        rng.shuffle(combined_ids)
        shuffled_jobs = [all_jobs_by_id[jid] for jid in combined_ids]

        csv_path = write_label_csv(pid, shuffled_jobs, descriptions)
        runs[pid] = {
            "profile": profile.model_dump(),
            "vector": [j["id"] for j in vec_top5],
            "hybrid": [j["id"] for j in hybrid_top5],
            "hybrid_20": hybrid_20_ids,
            "hybrid_ai": [j["id"] for j in ai_top5_jobs],
            "ai_verdicts": [v.model_dump() for v in verdicts],
        }
        save_json(RUNS_PATH, runs)

        print(
            f"[{idx}/{len(profiles_data)}] {pid}: "
            f"vector={len(vec_top5)}, hybrid={len(hybrid_top5)}, hybrid_ai={len(ai_top5_jobs)} ({ai_status}) "
            f"-> {len(shuffled_jobs)} unique jobs in {csv_path}"
        )

    print(f"\nSaved run metadata to {RUNS_PATH} and label CSVs to {LABEL_DIR}/")


if __name__ == "__main__":
    main()
