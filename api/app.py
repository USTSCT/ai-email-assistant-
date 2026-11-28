"""Small demo API. Standard library only; no external mail is sent."""
import json
import os
import hashlib
import hmac
import secrets
import sqlite3
import time
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = os.environ.get("DATABASE_PATH", str(ROOT / "mail-assistant.sqlite3"))
PASSWORD_ROUNDS = 310_000
SESSION_HOURS = 8
MAX_REQUEST_BYTES = 100_000

def db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript("""
      CREATE TABLE IF NOT EXISTS emails (
        id INTEGER PRIMARY KEY, gmail_message_id TEXT NOT NULL UNIQUE, thread_id TEXT NOT NULL,
        sender TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, received_at TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'autre', priority INTEGER NOT NULL DEFAULT 2,
        summary TEXT NOT NULL DEFAULT '', action TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'to_process'
      );
      CREATE TABLE IF NOT EXISTS replies (
        id INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, email_id INTEGER NOT NULL REFERENCES emails(id),
        body TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'sent', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
      );
      CREATE TABLE IF NOT EXISTS drafts (
        id INTEGER PRIMARY KEY, email_id INTEGER NOT NULL UNIQUE REFERENCES emails(id) ON DELETE CASCADE,
        body TEXT NOT NULL, tone TEXT NOT NULL DEFAULT 'neutral',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
      );
      CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_salt BLOB NOT NULL, password_hash BLOB NOT NULL
      );
      CREATE TABLE IF NOT EXISTS auth_sessions (
        token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL
      );
      CREATE INDEX IF NOT EXISTS idx_emails_received_at ON emails(received_at DESC);
      CREATE INDEX IF NOT EXISTS idx_emails_thread_id ON emails(thread_id, received_at);
      CREATE INDEX IF NOT EXISTS idx_emails_status_priority ON emails(status, priority, received_at DESC);
      CREATE INDEX IF NOT EXISTS idx_sessions_expiry ON auth_sessions(expires_at);
      CREATE TABLE IF NOT EXISTS sync_runs (
        id INTEGER PRIMARY KEY, status TEXT NOT NULL, started_at TEXT NOT NULL, completed_at TEXT,
        imported INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0,
        cursor TEXT, error TEXT
      );
      CREATE TABLE IF NOT EXISTS sync_state (
        id INTEGER PRIMARY KEY CHECK(id=1), cursor TEXT, updated_at TEXT NOT NULL
      );
      CREATE TABLE IF NOT EXISTS replies_outbox (
        id INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
        email_id INTEGER NOT NULL REFERENCES emails(id), body TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
        provider_message_id TEXT, last_error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
      );
    """)
    # Migrate databases created by earlier versions without discarding user data.
    columns = {row[1] for row in con.execute("PRAGMA table_info(emails)")}
    if "recipient" not in columns:
        con.execute("ALTER TABLE emails ADD COLUMN recipient TEXT NOT NULL DEFAULT ''")
    return con

AI_CATEGORIES = ("client", "facture", "rendez-vous", "newsletter", "spam probable", "autre")

def validate_ai_result(value):
    """Validate the strict classification schema before it reaches the database."""
    if not isinstance(value, dict):
        raise ValueError("AI result must be a JSON object")
    category = value.get("category")
    priority = value.get("priority")
    summary = value.get("summary")
    action = value.get("action")
    if category not in AI_CATEGORIES:
        raise ValueError("AI result has an unsupported category")
    if isinstance(priority, bool) or priority not in (1, 2, 3):
        raise ValueError("AI priority must be 1, 2, or 3")
    if not isinstance(summary, str) or not summary.strip() or len(summary) > 500:
        raise ValueError("AI summary must be a short non-empty sentence")
    if not isinstance(action, str) or not action.strip() or len(action) > 500:
        raise ValueError("AI action must be a short non-empty string")
    return {"category": category, "priority": priority, "summary": summary.strip(), "action": action.strip()}

