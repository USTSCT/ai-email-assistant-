"""Small demo API. Standard library only; no external mail is sent."""
import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[1]
DB_PATH = os.environ.get("DATABASE_PATH", str(ROOT / "mail-assistant.sqlite3"))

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
    """)
    return con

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
        con = db()
        if url.path == "/api/emails":
            q = parse_qs(url.query)
            page = max(1, int(q.get("page", ["1"])[0])); limit = min(50, max(1, int(q.get("limit", ["10"])[0])))
            terms = []; args = []
            for key, col in (("category", "category"), ("priority", "priority"), ("status", "status")):
                if q.get(key, [""])[0]: terms.append(f"{col}=?"); args.append(int(q[key][0]) if key == "priority" else q[key][0])
            search = q.get("q", [""])[0].strip()
            if search: terms.append("(subject LIKE ? OR body LIKE ? OR sender LIKE ?)"); args += [f"%{search}%"] * 3
            where = (" WHERE " + " AND ".join(terms)) if terms else ""
            total = con.execute("SELECT COUNT(*) FROM emails" + where, args).fetchone()[0]
            rows = con.execute("SELECT * FROM emails" + where + " ORDER BY received_at DESC LIMIT ? OFFSET ?", args + [limit, (page-1)*limit]).fetchall()
            con.close(); return self.send_json(200, {"items": [dict(r) for r in rows], "total": total, "page": page, "limit": limit})
        if url.path == "/api/summary":
            rows = con.execute("SELECT * FROM emails ORDER BY priority ASC, received_at DESC LIMIT 5").fetchall()
            total = con.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
            pending = con.execute("SELECT COUNT(*) FROM emails WHERE status='to_process'").fetchone()[0]
            con.close(); return self.send_json(200, {"total": total, "pending": pending, "top": [dict(r) for r in rows]})
        if url.path.startswith("/api/threads/"):
            thread_id = url.path.rsplit("/", 1)[-1]
            email = con.execute("SELECT * FROM emails WHERE thread_id=? ORDER BY received_at", (thread_id,)).fetchall()
            replies = con.execute("SELECT * FROM replies WHERE email_id IN (SELECT id FROM emails WHERE thread_id=?) ORDER BY created_at", (thread_id,)).fetchall()
            con.close()
            if not email: return self.send_json(404, {"error": "Thread not found"})
            return self.send_json(200, {"messages": [dict(r) for r in email], "replies": [dict(r) for r in replies]})
        con.close(); self.send_json(404, {"error": "Not found"})

    def do_POST(self):
        try: data = self.body_json()
        except Exception: return self.send_json(400, {"error": "Invalid JSON"})
        path = urlparse(self.path).path
        if path.startswith("/api/emails/") and path.endswith("/draft"):
            email_id = path.split("/")[3]; con = db(); row = con.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone(); con.close()
            if not row: return self.send_json(404, {"error": "Email not found"})
            tone = data.get("tone", "neutral")
            lead = {"formal": "Bonjour,\n\nNous vous remercions pour votre message. ", "short": "Bonjour, merci pour votre message. ", "neutral": "Bonjour,\n\nMerci pour votre message. "}.get(tone, "Bonjour,\n\nMerci pour votre message. ")
            return self.send_json(200, {"draft": lead + "Nous avons bien pris connaissance de votre demande concernant « " + row["subject"] + " ». Nous revenons vers vous rapidement.\n\nCordialement"})
        if path.startswith("/api/emails/") and path.endswith("/reply"):
            email_id = path.split("/")[3]; key = self.headers.get("Idempotency-Key") or data.get("idempotencyKey")
            body = str(data.get("body", "")).strip()
            if not key: return self.send_json(400, {"error": "Idempotency-Key header is required"})
            if not body: return self.send_json(400, {"error": "Reply body is required"})
            con = db()
            try:
                con.execute("INSERT INTO replies(idempotency_key,email_id,body,state) VALUES(?,?,?,'sent')", (key, email_id, body))
                con.execute("UPDATE emails SET status='replied' WHERE id=?", (email_id,)); con.commit()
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
    # Seed data on first start, and let the script's unique IDs make restarts safe.
    runpy.run_path(str(ROOT / "scripts" / "seed.py"), run_name="__main__")
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8000"))), Handler).serve_forever()
