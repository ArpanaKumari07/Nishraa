# Job Match (working name)

Finds jobs that fit a person, and shows proof of their skill from their own code.

## Start (Windows PowerShell)

Needs Python 3.11+ and Docker Desktop (open and running).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
docker compose up -d
```

Put your LLM key in `.env`, then:

```powershell
.venv\Scripts\python check_db.py
.venv\Scripts\python first_call.py
```

On Mac or Linux, use `.venv/bin/python` and `cp`.
