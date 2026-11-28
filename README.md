# Mail Assistant (demo-first)

A local demo for the email assistant assignment. It supports protected inbox access, idempotent Gmail batch import, optional validated AI classification and draft generation, and an approval-gated reply outbox. The site talks only to the backend; a real Gmail reply requires a configured n8n send workflow and Gmail authorization.

## Run locally

Requires Docker Desktop with Compose. The demo login is configured in `.env`; set `APP_USERNAME` and choose an `APP_PASSWORD` of at least 12 characters before startup. n8n creates and stores its encryption key in the persistent `n8n_data` volume. Keep that volume when restarting n8n so saved credentials remain readable.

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

The standard-library checks cover password hashing, session protection, repeatable demo seeding, reply idempotency, draft/thread persistence, date-aware filtering, protected webhook access, idempotent batch import, sync cursor state, AI output validation/fallback, and outbox callbacks. They do not connect to Gmail or an external AI provider.

## What is here

- `api/app.py`: standard-library HTTP API and SQLite persistence. Passwords and session tokens are stored as hashes; an HttpOnly session cookie protects user routes. The internal sync routes use `X-Webhook-Secret`; unique Gmail message IDs prevent duplicate imports.
- `API.md`: REST route reference, request shapes, auth requirements, and webhook cursor semantics.
- SQLite stores emails, threads (through their Gmail thread ID), saved drafts, recorded replies, local users, sessions, sync cursors, and sync-run history.
- `web/`: responsive inbox interface served by the API. Search plus category, priority, status, sender, and date-range filters; a date-selectable daily summary; thread view; editable demo draft; and explicit send action.
- `scripts/seed.py`: inserts 30 fictional messages and is safe to run repeatedly.
- `RAPPORT.md`: installation, architecture, data model, current measurements and remaining live integration steps.
- `EXERCISE_CHECKLIST.md`: status of the original exercise requirements, verified results, and remaining work.
- `n8n/demo-sync-batch.json`: a manual fictional batch test. `n8n/gmail-incremental-sync.json`: a 10-minute Gmail workflow that reads the saved time cursor, uses Gmail pagination, sends batches up to 100, and advances the cursor only on the final batch. `n8n/ai-classification.json` is the local classification workflow. `n8n/ai-classification-hosted.json` is an optional hosted variant. `n8n/gmail-send-reply.json` sends an API-approved reply to the original Gmail message and reports success/failure. `n8n/error-reporting.json` records sanitized workflow errors. No credentials are embedded in exports.
- `docker-compose.yml`: local API and n8n services with separate persistent volumes; the API port is limited to localhost.

## Architecture

```text
Browser ──HTTP──> Python API ──> SQLite
                       ▲
             X-Webhook-Secret
                       ▲
                 n8n <──> Gmail / AI
```

See [API.md](API.md) for endpoint details. Intermediate sync batches omit `next_cursor`; only the final batch includes it, so a partial run can be replayed safely without skipping messages.

The browser never calls n8n. The compose ports are bound to localhost. `POST /api/emails/{id}/classify` calls the local classification webhook by default; setting `N8N_CLASSIFY_WEBHOOK_URL` routes it to a hosted n8n webhook. The app sends this request outbound, so the local app does not need a public tunnel. Protect the hosted webhook with a dedicated `N8N_CLASSIFY_WEBHOOK_SECRET`. `POST /api/emails/{id}/draft` uses the configured AI provider when `AI_API_KEY` is set, otherwise it generates a demo template. Replies enter a persistent idempotent outbox and n8n reports delivery status. Configure and activate the send workflow before using real sends. Authentication is a single local demo account, not production identity management. Do not expose this demo to the internet.

## Current verification and remaining work

The latest recorded Python suite run passed 19 tests. A synthetic workflow check split 205 fake messages into batches of 100, 100, and 5, with the cursor only on the last batch. Historical n8n execution #65 handled 30 messages in 29.032 seconds, but the inbox count stayed at 55, so it did not establish that 30 new messages were imported. User-reported Compose output showed the app and local n8n containers running; the hosted n8n workflow also showed recent successful executions after its authorization fix. The latest local workflows still need to be imported and tested live. No real reply was sent. See [EXERCISE_CHECKLIST.md](EXERCISE_CHECKLIST.md) for remaining exercise items and [RAPPORT.md](RAPPORT.md) for measurement history.
