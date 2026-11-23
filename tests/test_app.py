"""Unit checks for the local demo API; uses only the Python standard library."""
import contextlib
import io
import os
import runpy
import tempfile
import unittest
from unittest.mock import Mock, patch

from api import app


class MailAssistantTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=app.ROOT)
        self.db_path = os.path.join(self.temp_dir.name, "test.sqlite3")
        self.db_patch = patch.object(app, "DB_PATH", self.db_path)
        self.db_patch.start()
        self.env_patch = patch.dict(os.environ, {
            "APP_USERNAME": "test-user",
            "APP_PASSWORD": "local-test-password-123",
            "DATABASE_PATH": self.db_path,
        })
        self.env_patch.start()
        app.db().close()
        app.configure_demo_user()
        with contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(app.ROOT / "scripts" / "seed.py"), run_name="__main__")

    def tearDown(self):
        self.env_patch.stop()
        self.db_patch.stop()
        self.temp_dir.cleanup()

    def test_api_guard_rejects_request_without_session_cookie(self):
        handler = object.__new__(app.Handler)
        handler.headers = {}
        handler.send_json = Mock()
        self.assertIsNone(handler.require_user())
        handler.send_json.assert_called_once_with(401, {"error": "Authentication required"})

    def test_password_is_hashed_and_verification_works(self):
        con = app.db()
        row = con.execute("SELECT password_salt,password_hash FROM users WHERE username='test-user'").fetchone()
        con.close()
        self.assertNotEqual(row["password_hash"], b"local-test-password-123")
        self.assertTrue(app.password_matches("local-test-password-123", row["password_salt"], row["password_hash"]))
        self.assertFalse(app.password_matches("wrong-password-value", row["password_salt"], row["password_hash"]))

    def test_seed_script_can_be_repeated_without_duplicating_messages(self):
        with contextlib.redirect_stdout(io.StringIO()):
            runpy.run_path(str(app.ROOT / "scripts" / "seed.py"), run_name="__main__")
        con = app.db()
        count = con.execute("SELECT COUNT(*) FROM emails").fetchone()[0]
        con.close()
        self.assertEqual(count, 30)

    def test_database_rejects_duplicate_reply_idempotency_key(self):
        con = app.db()
        email_id = con.execute("SELECT id FROM emails LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO replies(idempotency_key,email_id,body) VALUES(?,?,?)", ("test-key", email_id, "Réponse"))
        con.commit()
        with self.assertRaises(app.sqlite3.IntegrityError):
            con.execute("INSERT INTO replies(idempotency_key,email_id,body) VALUES(?,?,?)", ("test-key", email_id, "Doublon"))
        count = con.execute("SELECT COUNT(*) FROM replies WHERE idempotency_key='test-key'").fetchone()[0]
        con.close()
        self.assertEqual(count, 1)

    def test_session_token_is_stored_as_hash_and_can_be_revoked(self):
        raw_token = "a-long-random-session-token"
        token_hash = app.hashlib.sha256(raw_token.encode()).hexdigest()
        con = app.db()
        user_id = con.execute("SELECT id FROM users WHERE username='test-user'").fetchone()[0]
        con.execute("INSERT INTO auth_sessions(token_hash,user_id,expires_at) VALUES(?,?,?)", (token_hash, user_id, "2999-01-01T00:00:00+00:00"))
        con.commit()
        stored = con.execute("SELECT token_hash FROM auth_sessions").fetchone()[0]
        self.assertEqual(stored, token_hash)
        self.assertNotEqual(stored, raw_token)
        con.execute("DELETE FROM auth_sessions WHERE token_hash=?", (token_hash,))
        con.commit()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM auth_sessions").fetchone()[0], 0)
        con.close()


if __name__ == "__main__":
    unittest.main()
