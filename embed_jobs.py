"""Generate and store 384-dim embeddings for jobs where embedding IS NULL."""
from common import format_vector, get_conn, get_model

BATCH_SIZE = 64


def main() -> None:
    model = get_model()
    done = 0

    with get_conn() as conn:
        total_remaining = conn.execute(
            "SELECT count(*) FROM jobs WHERE embedding IS NULL"
        ).fetchone()[0]
        print(f"Found {total_remaining} jobs without embeddings.")

        while True:
            rows = conn.execute(
                """
                SELECT id, title, description
                FROM jobs
                WHERE embedding IS NULL
                ORDER BY id
                LIMIT %s
                """,
                (BATCH_SIZE,),
            ).fetchall()

            if not rows:
                break

            texts = [f"{title}\n\n{description}" for _, title, description in rows]
            embeddings = list(model.embed(texts))

            with conn.cursor() as cur:
                for (job_id, _, _), vec in zip(rows, embeddings):
                    cur.execute(
                        "UPDATE jobs SET embedding = %s::vector WHERE id = %s",
                        (format_vector(vec), job_id),
                    )
            conn.commit()

            done += len(rows)
            print(f"Embedded {done}/{total_remaining} jobs...")

    print("Done embedding jobs.")


if __name__ == "__main__":
    main()
