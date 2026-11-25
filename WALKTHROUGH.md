# Email Assistant: Hands-On Walkthrough

This guide takes you from the current GitHub starter to a working local demo, then lays out the next implementation steps in a sensible order. The interface labels are in French; the instructions and explanations are in English.

## 1. What you have so far

The private repository is [USTSCT/ai-email-assistant-](https://github.com/USTSCT/ai-email-assistant-). It currently contains:

- A small Python API with SQLite storage.
- A responsive inbox with search, category/status/priority/sender/date filters, a date-selectable daily summary, a thread panel, and a demo draft.
- A script that seeds 30 fictional messages.
- Login for one local demo account. The password is stored as a PBKDF2 hash and API data requires a session cookie.
- Saved editable drafts per email, and conversation history displays previously recorded replies.
- Thirteen automated checks for authentication, idempotency, seed data, saved drafts, thread history, date-aware filters, and protected sync ingestion.
- Docker Compose starts the API and n8n with persistent storage. The example environment file includes the shared webhook secret and n8n encryption key placeholders.


The app has a configurable AI classification/draft provider path, but it uses demo templates until an AI key is configured. “Send” still records a simulated reply; it does not send mail. The local Gmail workflow imported two test messages; later scheduled runs succeeded with zero imports and zero duplicates. A 30-ID duplicate batch was processed by the backend in 3.607 ms (2.112 seconds end-to-end local call), with the saved cursor value unchanged. This measures duplicate handling, not fetching 30 Gmail messages.

## 2. Get a copy of the repository

The easiest route is to open the repository, choose **Code → Download ZIP**, then extract the ZIP somewhere easy to find. Open the extracted folder in VS Code or File Explorer. You should see `docker-compose.yml` in that folder.

If Git is already set up on your computer, you can instead clone it from PowerShell:

```powershell
git clone https://github.com/USTSCT/ai-email-assistant-.git
cd ai-email-assistant-
```

Because the repository is private, Git may ask you to authenticate before cloning.

## 3. Configure the local demo login

Install and open Docker Desktop, then wait until it says the engine is running. In PowerShell, move into the folder that contains `docker-compose.yml`. For example:

```powershell
cd C:\path\to\ai-email-assistant-
```

Create your private local settings file:

```powershell
Copy-Item .env.example .env
notepad .env
```

Set `APP_USERNAME` and `APP_PASSWORD` (at least 12 characters). Replace `N8N_WEBHOOK_SECRET` with a private random value; do not commit `.env`. n8n creates its own encryption key in the persistent `n8n_data` volume. Keep that volume so n8n can decrypt saved credentials after restarts.

Set these before the first start. The app creates its demo account from these settings when it first initializes the database.

## 4. Start the app

In the same PowerShell window:

```powershell
docker compose up --build
```

The first run downloads the API and n8n images; it can take a little while. When the log stops scrolling, open [http://localhost:8000](http://localhost:8000) in a browser. Sign in with the username and password from `.env`.

The API health endpoint is [http://localhost:8000/api/health](http://localhost:8000/api/health). Open [http://localhost:5678](http://localhost:5678) and create an n8n owner account on first use. Inbox data remains behind login.

If port 8000 is already in use, change `APP_PORT=8000` to `APP_PORT=8010` in `.env`, restart Compose, and open `http://localhost:8010`.

## 4a. Run the automated checks

If Python 3.11+ is installed locally, open a second PowerShell window, move into the project folder, and run:

```powershell
python -m unittest discover -s tests -v
```

The current thirteen checks verify password hashing, session protection, repeatable seeding, reply idempotency, draft persistence, thread history, sender/date filters, local-time summaries, protected webhook rejection, duplicate batch handling, cursor progression, and invalid batch rejection. They use local database/helper checks and do not call Gmail.

## 5. Try the demo and notice what each part does

1. The inbox should show fictional messages. Their names and addresses use `.test` domains.
2. Search for a word such as `facture`; the browser sends the search term to the API, and the API filters the SQLite rows.
3. Combine sender (partial name or address), date start/end, category, status, and priority filters. Date boundaries follow your computer’s local timezone; then move between pages.
4. Change **Date du résumé** to inspect that calendar day’s message count, pending count, and priority reasons.
5. Open a row to view its message details.
6. Choose a tone and select **Proposer avec l’IA**. The result is a canned example generated by the API, not a real AI call. It is saved as a draft. Edit it, then select **Enregistrer le brouillon** to keep your changes. Close and reopen the conversation to see that the draft returns.
7. Select **Envoyer la réponse**. The app records a simulated reply, removes the active draft, and changes the message status. The reply appears in the conversation history; no external email is sent. If a request fails, retrying unchanged text reuses its idempotency key in the current browser session.
8. Select the logout arrow in the lower left. The API session ends, and inbox API requests require signing in again.

Useful French labels:

| Interface label | Meaning |
|---|---|
| Boîte de réception | Inbox |
| À traiter | Needs attention |
| Brouillon prêt | Draft ready |
| Répondu | Replied |
| Proposer avec l’IA | Suggest a draft (currently a template) |
| Envoyer la réponse | Send the reply (currently a local simulation) |

## 6. Stop and restart it

To stop the foreground app, go to the PowerShell window running Compose and press **Ctrl+C**. Start it again with:

```powershell
docker compose up
```

The SQLite database lives in a named Docker volume, so the fictional messages and simulated replies remain after a normal stop. `docker compose down -v` deletes that volume and its local data; use it only when you intentionally want to reset the demo from scratch.

## 7. What to build next

Work in small stages. At the end of each stage, you should be able to explain what changed and show a concrete result.

### Stage A — Run and understand the starter

- Start it using the steps above.
- Note anything confusing or broken in the UI.
- Trace one action: browser button → `fetch('/api/...')` in `web/app.js` → route in `api/app.py` → SQLite query.

**Done when:** you can sign in, filter messages, open a message, generate the demo draft, and explain why the reply is simulated.

### Stage B — Make the core flows dependable (core demo complete)

- **Done:** add standard-library automated checks for password handling, the unauthorized access guard, repeatable message seeding, session storage/revocation, duplicate reply protection, saved-draft updates, and thread history. Run them with `python -m unittest discover -s tests -v`.
- **Done:** drafts persist and update per email, and saved replies show in the thread history.
- Still to do: add live HTTP-level login and endpoint tests when the environment allows localhost test sockets.
- **Done:** sender and date-range filters compose with the other filters; the daily summary uses the selected date and timezone, and priority items show their action reason.
- Add retryable sending states when the real n8n/Gmail sender is connected; the current local retry key works for unchanged text in the same browser session.

**Done when:** repeated requests do not create duplicate messages or replies, and a user without a session cannot retrieve inbox data. Saved drafts and replies persist locally; date-aware summary and sender/date filtering work. Real send states still depend on the later Gmail integration.

### Stage C — Add the n8n ↔ backend boundary (done)

- **Done:** the API accepts message batches at `POST /api/internal/sync/batch` only with `X-Webhook-Secret`.
- **Done:** unique Gmail message IDs make repeated imports safe; response includes imported and duplicate counts.
- **Done:** cursor update and message batch commit together, with a persistent sync-run record. `GET /api/internal/sync/status` exposes the cursor to n8n using the same secret.
- **Done:** Compose includes n8n and `n8n/demo-sync-batch.json` posts a fictional message. Import it, replace the header placeholder with the `.env` webhook secret, execute, then execute again to see one import and one duplicate.

**Done:** repeated imports leave one message row; `/api/internal/sync/status` reports the cursor and latest run. The Gmail test imported two messages and a repeat check later produced zero imports and zero duplicates. A fresh status check reports another successful sync with zero imports and zero duplicates. The n8n list shows one published workflow named AI classification, so reconcile that label/list with the backend sync activity before calling the workflow setup fully verified.

### Stage D — Connect Gmail incremental sync (first live import done; verification remains)

- **Prepared:** `n8n/gmail-incremental-sync.json` runs every ten minutes, reads the backend cursor, uses Gmail Get Many with Return All, normalizes message ID/thread ID/sender/subject/body/date, and posts the next cursor with the batch.
- A local Gmail OAuth credential was connected and a live test run imported two messages. Keep the client ID and secret in n8n’s credential settings; never put them in the repo or exported JSON.
- Import the workflow and set the shared-secret header placeholders. The bootstrap scans the last 30 days; later scans overlap the saved time by one minute, while the unique Gmail ID prevents duplicate rows.
- The API accepts at most 100 messages per batch. The workflow deliberately fails without advancing the cursor if a run exceeds that bound; test smaller date windows before scheduling it.
- A historical first run imported two messages; subsequent scheduled runs then succeeded with zero imports and zero duplicates, and the inbox count remained 55. A fresh idle API sync run also succeeded with zero imports and zero duplicates in 6.557 ms. This does not measure fetching 30 messages. The n8n overview shows a published workflow named AI classification; reconcile its label and configuration with the backend sync activity.
- A bounded Gmail-node preview (historical filter, limit 30) returned exactly 30 messages in 1.956 seconds on November 25. It stopped at the Gmail node and did not commit a batch or advance the cursor.
- n8n execution #65 then ran the full sync workflow successfully in 29.032 seconds with 30 Gmail items; normalization, commit and classification steps ran. The inbox still showed 55 messages afterward, so this verifies the 30-item workflow path, not 30 new imports.
- A fresh backend idempotency measurement submitted the 30 existing demo IDs: 0 imports, 30 duplicates, 6.714 ms server processing (2.146 seconds end-to-end local call), cursor value unchanged. This measures duplicate batch handling, not a 30-message Gmail fetch.

**Done when:** the authorized test mailbox syncs successfully twice and message count remains stable on the second run. This is verified. The full sync workflow also completed successfully with 30 Gmail items in 29.032 seconds. It did not add 30 new messages; the app inbox remained at 55. Pagination/backfill boundaries remain unmeasured. The remaining technical improvement is replacing the time-based Gmail search cursor with Gmail `historyId` plus a full-sync recovery path when an old cursor expires.

### Stage E — Add classification and draft generation with AI (implementation present; provider result remains unmeasured)

- Put the AI provider key in `.env`, never in code or exported workflow JSON. Defaults target the Groq-compatible API; set `AI_API_BASE_URL` and `AI_MODEL` for another compatible provider.
- Ask for strict JSON with a closed category list, priority 1–3, a one-sentence summary, and an expected action.
- Validate the response on the backend. Retry one invalid response, then mark it “to review” and use category `other`.
- Add batch limits, pauses, and handling for HTTP 429 quota responses.
- Generate editable drafts by requested tone. Keep the explicit user approval before any send.
- The local `.env` currently has an empty `AI_API_KEY`. The n8n overview shows one published workflow named `Email Assistant - AI classification`, 34 production executions and one failure; these counts do not establish first-pass classification accuracy on the 30-message sample.

**Done when:** configure the key, run classification on all 30 demo messages, record first-pass validity, and confirm invalid output remains marked for review. API validation, one invalid-output retry and `autre` / `À vérifier` fallback are implemented; no provider-backed measurement has been recorded yet.

### Stage F — Add real sending last (outbox and workflows implemented; live verification remains)

- **Implemented:** API records the approved reply in a persistent outbox with an idempotency key before calling n8n.
- **Implemented:** n8n uses Gmail's message Reply operation for the original Gmail message, which keeps it in the original conversation.
- **Implemented:** success/failure callbacks update the backend and the UI displays status with a retry button only after a confirmed failure.
- The workflow `Email Assistant - approved Gmail reply` has been imported and published in local n8n with the Gmail account credential selected. A local demo draft was generated for a fictional message from `camille@example.test`; it was saved without sending. This does not verify the n8n Gmail delivery step. Any real reply must be reviewed and approved before sending. Ambiguous timeouts remain blocked from retry to avoid a duplicate.

**Done when:** the message appears in the original test Gmail conversation once, after the user explicitly approved the edited draft.

### Stage G — Finish the deliverables

- Add n8n JSON exports with credential references removed.
- Expand Compose to include the final database and n8n services.
- Write installation steps, architecture diagram, schema, technical choices, measured results, limitations, and improvements in the report.
- Revisit the collaborator invitations only if the assignment requires them and you want those accounts to access the private repo.

## 8. Mini glossary

- **API:** the backend’s request/response interface. The browser calls it; the browser must not call n8n directly.
- **Idempotency:** repeating the same operation has the same effect as doing it once. A unique message ID or reply key is how the app recognizes repeats.
- **Cursor:** a saved position in the mailbox history. It lets the next sync ask only for newer mail.
- **Webhook:** an HTTP request one service sends to another when an event occurs. Here, n8n sends messages to the backend using a shared secret header.
- **Outbox:** a database record that tracks a pending send. It helps the backend recover safely if n8n or Gmail temporarily fails.

## Current limits

This is a learning demo, not a production mail system. It has one local account and SQLite. The Gmail sync repeat check passed: later runs had zero new imports and zero duplicates. A full workflow run completed with 30 Gmail items in 29.032 seconds, but the inbox stayed at 55 messages, so this was not 30 new imports. The Gmail reply workflow is published; a local draft for a fictional message was saved, but the actual n8n Gmail delivery step has not been verified and no real reply was sent. The error-reporting workflow is published but still needs to be assigned as the error handler in n8n workflow settings. The app generated a demo draft because no AI provider key is configured; no email was sent. Keep it on localhost and use only fictional data until these steps and account hardening are complete.
