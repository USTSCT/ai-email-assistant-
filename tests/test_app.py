"""Unit checks for the local demo API; uses only the Python standard library."""
import contextlib
import io
import os
import runpy
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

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
            "N8N_WEBHOOK_SECRET": "test-shared-secret",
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

    def test_saved_draft_updates_in_place_and_sets_draft_status(self):
        con = app.db()
        email_id, thread_id = con.execute("SELECT id,thread_id FROM emails LIMIT 1").fetchone()
        con.close()

        first = app.save_draft(email_id, "Première version", "formal")
        second = app.save_draft(email_id, "Version corrigée", "short")
        thread = app.load_thread(thread_id)

        self.assertEqual(first["body"], "Première version")
        self.assertEqual(second["body"], "Version corrigée")
        self.assertEqual(second["tone"], "short")
        self.assertEqual(len(thread["drafts"]), 1)
        self.assertEqual(thread["drafts"][0]["body"], "Version corrigée")
        self.assertEqual(thread["messages"][0]["status"], "draft_ready")

    def test_thread_history_includes_recorded_reply_and_saved_draft(self):
        con = app.db()
        email_id, thread_id = con.execute("SELECT id,thread_id FROM emails LIMIT 1").fetchone()
        con.execute("INSERT INTO replies(idempotency_key,email_id,body) VALUES(?,?,?)", ("thread-history-test", email_id, "Réponse de test"))
        con.commit()
        con.close()
        app.save_draft(email_id, "Brouillon conservé", "neutral")

        thread = app.load_thread(thread_id)

        self.assertEqual(thread["replies"][0]["body"], "Réponse de test")
        self.assertEqual(thread["drafts"][0]["body"], "Brouillon conservé")

    def test_selected_day_bounds_respect_local_timezone(self):
        self.assertEqual(app.selected_day_bounds("2024-06-15", 0),
                         ("2024-06-15T00:00:00+00:00", "2024-06-16T00:00:00+00:00"))
        self.assertEqual(app.selected_day_bounds("2024-06-15", -120),
                         ("2024-06-14T22:00:00+00:00", "2024-06-15T22:00:00+00:00"))

    def test_sender_and_date_filters_compose(self):
        query = {"sender": ["alice"], "date_from": ["2024-06-15"],
                 "date_to": ["2024-06-15"], "tz_offset": ["-120"]}
        where, args = app.email_filter_clause(query)
        con = app.db()
        con.execute("INSERT INTO emails(gmail_message_id,thread_id,sender,subject,body,received_at) VALUES(?,?,?,?,?,?)",
                    ("filter-match", "thread-match", "Alice <alice@example.test>", "Cible", "texte", "2024-06-15T10:00:00+00:00"))
        con.execute("INSERT INTO emails(gmail_message_id,thread_id,sender,subject,body,received_at) VALUES(?,?,?,?,?,?)",
                    ("filter-other", "thread-other", "Bob <bob@example.test>", "Autre", "texte", "2024-06-15T10:00:00+00:00"))
        ids = [row[0] for row in con.execute("SELECT gmail_message_id FROM emails" + where, args)]
        con.close()
        self.assertEqual(ids, ["filter-match"])

    def test_daily_summary_counts_selected_date_and_explains_priority(self):
        con = app.db()
        con.execute("INSERT INTO emails(gmail_message_id,thread_id,sender,subject,body,received_at,priority,action,status) VALUES(?,?,?,?,?,?,?,?,?)",
                    ("summary-match", "summary-thread", "Alice", "À rappeler", "texte", "2024-06-14T22:30:00+00:00", 1, "Rappeler aujourd’hui", "to_process"))
        con.execute("INSERT INTO emails(gmail_message_id,thread_id,sender,subject,body,received_at,status) VALUES(?,?,?,?,?,?,?)",
                    ("summary-next", "next-thread", "Bob", "Demain", "texte", "2024-06-15T22:00:00+00:00", "to_process"))
        con.commit(); con.close()
        result = app.summary_for_date("2024-06-15", -120)
        self.assertEqual((result["total"], result["pending"]), (1, 1))
        self.assertEqual(result["top"][0]["reason"], "Rappeler aujourd’hui")

    def test_ingestion_is_idempotent_and_advances_cursor_after_success(self):
        message = {"gmail_message_id":"gmail-123", "thread_id":"thread-123", "sender":"Alice",
                   "subject":"Bonjour", "body":"Contenu", "received_at":"2024-06-15T10:00:00Z"}
        first = app.ingest_batch({"messages":[message], "next_cursor":"cursor-1"})
        second = app.ingest_batch({"messages":[message], "next_cursor":"cursor-2"})
        status = app.sync_status()
        self.assertEqual((first["imported"], first["duplicates"]), (1, 0))
        self.assertEqual((second["imported"], second["duplicates"]), (0, 1))
        self.assertEqual(status["cursor"], "cursor-2")
        self.assertEqual(status["last_run"]["status"], "succeeded")
        self.assertEqual(status["last_run"]["duplicates"], 1)

    def test_ingestion_rejects_invalid_batch_before_advancing_cursor(self):
        with self.assertRaisesRegex(ValueError, "required field"):
            app.ingest_batch({"messages":[{"gmail_message_id":"missing-fields"}], "next_cursor":"bad-cursor"})
        self.assertIsNone(app.sync_status()["cursor"])

    def test_intermediate_batch_does_not_advance_cursor(self):
        message = {"gmail_message_id":"gmail-partial", "thread_id":"thread-partial", "sender":"Alice",
                   "subject":"Bonjour", "body":"Contenu", "received_at":"2024-06-15T10:00:00Z"}
        first = app.ingest_batch({"messages":[message]})
        self.assertFalse(first["cursor_advanced"])
        self.assertIsNone(app.sync_status()["cursor"])
        final = app.ingest_batch({"messages":[], "next_cursor":"cursor-complete"})
        self.assertTrue(final["cursor_advanced"])
        self.assertEqual(app.sync_status()["cursor"], "cursor-complete")

    def test_webhook_rejects_missing_or_wrong_secret(self):
        for secret in ("", "incorrect"):
            handler = object.__new__(app.Handler)
            handler.path = "/api/internal/sync/batch"
            handler.headers = {"X-Webhook-Secret":secret}
            handler.send_json = Mock()
            handler.do_POST()
            handler.send_json.assert_called_once_with(401, {"error":"Invalid webhook credentials"})

    def test_valid_ai_classification_schema_is_accepted(self):
        result = app.validate_ai_result({"category":"client", "priority":1,
            "summary":"Le client demande un devis.", "action":"Envoyer un devis."})
        self.assertEqual(result["category"], "client")
        self.assertEqual(result["priority"], 1)

    def test_invalid_ai_result_falls_back_to_review_classification(self):
        with patch.object(app, "ai_json", side_effect=[{"category":"unknown"}, {"category":"unknown"}]) as mock_ai:
            with patch.object(app.time, "sleep"):
                result = app.classify_email({"sender":"Alice", "subject":"Question", "body":"Bonjour"})
        self.assertEqual(mock_ai.call_count, 2)
        self.assertEqual(result["category"], "autre")
        self.assertTrue(result["needs_review"])
        self.assertEqual(result["action"], "À vérifier")

    def test_reply_delivery_callback_completes_outbox_once(self):
        con = app.db()
        email_id = con.execute("SELECT id FROM emails LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO replies(idempotency_key,email_id,body,state) VALUES(?,?,?,'sending')",
                    ("outbox-key", email_id, "Approved reply"))
        con.execute("INSERT INTO replies_outbox(idempotency_key,email_id,body,state) VALUES(?,?,?,'sending')",
                    ("outbox-key", email_id, "Approved reply"))
        con.commit()
        reply_id = con.execute("SELECT id FROM replies WHERE idempotency_key='outbox-key'").fetchone()[0]
        con.close()
        state = app.update_reply_delivery({"reply_id":reply_id,"status":"sent","provider_message_id":"gmail-sent-1"})
        con = app.db()
        email_status = con.execute("SELECT status FROM emails WHERE id=?", (email_id,)).fetchone()[0]
        outbox_status = con.execute("SELECT state FROM replies_outbox WHERE idempotency_key='outbox-key'").fetchone()[0]
        con.close()
        self.assertEqual(state["state"], "sent")
        self.assertEqual(state["provider_message_id"], "gmail-sent-1")
        self.assertEqual((email_status, outbox_status), ("replied", "sent"))
        # A delayed failure event must not make a confirmed delivery retryable.
        state = app.update_reply_delivery({"reply_id":reply_id,"status":"failed","error":"late failure callback"})
        self.assertEqual(state["state"], "sent")

    def test_outbox_dispatch_claims_an_attempt_only_once(self):
        con = app.db()
        email_id = con.execute("SELECT id FROM emails LIMIT 1").fetchone()[0]
        con.execute("INSERT INTO replies(idempotency_key,email_id,body,state) VALUES(?,?,?,'queued')",
                    ("dispatch-key", email_id, "Approved reply"))
        con.execute("INSERT INTO replies_outbox(idempotency_key,email_id,body,state) VALUES(?,?,?,'queued')",
                    ("dispatch-key", email_id, "Approved reply"))
        reply_id = con.execute("SELECT id FROM replies WHERE idempotency_key='dispatch-key'").fetchone()[0]
        con.commit(); con.close()

        with patch.dict(os.environ, {"N8N_WEBHOOK_SECRET":"test-shared-secret",
                                    "N8N_SEND_WEBHOOK_URL":"http://n8n.test/webhook"}):
            response = MagicMock(status=202)
            response.__enter__.return_value = response
            with patch.object(app.urllib.request, "urlopen", return_value=response) as send:
                self.assertTrue(app.dispatch_reply(reply_id))
                self.assertFalse(app.dispatch_reply(reply_id))
                self.assertEqual(send.call_count, 1)

        state = app.reply_state(reply_id)
        self.assertEqual(state["state"], "sending")
        self.assertEqual(state["attempts"], 1)

    def test_offer_question_is_explicitly_classified_as_a_client_request(self):
        with patch.object(app, "ai_json", return_value={
            "category":"client", "priority":2,
            "summary":"La personne demande des informations sur une offre.",
            "action":"Répondre avec les détails de l’offre."
        }) as ai:
            result = app.classify_email({"sender":"Camille", "subject":"Question sur votre offre", "body":"Bonjour"})
        self.assertEqual(result["category"], "client")
        system_prompt = ai.call_args.args[1]
        self.assertIn("questions about an offer", system_prompt)


if __name__ == "__main__":
    unittest.main()
