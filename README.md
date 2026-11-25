# Mail Assistant (demo-first)

A local demo for the email assistant assignment. It supports protected inbox access, idempotent Gmail batch import, optional validated AI classification and draft generation, and a clearly labelled local reply simulation. The site talks only to the backend; real Gmail replies still require an n8n send workflow and Gmail authorization.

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
- SQLite stores emails, threads (through their Gmail thread ID), saved drafts, recorded replies, local users, sessions, sync cursors, and sync-run history.
- `web/`: responsive inbox interface served by the API. Search plus category, priority, status, sender, and date-range filters; a date-selectable daily summary; thread view; editable demo draft; and explicit send action.
- `scripts/seed.py`: inserts 30 fictional messages and is safe to run repeatedly.
- `RAPPORT.md`: installation, architecture, data model, current measurements and remaining live integration steps.
- `n8n/demo-sync-batch.json`: a manual fictional batch test. `n8n/gmail-incremental-sync.json`: a 10-minute Gmail workflow draft that reads the API time cursor, fetches messages after it with n8n Gmail Get Many pagination, normalizes them, then commits the batch and next cursor together. `n8n/ai-classification.json` classifies on API request with schema validation, one invalid-output retry, and a review fallback. `n8n/gmail-send-reply.json` sends an API-approved reply to the original Gmail message and reports success/failure. `n8n/error-reporting.json` records sanitized workflow errors. Import these exports, select the Google credential, and activate the three webhook/error workflows as described in `RAPPORT.md`. No credentials are embedded in exports.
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

The browser never calls n8n. The compose ports are bound to localhost. `POST /api/emails/{id}/classify` calls the classification webhook; `POST /api/emails/{id}/draft` uses the configured AI provider when `AI_API_KEY` is set, otherwise it generates a demo template. Replies enter a persistent idempotent outbox and n8n reports delivery status. Configure and activate the send workflow before using real sends. Authentication is a single local demo account, not production identity management. Do not expose this demo to the internet.

## Next milestones

1. **Set up, live Gmail delivery unverified:** durable outbox, idempotency key, n8n Gmail reply webhook, delivery callback, and retry UI are implemented. `Email Assistant - approved Gmail reply` is imported and published in local n8n with the Gmail credential selected. A local demo draft was generated for a fictional `camille@example.test` message and saved; no Gmail reply was sent. Review a real reply before approving any send.
2. **Sync workflow verified with 30 items:** protected n8n batch ingestion, persistent cursor, run history and Compose service are present. Repeat Gmail syncs have succeeded with zero new imports and zero duplicates. n8n execution #65 ran the full workflow successfully in 29.032 seconds with 30 Gmail items, including normalization, commit and classification. The app inbox still showed 55 messages afterward, so this did not verify 30 new imports. A separate bounded preview fetched 30 items in 1.956 seconds without commit. `Email Assistant - workflow error reporting` is imported and published; it still needs to be assigned as the error handler in workflow settings.
3. **AI setup remains:** configurable AI classification and draft generation are implemented with schema validation and bounded 429 retry behavior. `AI_API_KEY` is currently blank in the local `.env`; configure a provider key and measure first-pass accuracy on the 30-message sample. The demo draft used a local template, not an AI provider.
4. Replace demo login with production-grade identity, CSRF protections and account isolation before real mailbox data.

The repeat-sync and duplicate-handling results are measured and documented in `RAPPORT.md`. A full run handled 30 Gmail items, but a fetch of 30 new messages and AI first-pass accuracy remain unmeasured; accuracy requires configuring `AI_API_KEY` and running the classification workflow on the 30-message sample.
