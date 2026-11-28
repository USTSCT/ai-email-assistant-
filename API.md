# Mail Assistant API

Base URL for Compose: `http://localhost:8000`. Authenticated browser routes use the `mail_session` cookie set by login. Internal n8n routes require `X-Webhook-Secret` matching `N8N_WEBHOOK_SECRET`. Health is public. The application is a local exercise demo; do not expose it directly to the internet.

## Authentication

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/auth/login` | JSON `{ "username": "...", "password": "..." }`; returns username and sets the session cookie. |
| `GET` | `/api/auth/me` | Current signed-in demo user. |
| `POST` | `/api/auth/logout` | Revoke current session and clear cookie. |
| `GET` | `/api/health` | Public health check. |

## Inbox and user actions

All routes in this section except health require login.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/emails` | Inbox. Query parameters: `q`, `category`, `priority`, `status`, `sender`, `date_from`, `date_to`, `tz_offset`, `page`, `limit` (max 50). |
| `GET` | `/api/threads/{thread_id}` | Messages, drafts and recorded replies in a Gmail thread. |
| `GET` | `/api/summary?date=YYYY-MM-DD&tz_offset=minutes` | Daily counts and up to five priority items with reasons. |
| `GET` | `/api/sync/status` | Current cursor and latest sync run. |
| `GET` | `/api/replies/{reply_id}` | Delivery/outbox status. |
| `POST` | `/api/emails/{id}/classify` | Ask configured local n8n to classify a message. |
| `POST` | `/api/emails/{id}/draft` | JSON `{ "tone": "formal|neutral|short", "body": "optional edited draft" }`; an empty body requests generation. Saves draft only. |
| `POST` | `/api/emails/{id}/reply` | JSON `{ "body": "approved text" }` and `Idempotency-Key` header. Queues delivery; it does not mean Gmail has accepted the message yet. |
| `POST` | `/api/replies/{reply_id}/retry` | Retry a confirmed failed delivery; ambiguous sends remain blocked to avoid duplicates. |

## Internal n8n callbacks

Every route below requires `X-Webhook-Secret`. Keep the value in environment variables / n8n configuration, never in a workflow export.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/internal/sync/status` | Read the saved cursor before a scheduled Gmail sync. |
| `GET` | `/api/internal/sync/metrics` | Read recent sync-run counts. |
| `POST` | `/api/internal/sync/batch` | Import up to 100 normalized messages. Each needs `gmail_message_id`, `thread_id`, `sender`, `subject`, `body`, and timezone-aware `received_at`. `next_cursor` is optional: omit it for intermediate batches; include it only in the final successful batch. The transaction deduplicates Gmail IDs and advances the cursor only when supplied. |
| `POST` | `/api/internal/replies/status` | Record Gmail send result for a reply. |
| `POST` | `/api/internal/workflow-error` | Store a sanitized n8n workflow failure. Do not send message bodies or provider secrets here. |

See [n8n workflow exports](n8n/) for node configurations. They contain no credentials and must be imported/configured in local n8n before they are live.
