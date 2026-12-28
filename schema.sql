CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS jobs (
    id           BIGSERIAL PRIMARY KEY,
    content_hash TEXT UNIQUE NOT NULL,   -- same job twice = same hash, so we skip it
    title        TEXT NOT NULL,
    company      TEXT,
    location     TEXT,
    remote       BOOLEAN,
    description  TEXT NOT NULL,
    embedding    VECTOR(384),            -- all-MiniLM-L6-v2 gives 384 numbers
    search_text  TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('english', title || ' ' || description)
    ) STORED
);

-- Fast keyword search
CREATE INDEX IF NOT EXISTS jobs_text_idx ON jobs USING GIN (search_text);
-- Fast "closest meaning" search
CREATE INDEX IF NOT EXISTS jobs_vec_idx ON jobs USING hnsw (embedding vector_cosine_ops);

CREATE TABLE IF NOT EXISTS users (
    id            BIGSERIAL PRIMARY KEY,
    name          TEXT NOT NULL,
    email         TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
