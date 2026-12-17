"""Hybrid search combining vector similarity and Postgres full-text search via RRF."""
import sys

from common import format_vector, get_conn, get_model


def _rows_to_dicts(rows: list[tuple]) -> list[dict]:
    return [
        {
            "id": job_id,
            "title": title,
            "company": company,
            "location": location,
            "remote": remote,
            "score": float(score),
        }
        for job_id, title, company, location, remote, score in rows
    ]


def vector_search(query: str, limit: int = 50, remote_only: bool = False) -> list[dict]:
    """Return closest jobs by cosine distance, optionally filtered to remote jobs."""
    if not query.strip():
        return []

    model = get_model()
    query_vec = format_vector(next(model.embed([query])))

    sql = """
        SELECT id, title, company, location, remote, (1 - (embedding <=> %s::vector)) AS score
        FROM jobs
        WHERE embedding IS NOT NULL
          AND (%s = FALSE OR remote IS TRUE)
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    """
    with get_conn() as conn:
        rows = conn.execute(sql, (query_vec, remote_only, query_vec, limit)).fetchall()
    return _rows_to_dicts(rows)


def keyword_search(query: str, limit: int = 50, remote_only: bool = False) -> list[dict]:
    """Return jobs matching any query word in search_text, ordered by ts_rank."""
    if not query.strip():
        return []

    sql = """
        WITH tsq AS (
            SELECT replace(plainto_tsquery('english', %s)::text, '&', '|')::tsquery AS q
        )
        SELECT j.id, j.title, j.company, j.location, j.remote, ts_rank(j.search_text, tsq.q) AS score
        FROM jobs j, tsq
        WHERE tsq.q <> ''::tsquery
          AND j.search_text @@ tsq.q
          AND (%s = FALSE OR j.remote IS TRUE)
        ORDER BY score DESC
        LIMIT %s
    """
    with get_conn() as conn:
        rows = conn.execute(sql, (query, remote_only, limit)).fetchall()
    return _rows_to_dicts(rows)


def merge(lists: list[list[dict]], k: int = 60) -> list[dict]:
    """Merge ranked job lists using Reciprocal Rank Fusion (1 / (k + rank))."""
    scores: dict[int, float] = {}
    jobs_by_id: dict[int, dict] = {}

    for ranked in lists:
        for rank, job in enumerate(ranked, start=1):
            job_id = job["id"]
            scores[job_id] = scores.get(job_id, 0.0) + 1.0 / (k + rank)
            if job_id not in jobs_by_id:
                jobs_by_id[job_id] = dict(job)

    merged = []
    for job_id, rrf_score in sorted(scores.items(), key=lambda item: item[1], reverse=True):
        item = dict(jobs_by_id[job_id])
        item["score"] = rrf_score
        merged.append(item)
    return merged


def hybrid_search(query: str, limit: int = 10, remote_only: bool = False) -> list[dict]:
    """Run vector and keyword search with the same filter and merge with RRF."""
    fetch_limit = max(limit, 50)
    vec_results = vector_search(query, limit=fetch_limit, remote_only=remote_only)
    kw_results = keyword_search(query, limit=fetch_limit, remote_only=remote_only)
    return merge([vec_results, kw_results])[:limit]


def _print_results(heading: str, results: list[dict], top_n: int = 5) -> None:
    print(f"=== {heading} ===")
    if not results:
        print("  (no results)\n")
        return
    for rank, job in enumerate(results[:top_n], start=1):
        company = job["company"] or "Unknown company"
        location = job["location"] or "Unknown location"
        print(f"  {rank}. [{job['id']}] {job['title']} — {company} ({location}) | score={job['score']:.4f}")
    print()


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: .venv\\Scripts\\python hybrid_search.py "your search query"')
        sys.exit(1)

    query = " ".join(sys.argv[1:]).strip()
    vec_results = vector_search(query, limit=50)
    kw_results = keyword_search(query, limit=50)
    merged_results = merge([vec_results, kw_results])

    print(f"Query: {query!r}\n")
    _print_results("Vector (top 5)", vec_results)
    _print_results("Keyword (top 5)", kw_results)
    _print_results("Hybrid RRF (top 5)", merged_results)


if __name__ == "__main__":
    main()
