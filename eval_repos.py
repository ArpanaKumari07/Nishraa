"""Evaluate the GitHub evidence agent against human labels in eval/repo_labels.csv."""
import csv
import json
import os
import sys
import time

from openai import APIError, RateLimitError
from pydantic import ValidationError

from agent import inspect_repo
from evidence import AREAS, score_repo, verify_report

LABELS_PATH = os.path.join("eval", "repo_labels.csv")
CACHE_PATH = os.path.join("eval", "agent_scores.json")
RERUN_PATH = os.path.join("eval", "rerun_scores.json")
SLEEP_SECONDS = 3


def _parse_score(raw: str | None) -> int | None:
    cleaned = (raw or "").strip()
    return int(cleaned) if cleaned else None


def load_labels(path: str) -> list[dict]:
    """Read human labels from CSV; blank cells become None."""
    rows = []
    with open(path, mode="r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            repo = (row.get("repo") or "").strip()
            if not repo:
                continue
            rows.append({
                "repo": repo,
                "scores": {area: _parse_score(row.get(area)) for area in AREAS},
            })
    return rows


def load_cache(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, mode="r", encoding="utf-8") as f:
        return json.load(f)


def save_cache(path: str, cache: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, mode="w", encoding="utf-8") as f:
        json.dump(cache, f, indent=2)


def evaluate_repo(repo: str) -> dict:
    """Run inspect_repo -> score_repo -> verify_report for one repo."""
    try:
        data = inspect_repo(repo)
        if data.get("error"):
            return {"scores": {}, "report": None, "error": data["error"], "evidence_dropped": 0}
        raw_report = score_repo(data)
        report, dropped = verify_report(raw_report, data["read_files"])
        return {
            "scores": {area.area: area.score for area in report.areas},
            "report": report.model_dump(),
            "error": None,
            "evidence_dropped": dropped,
        }
    except RateLimitError:
        return {"scores": {}, "report": None, "error": "LLM rate limit hit", "evidence_dropped": 0}
    except (APIError, ValidationError, RuntimeError) as exc:
        return {
            "scores": {},
            "report": None,
            "error": f"LLM error ({exc.__class__.__name__})",
            "evidence_dropped": 0,
        }


def compute_stats(labels: list[dict], cache: dict) -> tuple[dict, dict]:
    """Compute per-area and total comparison metrics."""
    per_area = {}
    totals = {
        "scored_pairs": 0,
        "exact": 0,
        "close": 0,
        "gaps": [],
        "both_null": 0,
        "human_null_agent_num": 0,
        "human_num_agent_null": 0,
    }

    for area in AREAS:
        stats = {
            "scored_pairs": 0,
            "exact": 0,
            "close": 0,
            "gaps": [],
            "both_null": 0,
            "human_null_agent_num": 0,
            "human_num_agent_null": 0,
        }
        for item in labels:
            entry = cache.get(item["repo"], {})
            if entry.get("error"):
                continue
            h = item["scores"][area]
            a = entry.get("scores", {}).get(area)

            if h is not None and a is not None:
                diff = abs(h - a)
                stats["scored_pairs"] += 1
                stats["gaps"].append(diff)
                if diff == 0:
                    stats["exact"] += 1
                if diff <= 1:
                    stats["close"] += 1
            elif h is None and a is None:
                stats["both_null"] += 1
            elif h is None and a is not None:
                stats["human_null_agent_num"] += 1
            else:
                stats["human_num_agent_null"] += 1

        per_area[area] = stats
        for key in ("scored_pairs", "exact", "close", "both_null", "human_null_agent_num", "human_num_agent_null"):
            totals[key] += stats[key]
        totals["gaps"].extend(stats["gaps"])

    return per_area, totals


def print_table(per_area: dict, totals: dict) -> None:
    header = (
        f"{'Area':<12} {'Pairs':>5} {'Exact':>7} {'Close<=1':>9} "
        f"{'AvgGap':>7} {'BothNull':>9} {'H:Null/A:Num':>12} {'H:Num/A:Null':>12}"
    )
    print("\n=== Evaluation Summary ===")
    print(header)
    print("-" * len(header))

    for name in list(AREAS) + ["TOTAL"]:
        s = totals if name == "TOTAL" else per_area[name]
        pairs = s["scored_pairs"]
        exact_str = f"{s['exact']}/{pairs}" if pairs else "0/0"
        close_str = f"{s['close']}/{pairs}" if pairs else "0/0"
        avg_gap = f"{(sum(s['gaps']) / pairs):.2f}" if pairs else "n/a"
        if name == "TOTAL":
            print("-" * len(header))
        print(
            f"{name:<12} {pairs:>5} {exact_str:>7} {close_str:>9} "
            f"{avg_gap:>7} {s['both_null']:>9} {s['human_null_agent_num']:>12} {s['human_num_agent_null']:>12}"
        )


def repo_disagreements(labels: list[dict], cache: list | dict) -> list[tuple[float, str, list[str]]]:
    """Rank repos from largest to smallest disagreement with human labels."""
    ranked = []
    for item in labels:
        repo = item["repo"]
        entry = cache.get(repo, {})
        if entry.get("error"):
            continue
        total_gap = 0.0
        details = []
        for area in AREAS:
            h = item["scores"][area]
            a = entry.get("scores", {}).get(area)
            if h != a:
                if h is not None and a is not None:
                    total_gap += abs(h - a)
                else:
                    # Count a score vs "not enough evidence" mismatch as 2 points of disagreement.
                    total_gap += 2.0
                details.append(f"{area}: human={h}, agent={a}")
        if details:
            ranked.append((total_gap, repo, details))
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked


def _run_targeted_fresh(targets: list[str], cache: dict) -> None:
    """Re-run specific repos into eval/rerun_scores.json without touching agent_scores.json."""
    rerun_cache = load_cache(RERUN_PATH)
    for idx, repo in enumerate(targets):
        if idx > 0:
            time.sleep(SLEEP_SECONDS)
        print(f"\n[fresh {idx + 1}/{len(targets)}] Evaluating {repo}...")
        rerun_cache[repo] = evaluate_repo(repo)
        save_cache(RERUN_PATH, rerun_cache)

    print("\n=== Old Score vs New Score ===")
    for repo in targets:
        old_scores = cache.get(repo, {}).get("scores", {})
        new_entry = rerun_cache.get(repo, {})
        if new_entry.get("error"):
            print(f"\n{repo}: ERROR -> {new_entry['error']}")
            continue
        new_scores = new_entry.get("scores", {})
        changed = False
        print(f"\n{repo}:")
        for area in AREAS:
            old_val = old_scores.get(area)
            new_val = new_scores.get(area)
            marker = " (changed)" if old_val != new_val else ""
            if old_val != new_val:
                changed = True
            print(f"  {area:<10} old={old_val}  new={new_val}{marker}")
        print(f"  Changed: {'YES' if changed else 'NO'}")


def main() -> None:
    args = sys.argv[1:]
    fresh_all = "--fresh" in args and len(args) == 1
    fresh_targets = [a for a in args if a != "--fresh"] if "--fresh" in args else []

    labels = load_labels(LABELS_PATH)
    cache = load_cache(CACHE_PATH)

    if fresh_targets:
        _run_targeted_fresh(fresh_targets, cache)
        return

    ran_any = False
    for idx, item in enumerate(labels, start=1):
        repo = item["repo"]
        should_run = (
            fresh_all
            or repo not in cache
            or bool(cache[repo].get("error"))
        )
        if not should_run:
            print(f"[{idx}/{len(labels)}] {repo} (cached)")
            continue

        if ran_any:
            time.sleep(SLEEP_SECONDS)
        print(f"\n[{idx}/{len(labels)}] Evaluating {repo}...")
        cache[repo] = evaluate_repo(repo)
        save_cache(CACHE_PATH, cache)
        ran_any = True

        if cache[repo].get("error"):
            print(f"  -> Failed: {cache[repo]['error']}")
        else:
            print(f"  -> Scores: {cache[repo]['scores']} (dropped={cache[repo]['evidence_dropped']})")

    errors = [(r["repo"], cache[r["repo"]]["error"]) for r in labels if cache.get(r["repo"], {}).get("error")]
    if errors:
        print("\n=== Failed Repos ===")
        for repo, err in errors:
            print(f"- {repo}: {err}")

    per_area, totals = compute_stats(labels, cache)
    print_table(per_area, totals)

    disagreements = repo_disagreements(labels, cache)
    print("\n=== Biggest Disagreements ===")
    if not disagreements:
        print("(none)")
    for gap, repo, details in disagreements[:5]:
        print(f"- {repo} (gap={gap:.1f}): " + "; ".join(details))


if __name__ == "__main__":
    main()