def ai_json(prompt, system, max_tokens=350):
    """Call an OpenAI-compatible chat endpoint. Secrets stay in environment variables."""
    api_key = os.environ.get("AI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("AI_API_KEY is not configured")
    base = os.environ.get("AI_API_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/")
    model = os.environ.get("AI_MODEL", "openai/gpt-oss-20b")
    payload = {"model": model, "temperature": 0.1, "max_tokens": max_tokens,
               "response_format": {"type": "json_object"},
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]}
    request = urllib.request.Request(base + "/chat/completions", data=json.dumps(payload).encode(),
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"}, method="POST")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=45) as response:
                result = json.loads(response.read())
            break
        except urllib.error.HTTPError as error:
            if error.code != 429 or attempt == 2:
                raise
            try: delay = min(30, max(1, int(error.headers.get("Retry-After", "2"))))
            except (TypeError, ValueError): delay = 2
            time.sleep(delay)
    content = result["choices"][0]["message"]["content"]
    return json.loads(content)

def classify_email(email):
    prompt = json.dumps({"sender": email["sender"], "subject": email["subject"], "body": email["body"][:8000]}, ensure_ascii=False)
    system = ("Classify this email. Use 'client' for current or prospective customer questions, including questions about an offer, product, service, quote, or sales inquiry. "
              "Use 'facture' for billing and payment, 'rendez-vous' for scheduling, 'newsletter' for subscriptions, 'spam probable' for unsolicited spam, and 'autre' only when none of those fit. "
              "Return only JSON with category (one of: " + ", ".join(AI_CATEGORIES) +
              "), priority (integer 1-3 where 1 is highest), summary (one sentence), action (expected action).")
    last_error = None
    for attempt in range(2):
        try:
            return validate_ai_result(ai_json(prompt, system))
        except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(0.5)
    # Never present invalid model output as a confident classification.
    return {"category": "autre", "priority": 2, "summary": "Classification automatique à vérifier.",
            "action": "À vérifier", "needs_review": True, "error": str(last_error)}

def make_ai_draft(email, tone):
    tone_names = {"formal": "formal", "neutral": "neutral", "short": "brief"}
    result = ai_json(json.dumps({"sender": email["sender"], "subject": email["subject"], "body": email["body"][:8000], "tone": tone_names[tone]}, ensure_ascii=False),
        "Write a reply draft in the same language as the email. Return JSON only: {\"draft\": string}. Never claim an action was completed unless the email says so. The user must review and send it.", max_tokens=500)
    draft = result.get("draft") if isinstance(result, dict) else None
    if not isinstance(draft, str) or not draft.strip() or len(draft) > 20000:
        raise ValueError("AI returned an invalid draft")
    return draft.strip()

def ingest_batch(data):
    """Persist one validated Gmail batch and advance its cursor atomically."""
    messages = data.get("messages")
    next_cursor = data.get("next_cursor")
    if not isinstance(messages, list) or len(messages) > 100:
        raise ValueError("messages must be a list of at most 100 items")
    if next_cursor is not None and (not isinstance(next_cursor, (str, int)) or not str(next_cursor).strip()):
        raise ValueError("next_cursor must be a non-empty string or integer")
    required = ("gmail_message_id", "thread_id", "sender", "subject", "body", "received_at")
    normalized = []
    for index, message in enumerate(messages):
        if not isinstance(message, dict) or any(not str(message.get(key, "")).strip() for key in required):
            raise ValueError(f"message {index} is missing a required field")
        try:
            received = datetime.fromisoformat(str(message["received_at"]).replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(f"message {index} has an invalid received_at timestamp")
        if received.tzinfo is None:
            raise ValueError(f"message {index} received_at must include a timezone")
        category = str(message.get("category", "autre"))
        if category not in ("client", "facture", "rendez-vous", "newsletter", "spam probable", "autre"):
            raise ValueError(f"message {index} has an unsupported category")
        try: priority = int(message.get("priority", 2))
        except (TypeError, ValueError): raise ValueError(f"message {index} priority must be 1, 2, or 3")
        if priority not in (1, 2, 3): raise ValueError(f"message {index} priority must be 1, 2, or 3")
        normalized.append((str(message["gmail_message_id"]), str(message["thread_id"]),
            str(message["sender"]), str(message["subject"]), str(message["body"]),
            received.astimezone(timezone.utc).isoformat(), category, priority,
            str(message.get("summary", "")), str(message.get("action", ""))))

    now = datetime.now(timezone.utc).isoformat()
    con = db()
    try:
        cur = con.execute("INSERT INTO sync_runs(status,started_at,cursor) VALUES('running',?,?)", (now, str(next_cursor) if next_cursor is not None else None))
        run_id = cur.lastrowid
        imported = duplicates = 0
        for row in normalized:
            cur = con.execute("""INSERT OR IGNORE INTO emails
              (gmail_message_id,thread_id,sender,subject,body,received_at,category,priority,summary,action)
              VALUES(?,?,?,?,?,?,?,?,?,?)""", row)
            if cur.rowcount: imported += 1
            else: duplicates += 1
        if next_cursor is not None:
            con.execute("INSERT INTO sync_state(id,cursor,updated_at) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET cursor=excluded.cursor,updated_at=excluded.updated_at", (str(next_cursor), now))
        con.execute("UPDATE sync_runs SET status='succeeded',completed_at=?,imported=?,duplicates=? WHERE id=?", (datetime.now(timezone.utc).isoformat(), imported, duplicates, run_id))
        con.commit()
        return {"run_id": run_id, "status": "succeeded", "imported": imported, "duplicates": duplicates, "cursor_advanced": next_cursor is not None, "cursor": str(next_cursor) if next_cursor is not None else None}
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

def record_sync_failure(message):
    con = db()
    now = datetime.now(timezone.utc).isoformat()
    con.execute("INSERT INTO sync_runs(status,started_at,completed_at,error) VALUES('failed',?,?,?)", (now, now, message[:300]))
    con.commit(); con.close()

def sync_status():
    con = db()
    state = con.execute("SELECT cursor,updated_at FROM sync_state WHERE id=1").fetchone()
    run = con.execute("SELECT id,status,started_at,completed_at,imported,duplicates,cursor,error FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()
    con.close()
    return {"cursor": state["cursor"] if state else None, "cursor_updated_at": state["updated_at"] if state else None,
            "last_run": dict(run) if run else None}

def save_draft(email_id, body, tone="neutral"):
    con = db()
    email = con.execute("SELECT id,status FROM emails WHERE id=?", (email_id,)).fetchone()
    if email is None:
        con.close()
        return None
    con.execute("""INSERT INTO drafts(email_id,body,tone) VALUES(?,?,?)
      ON CONFLICT(email_id) DO UPDATE SET body=excluded.body,tone=excluded.tone,updated_at=CURRENT_TIMESTAMP""",
      (email_id, body, tone))
    if email["status"] != "replied":
        con.execute("UPDATE emails SET status='draft_ready' WHERE id=?", (email_id,))
    con.commit()
    saved = con.execute("SELECT * FROM drafts WHERE email_id=?", (email_id,)).fetchone()
    con.close()
    return dict(saved)

def load_thread(thread_id):
    con = db()
    messages = con.execute("SELECT * FROM emails WHERE thread_id=? ORDER BY received_at", (thread_id,)).fetchall()
    drafts = con.execute("""SELECT drafts.* FROM drafts JOIN emails ON emails.id=drafts.email_id
      WHERE emails.thread_id=? ORDER BY drafts.updated_at""", (thread_id,)).fetchall()
    replies = con.execute("""SELECT replies.* FROM replies JOIN emails ON emails.id=replies.email_id
      WHERE emails.thread_id=? ORDER BY replies.created_at,replies.id""", (thread_id,)).fetchall()
    con.close()
    return {"messages": [dict(row) for row in messages], "drafts": [dict(row) for row in drafts],
            "replies": [dict(row) for row in replies]}

def selected_day_bounds(day_text, utc_offset_minutes=0):
    """Return UTC ISO bounds for a calendar date in the browser's local timezone."""
    try:
        day = datetime.strptime(day_text, "%Y-%m-%d").date()
        offset = int(utc_offset_minutes)
    except (TypeError, ValueError):
        raise ValueError("Date must use YYYY-MM-DD and timezone offset must be an integer")
    if abs(offset) > 14 * 60:
        raise ValueError("Timezone offset is out of range")
    local_zone = timezone(timedelta(minutes=-offset))
    start = datetime.combine(day, datetime.min.time(), tzinfo=local_zone).astimezone(timezone.utc)
    end = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=local_zone).astimezone(timezone.utc)
    return start.isoformat(), end.isoformat()

def email_filter_clause(query):
    terms, args = [], []
    for key, column in (("category", "category"), ("priority", "priority"), ("status", "status")):
        value = query.get(key, [""])[0].strip()
        if value:
            if key == "priority":
                try: value = int(value)
                except ValueError: raise ValueError("Priority must be 1, 2, or 3")
                if value not in (1, 2, 3): raise ValueError("Priority must be 1, 2, or 3")
            terms.append(f"{column}=?"); args.append(value)
    search = query.get("q", [""])[0].strip()
    if search:
        terms.append("(subject LIKE ? OR body LIKE ? OR sender LIKE ?)")
        args.extend([f"%{search}%"] * 3)
    sender = query.get("sender", [""])[0].strip()
    if sender:
        terms.append("sender LIKE ?"); args.append(f"%{sender}%")
    offset = query.get("tz_offset", ["0"])[0]
    for date_key, operator, add_day in (("date_from", ">=", False), ("date_to", "<", True)):
        date_value = query.get(date_key, [""])[0].strip()
        if date_value:
            start, end = selected_day_bounds(date_value, offset)
            terms.append(f"received_at {operator} ?")
            args.append(end if add_day else start)
    if query.get("date_from", [""])[0] and query.get("date_to", [""])[0]:
        start_day = query["date_from"][0].strip()
        end_day = query["date_to"][0].strip()
        if end_day < start_day: raise ValueError("End date must be on or after start date")
    return (" WHERE " + " AND ".join(terms)) if terms else "", args

def summary_for_date(day_text, utc_offset_minutes=0):
    start, end = selected_day_bounds(day_text, utc_offset_minutes)
    con = db()
    total = con.execute("SELECT COUNT(*) FROM emails WHERE received_at>=? AND received_at<?", (start, end)).fetchone()[0]
    pending = con.execute("SELECT COUNT(*) FROM emails WHERE received_at>=? AND received_at<? AND status='to_process'", (start, end)).fetchone()[0]
    rows = con.execute("""SELECT * FROM emails WHERE received_at>=? AND received_at<?
      AND status NOT IN ('replied','ignored') ORDER BY priority ASC, received_at DESC LIMIT 5""", (start, end)).fetchall()
    con.close()
    top = [dict(row) for row in rows]
    for row in top: row["reason"] = row["action"] or "À vérifier"
    return {"date": day_text, "total": total, "pending": pending, "top": top}

def configure_demo_user():
    username = os.environ.get("APP_USERNAME", "").strip()
    password = os.environ.get("APP_PASSWORD", "")
    if not username or len(password) < 12:
        raise RuntimeError("Set APP_USERNAME and an APP_PASSWORD of at least 12 characters before starting the app.")
    con = db()
    row = con.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()
    if row is None:
        salt = secrets.token_bytes(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ROUNDS)
        con.execute("INSERT INTO users(username,password_salt,password_hash) VALUES(?,?,?)", (username, salt, digest))
        con.commit()
    con.close()

def password_matches(password, salt, expected_hash):
    actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PASSWORD_ROUNDS)
    return hmac.compare_digest(actual, expected_hash)

def reply_state(reply_id):
    con = db()
    row = con.execute("SELECT r.id,r.state,r.created_at,o.attempts,o.last_error,o.provider_message_id FROM replies r LEFT JOIN replies_outbox o ON o.idempotency_key=r.idempotency_key WHERE r.id=?", (reply_id,)).fetchone()
    con.close()
    return dict(row) if row else None

def dispatch_reply(reply_id):
    """Send an approved outbox item to the n8n webhook exactly once per attempt."""
    con = db()
    con.execute("BEGIN IMMEDIATE")
    row = con.execute("""SELECT r.id,r.idempotency_key,r.email_id,r.body,r.state,e.gmail_message_id,e.thread_id,e.subject
        FROM replies r JOIN emails e ON e.id=r.email_id WHERE r.id=?""", (reply_id,)).fetchone()
    if row is None:
        con.rollback(); con.close(); return False
    if row["state"] != "queued":
        con.rollback(); con.close(); return False
    secret = os.environ.get("N8N_WEBHOOK_SECRET", "")
    endpoint = os.environ.get("N8N_SEND_WEBHOOK_URL", "http://n8n:5678/webhook/mail-assistant-send")
    if not secret:
        con.execute("UPDATE replies SET state='failed' WHERE id=? AND state='queued'", (reply_id,))
        con.execute("UPDATE replies_outbox SET state='failed',last_error='Webhook secret is not configured',updated_at=CURRENT_TIMESTAMP WHERE idempotency_key=? AND state='queued'", (row["idempotency_key"],))
        con.commit(); con.close(); return False
    outbox = con.execute("UPDATE replies_outbox SET state='sending',attempts=attempts+1,last_error=NULL,updated_at=CURRENT_TIMESTAMP WHERE idempotency_key=? AND state='queued'", (row["idempotency_key"],))
    if outbox.rowcount != 1:
        con.rollback(); con.close(); return False
    con.execute("UPDATE replies SET state='sending' WHERE id=? AND state='queued'", (reply_id,))
    con.commit(); con.close()
    payload = {"reply_id": row["id"], "idempotency_key": row["idempotency_key"],
        "email_id": row["email_id"], "gmail_message_id": row["gmail_message_id"],
        "thread_id": row["thread_id"], "subject": row["subject"], "body": row["body"]}
    request = urllib.request.Request(endpoint, data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json", "X-Webhook-Secret":secret}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return 200 <= response.status < 300
    except urllib.error.HTTPError as error:
        # Only a definitive 4xx rejection can safely be retried; a 5xx may
        # happen after n8n accepted the webhook, so keep it in the ambiguous state.
        if 400 <= error.code < 500:
            con = db()
            con.execute("UPDATE replies SET state='failed' WHERE id=? AND state='sending'", (reply_id,))
            con.execute("UPDATE replies_outbox SET state='failed',last_error=?,updated_at=CURRENT_TIMESTAMP WHERE idempotency_key=? AND state='sending'", (f"n8n rejected the request (HTTP {error.code})", row["idempotency_key"]))
            con.commit(); con.close()
        return False
    except (urllib.error.URLError, TimeoutError):
        # Keep 'sending': a timeout is ambiguous, and a blind retry could send twice.
        return False

def update_reply_delivery(data):
    reply_id = data.get("reply_id")
    status = data.get("status")
    if not isinstance(reply_id, int) or status not in ("sent", "failed"):
        raise ValueError("reply_id and a sent/failed status are required")
    error = str(data.get("error", ""))[:300]
    provider_id = str(data.get("provider_message_id", ""))[:200]
    con = db()
    row = con.execute("SELECT email_id,idempotency_key,state FROM replies WHERE id=?", (reply_id,)).fetchone()
    if row is None:
        con.close(); raise ValueError("Reply not found")
    # A delayed failure callback must never undo a confirmed delivery.
    if row["state"] == "sent":
        con.close(); return reply_state(reply_id)
    con.execute("UPDATE replies SET state=? WHERE id=? AND state!='sent'", (status, reply_id))
    con.execute("""UPDATE replies_outbox SET state=?,last_error=?,provider_message_id=?,updated_at=CURRENT_TIMESTAMP
        WHERE idempotency_key=? AND state!='sent'""", (status, error or None, provider_id or None, row["idempotency_key"]))
    if status == "sent":
        con.execute("UPDATE emails SET status='replied' WHERE id=?", (row["email_id"],))
        con.execute("DELETE FROM drafts WHERE email_id=?", (row["email_id"],))
    con.commit(); con.close()
    return reply_state(reply_id)

def classify_via_n8n(email):
    # Use a dedicated secret when classification is hosted remotely. The
    # existing secret remains the default for the local Compose workflow.
    secret = os.environ.get("N8N_CLASSIFY_WEBHOOK_SECRET") or os.environ.get("N8N_WEBHOOK_SECRET", "")
    if not secret:
        raise RuntimeError("N8N_WEBHOOK_SECRET is not configured")
    endpoint = os.environ.get("N8N_CLASSIFY_WEBHOOK_URL", "http://n8n:5678/webhook/mail-assistant-classify")
    payload = json.dumps({"email": {"sender":email["sender"], "subject":email["subject"], "body":email["body"][:8000]}}).encode()
    request = urllib.request.Request(endpoint, data=payload,
        headers={"Content-Type":"application/json", "X-Webhook-Secret":secret}, method="POST")
    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read())
    if isinstance(result, dict) and isinstance(result.get("classification"), dict): result = result["classification"]
    validated = validate_ai_result(result)
    if isinstance(result, dict) and result.get("needs_review"):
        validated.update({"needs_review": True, "error": str(result.get("error", "Invalid output after retry"))[:300]})
    return validated

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Request paths can contain searches or sender addresses. Keep mail data out of logs.
        return

    def send_json(self, code, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def body_json(self):
        size = int(self.headers.get("Content-Length", "0"))
        if size < 0 or size > MAX_REQUEST_BYTES:
            raise ValueError("Request body is too large")
        return json.loads(self.rfile.read(size) or b"{}")

    def current_user(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        morsel = cookie.get("mail_session")
        if morsel is None:
            return None
        token_hash = hashlib.sha256(morsel.value.encode()).hexdigest()
        con = db()
        row = con.execute("""SELECT users.id, users.username FROM auth_sessions
          JOIN users ON users.id=auth_sessions.user_id WHERE token_hash=? AND expires_at>?""",
          (token_hash, datetime.now(timezone.utc).isoformat())).fetchone()
        con.close()
        return row

    def require_user(self):
        user = self.current_user()
        if user is None:
            self.send_json(401, {"error": "Authentication required"})
        return user

    def do_GET(self):
        url = urlparse(self.path)
        static_files = {"/": ("index.html", "text/html; charset=utf-8"), "/index.html": ("index.html", "text/html; charset=utf-8"), "/style.css": ("style.css", "text/css; charset=utf-8"), "/app.js": ("app.js", "text/javascript; charset=utf-8")}
        if url.path in static_files:
            name, content_type = static_files[url.path]
            payload = (ROOT / "web" / name).read_bytes()
            self.send_response(200); self.send_header("Content-Type", content_type); self.send_header("Content-Length", str(len(payload))); self.send_header("Cache-Control", "no-cache"); self.end_headers(); self.wfile.write(payload)
            return
        if url.path == "/api/health":
            return self.send_json(200, {"ok": True, "mode": "demo"})
        if url.path == "/api/internal/sync/status":
            expected = os.environ.get("N8N_WEBHOOK_SECRET", "")
            if not expected or not hmac.compare_digest(self.headers.get("X-Webhook-Secret", ""), expected):
                return self.send_json(401, {"error": "Invalid webhook credentials"})
            return self.send_json(200, sync_status())
        if url.path == "/api/internal/sync/metrics":
            expected = os.environ.get("N8N_WEBHOOK_SECRET", "")
            if not expected or not hmac.compare_digest(self.headers.get("X-Webhook-Secret", ""), expected):
                return self.send_json(401, {"error": "Invalid webhook credentials"})
            con = db()
            rows = con.execute("SELECT id,status,started_at,completed_at,imported,duplicates FROM sync_runs ORDER BY id DESC LIMIT 20").fetchall()
            count = con.execute("SELECT COUNT(*) FROM emails WHERE gmail_message_id LIKE 'demo-message-%'").fetchone()[0]
            con.close()
            return self.send_json(200, {"demo_message_count": count, "runs": [dict(row) for row in rows]})
        if url.path == "/api/auth/me":
            user = self.require_user()
            if user is None: return
            return self.send_json(200, {"username": user["username"]})
        if url.path == "/api/sync/status":
            if self.require_user() is None: return
            return self.send_json(200, sync_status())
        if url.path.startswith("/api/") and self.require_user() is None:
            return
        con = db()
        if url.path == "/api/emails":
            q = parse_qs(url.query)
            try:
                page = max(1, int(q.get("page", ["1"])[0])); limit = min(50, max(1, int(q.get("limit", ["10"])[0])))
                where, args = email_filter_clause(q)
            except ValueError as error:
                con.close(); return self.send_json(400, {"error": str(error)})
            total = con.execute("SELECT COUNT(*) FROM emails" + where, args).fetchone()[0]
            rows = con.execute("SELECT * FROM emails" + where + " ORDER BY received_at DESC LIMIT ? OFFSET ?", args + [limit, (page-1)*limit]).fetchall()
            con.close(); return self.send_json(200, {"items": [dict(r) for r in rows], "total": total, "page": page, "limit": limit})
        if url.path == "/api/summary":
            con.close()
            q = parse_qs(url.query)
            day = q.get("date", [datetime.now().astimezone().date().isoformat()])[0]
            offset = q.get("tz_offset", ["0"])[0]
            try: result = summary_for_date(day, offset)
            except ValueError as error: return self.send_json(400, {"error": str(error)})
            return self.send_json(200, result)
        if url.path.startswith("/api/threads/"):
            thread_id = url.path.rsplit("/", 1)[-1]
            con.close()
            thread = load_thread(thread_id)
            if not thread["messages"]: return self.send_json(404, {"error": "Thread not found"})
            return self.send_json(200, thread)
        if url.path.startswith("/api/replies/"):
            try: reply_id = int(url.path.rsplit("/", 1)[-1])
            except ValueError: con.close(); return self.send_json(404, {"error": "Reply not found"})
            con.close(); state = reply_state(reply_id)
            if state is None: return self.send_json(404, {"error": "Reply not found"})
            return self.send_json(200, {"reply": state})
        con.close(); self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path == "/api/internal/replies/status":
            expected = os.environ.get("N8N_WEBHOOK_SECRET", "")
            if not expected or not hmac.compare_digest(self.headers.get("X-Webhook-Secret", ""), expected):
                return self.send_json(401, {"error": "Invalid webhook credentials"})
            try: result = update_reply_delivery(self.body_json())
            except (ValueError, TypeError) as error: return self.send_json(400, {"error": str(error)})
            return self.send_json(200, {"reply": result})
        if path == "/api/internal/workflow-error":
            expected = os.environ.get("N8N_WEBHOOK_SECRET", "")
            if not expected or not hmac.compare_digest(self.headers.get("X-Webhook-Secret", ""), expected):
                return self.send_json(401, {"error": "Invalid webhook credentials"})
            try: error_data = self.body_json()
            except Exception: return self.send_json(400, {"error": "Invalid JSON"})
            workflow = str(error_data.get("workflow", "n8n workflow"))[:80]
            message = str(error_data.get("message", "Unknown workflow failure"))[:200]
            record_sync_failure(f"{workflow}: {message}")
            return self.send_json(202, {"recorded": True})
        if path == "/api/internal/sync/batch":
            expected = os.environ.get("N8N_WEBHOOK_SECRET", "")
            supplied = self.headers.get("X-Webhook-Secret", "")
            if not expected or not hmac.compare_digest(supplied, expected):
                return self.send_json(401, {"error": "Invalid webhook credentials"})
            try:
                data = self.body_json()
                result = ingest_batch(data)
            except ValueError as error:
                record_sync_failure(str(error))
                return self.send_json(400, {"error": str(error)})
            except Exception:
                record_sync_failure("Batch processing failed")
                return self.send_json(500, {"error": "Batch processing failed"})
            return self.send_json(200, result)
        try: data = self.body_json()
        except Exception: return self.send_json(400, {"error": "Invalid JSON"})
        if path == "/api/auth/login":
            username = str(data.get("username", "")).strip()
            password = str(data.get("password", ""))
            con = db()
            user = con.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
            if user is None or not password_matches(password, user["password_salt"], user["password_hash"]):
                con.close(); return self.send_json(401, {"error": "Identifiants invalides"})
            token = secrets.token_urlsafe(32)
            token_hash = hashlib.sha256(token.encode()).hexdigest()
            expires = (datetime.now(timezone.utc) + timedelta(hours=SESSION_HOURS)).isoformat()
            con.execute("INSERT INTO auth_sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (token_hash, user["id"], expires))
            con.commit(); con.close()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Set-Cookie", f"mail_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_HOURS * 3600}")
            self.end_headers(); self.wfile.write(json.dumps({"username": username}).encode())
            return
        if path == "/api/auth/logout":
            cookie = SimpleCookie(self.headers.get("Cookie", "")); morsel = cookie.get("mail_session")
            if morsel:
                digest = hashlib.sha256(morsel.value.encode()).hexdigest(); con = db()
                con.execute("DELETE FROM auth_sessions WHERE token_hash=?", (digest,)); con.commit(); con.close()
            self.send_response(200); self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Set-Cookie", "mail_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0")
            self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(b'{"ok":true}')
            return
        if path.startswith("/api/") and self.require_user() is None:
            return
        if path.startswith("/api/emails/") and path.endswith("/draft"):
            email_id = path.split("/")[3]
            con = db(); row = con.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone(); con.close()
            if not row: return self.send_json(404, {"error": "Email not found"})
            tone = data.get("tone", "neutral")
            if tone not in ("formal", "neutral", "short"):
                return self.send_json(400, {"error": "Tone must be formal, neutral, or short"})
            body = str(data.get("body", "")).strip()
            generated_by_ai = False
            if not body:
                if os.environ.get("AI_API_KEY", "").strip():
                    try:
                        body = make_ai_draft(row, tone)
                        generated_by_ai = True
                    except (RuntimeError, ValueError, urllib.error.URLError, json.JSONDecodeError):
                        return self.send_json(502, {"error": "AI draft generation failed; your email was not sent"})
                else:
                    lead = {"formal": "Bonjour,\n\nNous vous remercions pour votre message. ", "short": "Bonjour, merci pour votre message. ", "neutral": "Bonjour,\n\nMerci pour votre message. "}[tone]
                    body = lead + "Nous avons bien pris connaissance de votre demande concernant « " + row["subject"] + " ». Nous revenons vers vous rapidement.\n\nCordialement"
            if len(body) > 20_000:
                return self.send_json(400, {"error": "Draft is too long"})
            saved = save_draft(email_id, body, tone)
            return self.send_json(200, {"draft": body, "saved": True, "generated_by": "ai" if generated_by_ai else "demo_or_user", "draft_record": saved})
        if path.startswith("/api/emails/") and path.endswith("/classify"):
            email_id = path.split("/")[3]
            con = db(); row = con.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()
            if row is None:
                con.close(); return self.send_json(404, {"error": "Email not found"})
            try:
                result = classify_via_n8n(row)
                con.execute("UPDATE emails SET category=?,priority=?,summary=?,action=? WHERE id=?",
                    (result["category"], result["priority"], result["summary"], result["action"], email_id))
                con.commit(); con.close()
                return self.send_json(200, {"classification": result})
            except (RuntimeError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, TypeError) as error:
                con.close()
                return self.send_json(502, {"error": "Classification provider failed", "needs_review": True})
        if path.startswith("/api/emails/") and path.endswith("/reply"):
            email_id = path.split("/")[3]; key = self.headers.get("Idempotency-Key") or data.get("idempotencyKey")
            body = str(data.get("body", "")).strip()
            if not key: return self.send_json(400, {"error": "Idempotency-Key header is required"})
            if not body: return self.send_json(400, {"error": "Reply body is required"})
            if len(body) > 20_000: return self.send_json(400, {"error": "Reply is too long"})
            con = db()
            try:
                email = con.execute("SELECT id FROM emails WHERE id=?", (email_id,)).fetchone()
                if email is None: con.close(); return self.send_json(404, {"error":"Email not found"})
                con.execute("INSERT INTO replies(idempotency_key,email_id,body,state) VALUES(?,?,?,'queued')", (key, email_id, body))
                con.execute("INSERT INTO replies_outbox(idempotency_key,email_id,body,state) VALUES(?,?,?,'queued')", (key, email_id, body))
                con.commit()
                reply_id = con.execute("SELECT id FROM replies WHERE idempotency_key=?", (key,)).fetchone()[0]
                con.close()
                accepted = dispatch_reply(reply_id)
                state = reply_state(reply_id)
                return self.send_json(202, {"reply": state, "accepted": accepted, "demo": False})
            except sqlite3.IntegrityError:
                reply = con.execute("SELECT id FROM replies WHERE idempotency_key=?", (key,)).fetchone(); con.close()
                return self.send_json(200, {"reply": reply_state(reply["id"]) if reply else None, "duplicate": True, "demo": False})
        if path.startswith("/api/replies/") and path.endswith("/retry"):
            try: reply_id = int(path.split("/")[3])
            except (ValueError, IndexError): return self.send_json(404, {"error":"Reply not found"})
            con = db()
            row = con.execute("SELECT state FROM replies WHERE id=?", (reply_id,)).fetchone()
            if row is None: con.close(); return self.send_json(404, {"error":"Reply not found"})
            if row["state"] != "failed": con.close(); return self.send_json(409, {"error":"Only a confirmed failed reply can be retried"})
            con.execute("UPDATE replies SET state='queued' WHERE id=? AND state='failed'", (reply_id,))
            con.execute("UPDATE replies_outbox SET state='queued',last_error=NULL,updated_at=CURRENT_TIMESTAMP WHERE idempotency_key=(SELECT idempotency_key FROM replies WHERE id=?)", (reply_id,))
            con.commit(); con.close()
            accepted = dispatch_reply(reply_id)
            return self.send_json(202, {"reply": reply_state(reply_id), "accepted": accepted})
        self.send_json(404, {"error": "Not found"})

    def do_POST_seed(self): pass

if __name__ == "__main__":
    import runpy
    os.environ["DATABASE_PATH"] = DB_PATH
    db().close()
    configure_demo_user()
    # Seed data on first start, and let the script's unique IDs make restarts safe.
    runpy.run_path(str(ROOT / "scripts" / "seed.py"), run_name="__main__")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
