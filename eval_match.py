"""Score vector, hybrid, and hybrid+AI job matching against human labels."""
import csv
import json
import math
import os
import sys

RUNS_PATH = os.path.join("eval", "runs.json")
LABEL_DIR = os.path.join("eval", "to_label")
RESULTS_PATH = os.path.join("eval", "results.md")

VERSIONS = [
    ("vector", "Vector only"),
    ("hybrid", "Hybrid"),
    ("hybrid_ai", "Hybrid + AI"),
]

POSSIBLE_REASONS = {
    "data_analyst": "hybrid left the good internship out of its top 5, and the AI ranked it 1st.",
    "java_backend": "both good jobs were outside hybrid's top 5, and the AI ranked them 1st and 2nd.",
    "backend_python": "the AI rejected the one job I marked good because it asks for 3-5 years and C/C++/Java, not Python. My label may be too generous here.",
}


def load_profile_labels(profile_id: str, label_dir: str = LABEL_DIR) -> dict[int, int]:
    """Load and validate 0/1 'good' labels from a profile's CSV using utf-8-sig."""
    path = os.path.join(label_dir, f"{profile_id}.csv")
    if not os.path.exists(path):
        print(f"Error: missing label file {path}.")
        sys.exit(1)

    labels: dict[int, int] = {}
    with open(path, mode="r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            jid = int(row["job_id"])
            raw = (row.get("good") or "").strip()
            if raw not in ("0", "1"):
                print(f"Error: invalid 'good' value {raw!r} in {path} for job_id={jid} (must be 0 or 1).")
                sys.exit(1)
            labels[jid] = int(raw)
    return labels


def load_and_validate(
    runs_path: str = RUNS_PATH, label_dir: str = LABEL_DIR
) -> dict[str, dict]:
    """Load eval/runs.json and all CSV labels, verifying every returned job_id is labeled."""
    with open(runs_path, mode="r", encoding="utf-8") as f:
        runs = json.load(f)

    dataset: dict[str, dict] = {}
    for pid, run in runs.items():
        labels = load_profile_labels(pid, label_dir)
        for key, _ in VERSIONS:
            for jid in run.get(key, []):
                if jid not in labels:
                    print(f"Error: job_id {jid} in {runs_path} ({pid}/{key}) has no label in {pid}.csv.")
                    sys.exit(1)
        good_ids = {jid for jid, val in labels.items() if val == 1}
        dataset[pid] = {
            "labels": labels,
            "good_ids": good_ids,
            "vector": run.get("vector", []),
            "hybrid": run.get("hybrid", []),
            "hybrid_ai": run.get("hybrid_ai", []),
        }
    return dataset


def precision_at_5(job_ids: list[int], good_ids: set[int]) -> float:
    """Good jobs in the top 5 divided by 5 (always divides by 5)."""
    hits = sum(1 for jid in job_ids[:5] if jid in good_ids)
    return hits / 5.0


def ndcg_at_5(job_ids: list[int], good_ids: set[int]) -> float:
    """Normalized DCG@5 using all good jobs for the profile as the ideal order."""
    if not good_ids:
        return 0.0
    dcg = sum(
        1.0 / math.log2(rank + 1)
        for rank, jid in enumerate(job_ids[:5], start=1)
        if jid in good_ids
    )
    ideal_hits = min(len(good_ids), 5)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
    return dcg / idcg


def summarize_slice(profiles: dict[str, dict]) -> list[dict]:
    """Compute summary metrics for each version over a dict of profiles."""
    n = len(profiles)
    rows = []
    for key, label in VERSIONS:
        p5_sum = 0.0
        ndcg_sum = 0.0
        total_returned = 0
        total_good_returned = 0

        for item in profiles.values():
            job_ids = item[key][:5]
            good_ids = item["good_ids"]
            p5_sum += precision_at_5(job_ids, good_ids)
            ndcg_sum += ndcg_at_5(job_ids, good_ids)
            total_returned += len(job_ids)
            total_good_returned += sum(1 for jid in job_ids if jid in good_ids)

        avg_p5 = p5_sum / n if n else 0.0
        avg_ndcg = ndcg_sum / n if n else 0.0
        avg_ret = total_returned / n if n else 0.0
        prec_ret = (total_good_returned / total_returned) if total_returned else 0.0

        rows.append({
            "version": label,
            "precision_at_5": avg_p5,
            "ndcg_at_5": avg_ndcg,
            "avg_returned": avg_ret,
            "precision_of_returned": prec_ret,
            "good_returned": total_good_returned,
            "total_returned": total_returned,
        })
    return rows


def best_possible_p5(profiles: dict[str, dict]) -> tuple[int, float]:
    """Return total good labels and the ceiling precision@5 for this slice."""
    if not profiles:
        return 0, 0.0
    total_good = sum(len(item["good_ids"]) for item in profiles.values())
    ceiling = sum(min(len(item["good_ids"]), 5) / 5.0 for item in profiles.values()) / len(profiles)
    return total_good, ceiling


def format_markdown_table(title: str, profiles: dict[str, dict]) -> list[str]:
    total_good, ceiling = best_possible_p5(profiles)
    rows = summarize_slice(profiles)
    lines = [
        f"## {title} ({len(profiles)} profiles)",
        f"- Total good jobs labeled: **{total_good}** | Best possible precision@5: **{ceiling:.3f}**",
        "",
        "| Version | precision@5 | nDCG@5 | Avg returned | Precision of returned | Good / Returned |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for r in rows:
        lines.append(
            f"| {r['version']} | {r['precision_at_5']:.3f} | {r['ndcg_at_5']:.3f} | "
            f"{r['avg_returned']:.2f} | {r['precision_of_returned']:.3f} | "
            f"{r['good_returned']}/{r['total_returned']} |"
        )
    lines.append("")
    return lines


def compare_ai_vs_hybrid(dataset: dict[str, dict]) -> tuple[list[dict], list[dict]]:
    """Compare hybrid+AI against hybrid using nDCG@5."""
    diffs = []
    for pid, item in dataset.items():
        good_ids = item["good_ids"]
        h_ndcg = ndcg_at_5(item["hybrid"], good_ids)
        ai_ndcg = ndcg_at_5(item["hybrid_ai"], good_ids)
        diffs.append({
            "id": pid,
            "hybrid_ndcg": h_ndcg,
            "ai_ndcg": ai_ndcg,
            "delta": ai_ndcg - h_ndcg,
            "hybrid_n": len(item["hybrid"]),
            "ai_n": len(item["hybrid_ai"]),
            "good_n": len(good_ids),
        })

    helped = sorted([d for d in diffs if d["delta"] > 1e-12], key=lambda x: x["delta"], reverse=True)
    hurt = sorted([d for d in diffs if d["delta"] < -1e-12], key=lambda x: x["delta"])
    return helped, hurt


def build_report(dataset: dict[str, dict]) -> str:
    with_good = {pid: item for pid, item in dataset.items() if item["good_ids"]}
    helped, hurt = compare_ai_vs_hybrid(dataset)

    lines = ["# Match Evaluation Results", ""]
    lines.extend(format_markdown_table("All profiles", dataset))
    lines.extend(format_markdown_table("Profiles with at least 1 good job", with_good))

    lines.append("## Hybrid + AI vs Hybrid (by nDCG@5)")
    lines.append("")
    lines.append("### Helped most (AI nDCG@5 > Hybrid nDCG@5)")
    if not helped:
        lines.append("- None (0 profiles improved).")
    else:
        if len(helped) < 2:
            lines.append(f"- Only {len(helped)} profile improved:")
        for d in helped[:2]:
            lines.append(
                f"- **{d['id']}**: hybrid={d['hybrid_ndcg']:.3f} -> hybrid+AI={d['ai_ndcg']:.3f} "
                f"(+{d['delta']:.3f}; returned {d['hybrid_n']} -> {d['ai_n']}, good={d['good_n']})"
            )
            if d["id"] in POSSIBLE_REASONS:
                lines.append(f"  - Possible reason: {POSSIBLE_REASONS[d['id']]}")
        if len(helped) > 2 and abs(helped[1]["delta"] - helped[2]["delta"]) < 1e-12:
            lines.append("- *(Tie for 2nd place in helped most.)*")

    lines.append("")
    lines.append("### Did worst (AI nDCG@5 < Hybrid nDCG@5)")
    if not hurt:
        lines.append("- None (0 profiles got worse).")
    else:
        if len(hurt) < 2:
            lines.append(f"- Only {len(hurt)} profile got worse:")
        for d in hurt[:2]:
            lines.append(
                f"- **{d['id']}**: hybrid={d['hybrid_ndcg']:.3f} -> hybrid+AI={d['ai_ndcg']:.3f} "
                f"({d['delta']:.3f}; returned {d['hybrid_n']} -> {d['ai_n']}, good={d['good_n']})"
            )
            if d["id"] in POSSIBLE_REASONS:
                lines.append(f"  - Possible reason: {POSSIBLE_REASONS[d['id']]}")
        if len(hurt) > 2 and abs(hurt[1]["delta"] - hurt[2]["delta"]) < 1e-12:
            lines.append("- *(Tie for 2nd place in did worst.)*")

    lines.extend([
        "",
        "## Limitations",
        "- Only 10 synthetic profiles were tested.",
        "- One person labeled all jobs.",
        "- Very few jobs were labeled good across the dataset.",
        "- Labels were judged mostly from the first 300 characters of each job description.",
        "- Vector-only search did not apply dealbreaker filtering or the per-company cap.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    dataset = load_and_validate()
    report = build_report(dataset)
    os.makedirs(os.path.dirname(RESULTS_PATH), exist_ok=True)
    with open(RESULTS_PATH, mode="w", encoding="utf-8") as f:
        f.write(report)
    print(report)
    print(f"Saved report to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
