# Mail Assistant (demo-first)

A local starter for the email assistant assignment. It runs without Gmail or an AI key: the inbox is seeded with fictional messages and draft generation uses a clearly labelled demo response. The site talks only to the backend; the n8n sample posts fictional data, while Gmail and AI remain later integration steps.

## Run locally

Requires Docker Desktop with Compose. The demo login is configured in `.env`; set `APP_USERNAME` and choose an `APP_PASSWORD` of at least 12 characters before startup. Set `N8N_ENCRYPTION_KEY` to a private random key of at least 32 characters. The example value is a placeholder and must be replaced.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open <http://localhost:8000> and sign in with the values from `.env`. Open n8n at <http://localhost:5678> and create its owner account on first use. API health check: <http://localhost:8000/api/health>.

To run without Docker, use Python 3.11+ and set `APP_USERNAME` and `APP_PASSWORD` in your shell before running `python api/app.py`; then open <http://localhost:8000>.

## Automated checks

With Python 3.11+ installed, run this from the project folder:

```powershell
python -m unittest discover -s tests -v
```

The thirteen standard-library checks cover password hashing, session protection, repeatable demo seeding, reply idempotency, draft/thread persistence, date-aware filtering, protected webhook access, idempotent batch import, and sync cursor state. They do not connect to Gmail or an external AI provider.

## What is here

- `api/app.py`: standard-library HTTP API and SQLite persistence. Passwords and session tokens are stored as hashes; an HttpOnly session cookie protects user routes. The internal sync routes use `X-Webhook-Secret`; unique Gmail message IDs prevent duplicate imports.
- SQLite stores emails, threads (through their Gmail thread ID), saved drafts, recorded replies, local users, sessions, sync cursors, and sync-run history.
- `web/`: responsive inbox interface served by the API. Search plus category, priority, status, sender, and date-range filters; a date-selectable daily summary; thread view; editable demo draft; and explicit send action.
- `scripts/seed.py`: inserts 30 fictional messages and is safe to run repeatedly.
- `n8n/demo-sync-batch.json`: a manual fictional batch test. `n8n/gmail-incremental-sync.json`: a 10-minute Gmail workflow draft that reads the API time cursor, fetches messages after it with n8n Gmail Get Many pagination, normalizes them, then commits the batch and next cursor together. Before activation, choose a Google API credential on the Gmail node and set the two `X-Webhook-Secret` placeholders. The first run searches the last 30 days; runs overlap by one minute and rely on Gmail-ID deduplication. It stops without advancing the cursor if one run finds more than 100 messages. No OAuth credential is included in exports.
- `docker-compose.yml`: local API and n8n services with separate persistent volumes; the API port is limited to localhost.

## Architecture

```text
Browser ──HTTP──> Python API ──> SQLite
                       ▲
             X-Webhook-Secret
                       ▲
                 n8n <──> Gmail / AI
```

The protected batch endpoint is `POST /api/internal/sync/batch` with JSON `{ "next_cursor": "...", "messages": [...] }`. Each message needs Gmail message/thread IDs, sender, subject, body, and timezone-aware `received_at`; classification fields are optional. It returns inserted and duplicate counts. The cursor advances only in the same database transaction as the accepted batch. `GET /api/internal/sync/status` uses the same secret header and returns the cursor and latest run. The user-facing `GET /api/sync/status` instead requires the normal login session.

The browser never calls n8n. The compose port is bound to localhost. In this first milestone, “send” records a simulated sent reply; it does not contact a real mailbox. Authentication is a single local demo account, not production identity management. Do not enter real email data or expose this demo to the internet.

## Next milestones

1. Add a durable queue/outbox and real Gmail reply threading.
2. **Done:** protected n8n batch ingestion, persistent cursor, run history, Compose service, and a sample workflow export. Next: create the test mailbox OAuth credential, verify the import in n8n, then refine the Gmail history cursor for production reliability.
3. Replace demo draft generation with a validated AI provider and expand automated tests to cover live HTTP request flows.
4. Replace demo login with production-grade identity, CSRF protections and account isolation before real mailbox data.

The assignment requires measured sync and AI results. Those should be reported only after the integrations and repeatable measurements exist.
