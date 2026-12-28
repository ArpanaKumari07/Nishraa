# Nishraa

Finds jobs that fit a person, explains why with quotes, shows proof of their skill from their GitHub code, and lets logged-in users save their results to History.

Live site: **https://nishraa.onrender.com** *(the first load can take about 1 minute because the free server sleeps).*

## Start (one command)

Needs Docker Desktop (open and running).

```powershell
copy .env.example .env
```

Put your `LLM_API_KEY`, `JWT_SECRET`, `COOKIE_SECURE`, and optional `GITHUB_TOKEN` in `.env`:

- `JWT_SECRET`: generate a 32+ character secret with:
  ```powershell
  python -c "import secrets; print(secrets.token_urlsafe(32))"
  ```
- `COOKIE_SECURE`: set to `false` on localhost, or `true` when serving over HTTPS.

Then start everything:

```powershell
docker compose up --build
```

Open **http://localhost:8000** in your browser.

On Mac or Linux, use `cp` instead of `copy`.

## Loading jobs (first-time setup)

A brand-new database starts empty. Download `postings.csv` from [LinkedIn Job Postings on Kaggle](https://www.kaggle.com/datasets/arshkon/linkedin-job-postings) (only `postings.csv` is needed, about 517 MB; Kaggle may ask you to sign in) and place it in `data/postings.csv`, then with `db` running load and embed the jobs once:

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
node --test frontend/src/api.test.js
```

## Data credit

- Dataset: LinkedIn Job Postings (2023-2024) by Arsh Koneru, licensed under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- This app uses a sample of about 4,900 jobs. These are old postings and may no longer be open; the dataset itself is not included in this repository.
