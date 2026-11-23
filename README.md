# Mail Assistant (demo-first)

A local starter for the email assistant assignment. It runs without Gmail or an AI key: the inbox is seeded with fictional messages and draft generation uses a clearly labelled demo response. The site talks only to the backend; n8n and Gmail are later integration steps.

## Run locally

Requires Docker Desktop with Compose. The demo login is configured in `.env`; set `APP_USERNAME` and choose an `APP_PASSWORD` of at least 12 characters before startup.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open <http://localhost:8000> and sign in with the values from `.env`. API health check: <http://localhost:8000/api/health>.

To run without Docker, use Python 3.11+ and set `APP_USERNAME` and `APP_PASSWORD` in your shell before running `python api/app.py`; then open <http://localhost:8000>.

## What is here

- `api/app.py`: standard-library HTTP API and SQLite persistence. The demo password is stored as a PBKDF2 hash, and an HttpOnly session cookie protects API data. Unique Gmail message IDs make imports idempotent; reply idempotency keys prevent duplicate local replies.
- `web/`: responsive inbox interface served by the API. Search/filter, summary, thread view, editable demo draft, and explicit send action.
- `scripts/seed.py`: inserts 30 fictional messages and is safe to run repeatedly.
- `n8n/`: reserved for exported workflows once the backend contract is in place.
- `docker-compose.yml`: one-container demo now; PostgreSQL and n8n can be added as integration work.

## Architecture

```text
Browser ──HTTP──> Python API ──> SQLite
                       ▲
                 future webhook
                       ▲
                 n8n <──> Gmail / AI
```

The browser never calls n8n. The compose port is bound to localhost. In this first milestone, “send” records a simulated sent reply; it does not contact a real mailbox. Authentication is a single local demo account, not production identity management. Do not enter real email data or expose this demo to the internet.

## Next milestones

1. Add a durable queue/outbox and real Gmail reply threading.
2. Add authenticated n8n webhook ingestion, incremental Gmail cursor and workflow exports.
3. Replace demo draft generation with a validated AI provider and add automated tests.
4. Replace demo login with production-grade identity, CSRF protections and account isolation before real mailbox data.

The assignment requires measured sync and AI results. Those should be reported only after the integrations and repeatable measurements exist.
