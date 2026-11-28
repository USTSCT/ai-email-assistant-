# Mail Assistant checkpoint — 28 November 2026

## Project location

`C:\Users\Dell\Documents\Codex\2026-11-23\l\work\mail-assistant`

The source folder is separate from the clean GitHub checkout at `C:\Users\Dell\Documents\Codex\2026-11-23\l\work\mail-assistant-github-clone`.

## Completed in the current repair

- Tightened API request size handling, stopped request URLs from logging search terms, and added SQLite indexes.
- Made reply outbox dispatch claim each queued send atomically; stale callbacks cannot undo a confirmed sent state.
- Improved AI classification prompt and n8n JSON parsing for customer offer questions and common provider response formats.
- Changed Gmail sync batching to groups of at most 100. The cursor is carried only by the last batch, so a failed partial run can replay safely.
- Added API reference and refreshed the exercise checklist, report, and README.
- Python unit suite: 19 passed. n8n workflow JSON exports parse.

## Waiting on Docker Desktop

Docker Engine previously could not be accessed by the repair session. The user later reported that Compose successfully rebuilt and started the app and local n8n containers. Hosted n8n also showed successful executions after its authorization fix. The latest local workflow exports still need importing and live verification. Check service status from PowerShell:

```powershell
cd "C:\Users\Dell\Documents\Codex\2026-11-23\l\work\mail-assistant"
docker compose up -d --build --force-recreate app n8n
docker compose ps
```

Then check the app at `http://localhost:8000` and local n8n at `http://localhost:5678`; import/review the updated JSON exports in `n8n/`. Do not send a real email during setup. No real email was sent in this work.

## Still open for the exercise

See [EXERCISE_CHECKLIST.md](EXERCISE_CHECKLIST.md). Main remaining checks are local n8n import/run, controlled 30-new-message sync, AI quota retry, Gmail callback/retry with an approved test message, and assignment/test of the Error Trigger. Invitations to `lilgar77` and `Holo795` have been sent and currently await acceptance.
