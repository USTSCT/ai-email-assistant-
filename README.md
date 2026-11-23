# Mail Assistant — demo-first starter

A local, fictional-data starter for the email assistant assignment. The first milestone demonstrates the inbox and backend flow without connecting Gmail or an AI provider. Replies are simulated and never leave the app.

## Start

Requires Docker Desktop with Compose. From the repository root:

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Open http://localhost:8000. The app seeds 30 fictional messages on first start. To run without Docker, use Python 3.11+ and run `python api/app.py`.

## Project map

- `api/app.py`: Python HTTP API and SQLite persistence.
- `web/`: responsive French inbox, search, filters, thread view, editable demo draft and simulated reply.
- `scripts/seed.py`: inserts 30 fictional messages; repeat runs do not duplicate them.
- `docker-compose.yml`: app container with a persistent SQLite volume.
- `.env.example`: placeholders for future service configuration.

The browser calls only the backend. The n8n workflows, authentication, Gmail connection and real AI drafting are future milestones. Do not use real mailbox content with this demo.

## Next steps

1. Add authentication and per-user access control.
2. Add backend-secured n8n webhook ingestion and incremental Gmail sync.
3. Add validated AI classification/drafting and a queued, threaded Gmail send workflow.
4. Add automated tests and workflow exports.

Measured sync and AI results should be documented after those integrations are implemented.
