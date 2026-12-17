"""Search jobs by semantic similarity using cosine distance (<=>)."""
import sys

from common import format_vector, get_conn, get_model


def search_jobs(query: str, limit: int = 5) -> list[tuple]:
    """Embed the query and return the closest jobs by cosine distance."""
    model = get_model()
    query_vec = format_vector(next(model.embed([query])))

    sql = """
        SELECT id, title, company, location, (embedding <=> %s::vector) AS distance
        FROM jobs
        WHERE embedding IS NOT NULL
        ORDER BY embedding <=> %s::vector
        LIMIT %s
    """
    with get_conn() as conn:
        return conn.execute(sql, (query_vec, query_vec, limit)).fetchall()


def main() -> None:
    if len(sys.argv) < 2:
        print('Usage: .venv\\Scripts\\python try_search.py "your search query"')
        sys.exit(1)

    query = " ".join(sys.argv[1:]).strip()
    results = search_jobs(query)

    if not results:
        print("No embedded jobs found.")
        return

    print(f"Top {len(results)} matches for: {query!r}\n")
    for rank, (job_id, title, company, location, distance) in enumerate(results, start=1):
        company_str = company or "Unknown company"
        location_str = location or "Unknown location"
        print(f"{rank}. [{job_id}] {title} — {company_str} ({location_str}) | distance={distance:.4f}")


if __name__ == "__main__":
    main()
