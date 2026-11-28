# Mail Assistant exercise checklist

This is the original Mail Assistant project. Status reflects the source code, recorded checks, and user-reported live checks as of 28 November 2026. A successful hosted execution does not verify the local workflow exports or Gmail send path.

**Legend:** ✅ implemented and locally checked; 🟡 implemented or prepared, but a live integration check remains; ⬜ outstanding.

## Web interface

- ✅ Responsive inbox, search and combined filters, date range, pagination, conversation thread, daily summary with top priorities and reasons.
- ✅ Editable saved AI/demo drafts with formal, neutral, and short tones; the user has a separate explicit send action.
- ✅ Login gate, hashed password storage, hashed session tokens, HTTP-only session cookie.
- 🟡 Reply status and retry UI connect to a persistent outbox. Actual Gmail delivery has not been tested in this session.

## Backend and data

- ✅ Python API and SQLite persistence for messages, threads, drafts, replies, accounts, sessions, sync runs/cursor, and send outbox.
- ✅ Search/filter/pagination, thread, summary, draft, classify, reply, sync, authentication and delivery-status endpoints; see [API.md](API.md).
- ✅ Webhook endpoints validate a shared secret using constant-time comparison. Gmail IDs and reply idempotency keys are unique.
- ✅ Input size limit, SQL parameters, no request URL/query logging, AI schema validation and an atomic outbox claim were added.
- ✅ Automated suite covers API and data behaviors; latest recorded run: 19 passed.
- 🟡 Security review for any internet-facing or real-mail deployment remains; this sample identity/session design is a local demo, not production authorization/CSRF protection.

## n8n workflows and Gmail

- ✅ Compose definitions and workflow JSON exports exist for scheduled Gmail sync, AI classification, approved Gmail reply, and sanitized error reporting.
- ✅ Sync export runs every 10 minutes, reads the persisted time cursor, requests Gmail Get Many with pagination, and divides results into batches of 100. Intermediate batches do not move the cursor; only the final batch does. Replayed imports are idempotent.
- ✅ Historical local n8n sync run #65 processed 30 items in 29.032 seconds. The inbox remained at 55 messages, so it did not prove 30 new messages were imported.
- 🟡 A previous Gmail preview fetched 30 messages in 1.956 seconds. A controlled run that imports 30 new messages and records the result is still outstanding.
- 🟡 Local AI workflow export validates a closed category schema and retries invalid output before returning a review fallback. The provider-specific 30/30 schema measurement was recorded earlier on fictional data; 429 behavior and the current local workflow need a live recheck.
- 🟡 An earlier hosted n8n classification test returned a semantically weak “autre” for a customer offer question. The prompt/parser export was corrected. The hosted workflow then showed four successful recent executions after the authorization fix; the latest visible run completed in 712 ms. This is a successful workflow run, but it does not yet establish classification quality or the latest local export's behavior.
- 🟡 The local Gmail reply workflow was previously published with a Gmail credential, but no email was sent and its callback/retry path has not been verified end to end.
- 🟡 Error Trigger export reports a sanitized message; assigning it to each relevant local workflow and exercising it remain outstanding.
- ⬜ Change incremental sync from a time cursor to Gmail `historyId` with a full-resync path when Gmail expires the history cursor.

## Submission and next steps

- ✅ Source, Compose file, `.env.example`, fictional 30-message seeder, workflow exports, tests, report and API docs are present.
- 🟡 User reported Docker Compose successfully rebuilt/recreated the app and n8n containers; `docker compose ps` showed both running on `127.0.0.1:8000` and `127.0.0.1:5678`. The latest workflow JSON exports still need to be imported and run in local n8n, and the app needs a local health/UI check.
- ⬜ Configure/verify local Gmail and AI credentials in n8n using a test mailbox and fictional seed data first. Do not paste credentials into chat or commit them.
- ⬜ Verify the 30-new-message sync measurement, AI 429 handling, callback and safe retry behavior, then assign/test the Error Trigger.
- 🟡 GitHub collaborator invitations were sent to `lilgar77` and `Holo795`; the repository page currently shows both as pending acceptance. The exercise access step is complete once both accept.
- ⬜ Review the exact recipient and message before any real Gmail send. No real email has been sent as part of these checks.

## Verification state

The latest recorded Python suite run passed 19 tests, and workflow JSON exports parsed successfully. User-reported Compose output showed both containers started. The hosted n8n page showed recent successful workflow executions; local n8n import and current local end-to-end behavior remain unverified. Environment secrets were not printed or committed.
