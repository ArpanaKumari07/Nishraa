# Job Match (working name)

Finds jobs that fit a person, and shows proof of their skill from their own code.

## Start (one command)

Needs Docker Desktop (open and running).

```powershell
copy .env.example .env
```

Put your `LLM_API_KEY` (and optional `GITHUB_TOKEN`) in `.env`, then start all services:

```powershell
docker compose up --build
```

Open the web page at **http://localhost:8501** (API runs at `http://127.0.0.1:8000`).

On Mac or Linux, use `cp` instead of `copy`.

## Loading jobs (first-time setup)

A brand-new database starts empty. Download `postings.csv` (from `<dataset link — ask owner>`) into `data/postings.csv`, then with `db` running load and embed the jobs once:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python load_jobs.py
.venv\Scripts\python embed_jobs.py
```

`load_jobs.py` skips rows missing a title or with descriptions under 200 characters, samples 5,000 eligible rows, and deduplicates by `content_hash` (`ON CONFLICT DO NOTHING`), keeping ~4,900 unique jobs.

On Mac or Linux, use `.venv/bin/python`.

## Running the tests

Tests automatically use a separate `fitproof_test` database (never your main `fitproof` database).

```powershell
.venv\Scripts\python -m pytest tests/
```
