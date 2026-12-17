"""Step 1: is Postgres + pgvector running?"""
import os

import psycopg
from dotenv import load_dotenv

load_dotenv()

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    version = conn.execute(
        "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
    ).fetchone()
    jobs = conn.execute("SELECT count(*) FROM jobs").fetchone()[0]

print(f"OK: pgvector {version[0]} is on, jobs table has {jobs} rows")
