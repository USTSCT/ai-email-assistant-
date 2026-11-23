# Mail Assistant (demo-first)

A local starter for the email assistant assignment. It runs without Gmail or an AI key: the inbox is seeded with fictional messages and draft generation uses a clearly labelled demo response. The site talks only to the backend; n8n and Gmail are later integration steps.

## Run locally

Requires Docker Desktop with Compose. The demo login is configured in the .env file; set APP_USERNAME and choose an APP_PASSWORD of at least 12 characters before startup.

~~~powershell
Copy-Item .env.example .env
docker compose up --build
~~~

Open http://localhost:8000 and sign in with the values from .env. API health check: http://localhost:8000/api/health.

To run without Docker, use Python 3.11+ and set APP_USERNAME and APP_PASSWORD in your shell before running python api/app.py; then open http://localhost:8000.

## Automated checks

From the project folder with Python 3.11+, run:

~~~powershell
python -m unittest discover -s tests -v
~~~

The standard-library suite checks password hashing, the unauthenticated API guard, repeatable demo seeding, session-token storage/revocation, and duplicate reply protection. It does not connect to Gmail, n8n, or an external AI provider.

## What is here

- api/app.py: standard-library HTTP API and SQLite persistence. Demo passwords are stored as PBKDF2 hashes, and an HttpOnly session cookie protects API data. Unique Gmail message IDs make imports idempotent; reply idempotency keys prevent duplicate local replies.
- web/: responsive inbox interface with search/filters, summary, thread view, editable demo draft, and explicit send action.
- scripts/seed.py: inserts 30 fictional messages and is safe to run repeatedly.
- tests/test_app.py: automated checks for security and data-integrity behavior.
- n8n/: reserved for exported workflows once the backend contract is in place.
- docker-compose.yml: one-container demo; PostgreSQL and n8n are later integration work.

## Architecture

~~~text
Browser --HTTP--> Python API --> SQLite
                       ^
                 future webhook
                       ^
                 n8n <--> Gmail / AI
~~~

The browser never calls n8n. The Compose port is bound to localhost. In this first milestone, “send” records a simulated reply; it does not contact a real mailbox. Authentication is a single local demo account, not production identity management. Do not enter real email data or expose this demo to the internet.

## Next milestones

1. Add a durable queue/outbox and real Gmail reply threading.
2. Add protected n8n webhook ingestion, incremental Gmail cursor, and exported workflows.
3. Replace demo draft generation with a validated AI provider and expand tests to cover live HTTP request flows.
4. Replace demo login with production-grade identity, CSRF protections, and account isolation before using real mailbox data.

The assignment requires measured sync and AI results. Report them only after integrations and repeatable measurements exist.
