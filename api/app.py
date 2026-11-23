"""Small demo API. Standard library only; no external mail is sent."""
import json
import os
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from http.cookies import SimpleCookie
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = os.environ.get("DATABASE_PATH", str(ROOT / "mail-assistant.sqlite3"))
PASSWORD_ROUNDS = 310_000
SESSION_HOURS = 8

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
      CREATE TABLE IF NOT EXISTS sync_runs (
        id INTEGER PRIMARY KEY, status TEXT NOT NULL, started_at TEXT NOT NULL, completed_at TEXT,
        imported INTEGER NOT NULL DEFAULT 0, duplicates INTEGER NOT NULL DEFAULT 0,
        cursor TEXT, error TEXT
      );
      CREATE TABLE IF NOT EXISTS sync_state (
        id INTEGER PRIMARY KEY CHECK(id=1), cursor TEXT, updated_at TEXT NOT NULL
      );
    """)
    return con

def ingest_batch(data):
    """Persist one validated Gmail batch and advance its cursor atomically."""
    messages = data.get("messages")
    next_cursor = data.get("next_cursor")
    if not isinstance(messages, list) or len(messages) > 100:
        raise ValueError("messages must be a list of at most 100 items")
    if not isinstance(next_cursor, (str, int)) or not str(next_cursor).strip():
        raise ValueError("next_cursor is required")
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
        cur = con.execute("INSERT INTO sync_runs(status,started_at,cursor) VALUES('running',?,?)", (now, str(next_cursor)))
        run_id = cur.lastrowid
        imported = duplicates = 0
        for row in normalized:
            cur = con.execute("""INSERT OR IGNORE INTO emails
              (gmail_message_id,thread_id,sender,subject,body,received_at,category,priority,summary,action)
              VALUES(?,?,?,?,?,?,?,?,?,?)""", row)
            if cur.rowcount: imported += 1
            else: duplicates += 1
        con.execute("INSERT INTO sync_state(id,cursor,updated_at) VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET cursor=excluded.cursor,updated_at=excluded.updated_at", (str(next_cursor), now))
        con.execute("UPDATE sync_runs SET status='succeeded',completed_at=?,imported=?,duplicates=? WHERE id=?", (datetime.now(timezone.utc).isoformat(), imported, duplicates, run_id))
        con.commit()
        return {"run_id": run_id, "status": "succeeded", "imported": imported, "duplicates": duplicates, "cursor": str(next_cursor)}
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

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        # Avoid logging request bodies, email content, or credentials.
        super().log_message(fmt, *args)

    def send_json(self, code, obj):
        payload = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    def body_json(self):
        size = min(int(self.headers.get("Content-Length", "0")), 100_000)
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
        con.close(); self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path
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
            if not body:
                lead = {"formal": "Bonjour,\n\nNous vous remercions pour votre message. ", "short": "Bonjour, merci pour votre message. ", "neutral": "Bonjour,\n\nMerci pour votre message. "}[tone]
                body = lead + "Nous avons bien pris connaissance de votre demande concernant « " + row["subject"] + " ». Nous revenons vers vous rapidement.\n\nCordialement"
            if len(body) > 20_000:
                return self.send_json(400, {"error": "Draft is too long"})
            saved = save_draft(email_id, body, tone)
            return self.send_json(200, {"draft": body, "saved": True, "draft_record": saved})
        if path.startswith("/api/emails/") and path.endswith("/reply"):
            email_id = path.split("/")[3]; key = self.headers.get("Idempotency-Key") or data.get("idempotencyKey")
            body = str(data.get("body", "")).strip()
            if not key: return self.send_json(400, {"error": "Idempotency-Key header is required"})
            if not body: return self.send_json(400, {"error": "Reply body is required"})
            con = db()
            try:
                con.execute("INSERT INTO replies(idempotency_key,email_id,body,state) VALUES(?,?,?,'sent')", (key, email_id, body))
                con.execute("UPDATE emails SET status='replied' WHERE id=?", (email_id,))
                con.execute("DELETE FROM drafts WHERE email_id=?", (email_id,)); con.commit()
                reply = con.execute("SELECT * FROM replies WHERE idempotency_key=?", (key,)).fetchone()
                con.close(); return self.send_json(201, {"reply": dict(reply), "demo": True})
            except sqlite3.IntegrityError:
                reply = con.execute("SELECT * FROM replies WHERE idempotency_key=?", (key,)).fetchone(); con.close()
                return self.send_json(200, {"reply": dict(reply) if reply else None, "duplicate": True, "demo": True})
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
