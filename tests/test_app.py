"""End-to-end API and database tests for the CDS Study Planner."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import auth  # noqa: E402
import database  # noqa: E402
import db  # noqa: E402
import file_storage  # noqa: E402
import server  # noqa: E402


class StudyPlannerAPITests(unittest.TestCase):
    def test_postgres_adapter_translates_sqlite_insert_and_returns_generated_id(self) -> None:
        class FakeCursor:
            rowcount = 1

            def __init__(self) -> None:
                self.rows = [{"id": 42}]

            def fetchone(self):
                return self.rows.pop(0) if self.rows else None

            def fetchall(self):
                rows, self.rows = self.rows, []
                return rows

        class FakeConnection:
            def __init__(self) -> None:
                self.query = ""
                self.cursor = FakeCursor()

            def execute(self, query, params):
                self.query = query
                return self.cursor

        connection = FakeConnection()
        cursor = database.PostgresConnection(connection).execute(
            "INSERT OR IGNORE INTO subjects (name) VALUES (?)", ("Math",)
        )
        self.assertIn("INSERT INTO subjects", connection.query)
        self.assertIn("VALUES (%s)", connection.query)
        self.assertIn("ON CONFLICT DO NOTHING RETURNING id", connection.query)
        self.assertEqual(cursor.lastrowid, 42)
        self.assertEqual(cursor.fetchone(), {"id": 42})

    def test_postgres_adapter_executemany_uses_cursor_api(self) -> None:
        class FakeCursor:
            rowcount = 2

            def executemany(self, query, params):
                self.query = query
                self.params = list(params)
                return self

        class FakeConnection:
            def __init__(self) -> None:
                self.executed_cursor = FakeCursor()

            def cursor(self):
                return self.executed_cursor

        connection = FakeConnection()
        result = database.PostgresConnection(connection).executemany(
            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
            [("theme", "light"), ("exam_name", "My Goal")],
        )

        self.assertEqual(result.rowcount, 2)
        self.assertIn("INSERT INTO settings", connection.executed_cursor.query)
        self.assertIn("VALUES (%s, %s) ON CONFLICT DO NOTHING", connection.executed_cursor.query)
        self.assertEqual(len(connection.executed_cursor.params), 2)

    def test_postgres_adapter_batches_queries_in_pipeline_mode(self) -> None:
        class FakeCursor:
            rowcount = 0

            def __init__(self, row):
                self.row = row

            def fetchall(self):
                return [self.row]

        class FakePipeline:
            def __init__(self, connection):
                self.connection = connection

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                return None

            def sync(self):
                self.connection.sync_count += 1

        class FakeConnection:
            def __init__(self):
                self.queries = []
                self.sync_count = 0

            def pipeline(self):
                return FakePipeline(self)

            def execute(self, query, params=()):
                self.queries.append((query, params))
                return FakeCursor({"query": query})

        connection = FakeConnection()
        adapter = database.PostgresConnection(connection)
        cursors = adapter.execute_batch([("SELECT 1", ()), ("SELECT 2", ())])
        result_rows = [cursor.fetchall() for cursor in cursors]
        adapter.executescript("CREATE TABLE example (id INTEGER); CREATE INDEX example_id ON example(id);")

        self.assertEqual(result_rows, [[{"query": "SELECT 1"}], [{"query": "SELECT 2"}]])
        self.assertEqual(connection.sync_count, 2)
        self.assertEqual(len(connection.queries), 4)

    def test_postgres_pool_is_reused_for_the_same_database_url(self) -> None:
        class FakePool:
            def __init__(self, **options):
                self.options = options
                self.opened = False

            def open(self, wait):
                self.opened = True

        with (
            mock.patch.object(database, "_postgres_pool", None),
            mock.patch.object(database, "_postgres_pool_url", ""),
        ):
            pool = database._get_postgres_pool("postgresql://example", FakePool, object())
            reused_pool = database._get_postgres_pool("postgresql://example", FakePool, object())

        self.assertIs(pool, reused_pool)
        self.assertTrue(pool.opened)
        self.assertEqual(pool.options["min_size"], 1)
        self.assertEqual(pool.options["max_size"], 2)

    def test_postgres_adapter_translates_sqlite_schema_and_metadata_queries(self) -> None:
        class FakeCursor:
            rowcount = 0

            def fetchone(self):
                return None

            def fetchall(self):
                return []

        class FakeConnection:
            def __init__(self) -> None:
                self.queries = []

            def execute(self, query, params=()):
                self.queries.append(query)
                return FakeCursor()

        connection = FakeConnection()
        adapter = database.PostgresConnection(connection)
        adapter.executescript(
            "CREATE TABLE example (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "email TEXT COLLATE NOCASE);"
        )
        self.assertIn(
            "id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY",
            connection.queries[0],
        )
        self.assertNotIn("COLLATE NOCASE", connection.queries[0])

        adapter.execute("PRAGMA table_info(example)")
        self.assertIn("information_schema.columns", connection.queries[1])

    def test_postgres_adapter_escapes_sqlite_like_wildcards(self) -> None:
        class FakeCursor:
            rowcount = 0

            def fetchone(self):
                return None

        class FakeConnection:
            def __init__(self) -> None:
                self.query = ""

            def execute(self, query, params):
                self.query = query
                return FakeCursor()

        connection = FakeConnection()
        database.PostgresConnection(connection).execute(
            "SELECT id FROM notes_items WHERE folder_id = ? AND content LIKE '# Notes%'",
            (1,),
        )
        self.assertIn("content LIKE '# Notes%%'", connection.query)
        self.assertIn("folder_id = %s", connection.query)

    def test_vercel_requires_remote_database_configuration(self) -> None:
        with mock.patch.dict(os.environ, {"VERCEL": "1", "DATABASE_URL": ""}):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL must be configured"):
                database.connect(Path("unused.db"))

    def test_vercel_signup_reports_missing_database_configuration(self) -> None:
        with mock.patch.dict(os.environ, {"VERCEL": "1", "DATABASE_URL": ""}):
            status, response = self._req("POST", "/api/auth/signup", {})
        self.assertEqual(status, 503)
        self.assertEqual(response.get("code"), "database_not_configured")

    def test_supabase_uploads_use_private_bucket_and_account_scoped_object_paths(self) -> None:
        class FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc_value, traceback):
                return None

            def read(self):
                return b""

        db_path = Path("data/users/example/planner.db")
        with mock.patch.dict(
            os.environ,
            {
                "DATABASE_URL": "postgresql://unused",
                "SUPABASE_URL": "https://project.supabase.co",
                "SUPABASE_SERVICE_ROLE_KEY": "server-only-key",
                "SUPABASE_STORAGE_BUCKET": "private-notes",
            },
        ):
            with mock.patch("file_storage.urlopen", return_value=FakeResponse()) as urlopen_mock:
                file_storage.save_upload(b"private note", "note.pdf", Path("uploads"), db_path)
                file_storage.delete_upload("note.pdf", Path("uploads"), db_path)

        upload_request = urlopen_mock.call_args_list[0].args[0]
        delete_request = urlopen_mock.call_args_list[1].args[0]
        object_key = f"{database.schema_for_path(db_path)}/note.pdf"
        self.assertIn(f"/object/private-notes/{object_key}", upload_request.full_url)
        self.assertEqual(upload_request.data, b"private note")
        self.assertEqual(upload_request.get_header("Authorization"), "Bearer server-only-key")
        self.assertEqual(delete_request.method, "DELETE")
        self.assertEqual(
            json.loads(delete_request.data),
            {"prefixes": [object_key]},
        )

    def test_vercel_entrypoint_exports_http_handler(self) -> None:
        self.assertTrue(issubclass(server.handler, server.BaseHTTPRequestHandler))
        self.assertTrue(issubclass(server.handler, server.PlannerHandler))

    def test_vercel_rate_limit_uses_validated_forwarded_client_ip(self) -> None:
        self.assertEqual(
            server.rate_limit_remote_address(
                "127.0.0.1",
                "203.0.113.14, 10.0.0.1",
                trusted_proxy=True,
            ),
            "203.0.113.14",
        )
        self.assertEqual(
            server.rate_limit_remote_address(
                "127.0.0.1",
                "not-an-ip",
                trusted_proxy=True,
            ),
            "127.0.0.1",
        )
        self.assertEqual(
            server.rate_limit_remote_address(
                "127.0.0.1",
                "203.0.113.14",
                trusted_proxy=False,
            ),
            "127.0.0.1",
        )

    def test_configured_data_directory_is_shared_by_auth_and_planner_databases(self) -> None:
        with tempfile.TemporaryDirectory() as data_dir:
            env = os.environ.copy()
            env["STUDYFLOW_DATA_DIR"] = data_dir
            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "from pathlib import Path; import auth, db; "
                        f"root = Path({data_dir!r}); "
                        "assert db.DEFAULT_DB_PATH == root / 'planner.db'; "
                        "assert db.UPLOADS_DIR == root / 'uploads'; "
                        "assert auth.DEFAULT_AUTH_DB_PATH == root / 'auth.db'"
                    ),
                ],
                check=False,
                capture_output=True,
                text=True,
                env=env,
            )
        self.assertEqual(result.returncode, 0, result.stderr)

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.db_path = tmp_path / "test_planner.db"
        self.auth_db_path = tmp_path / "test_auth.db"
        self.uploads_dir = tmp_path / "uploads"
        db.init_db(self.db_path)
        auth.init_auth_db(self.auth_db_path)
        self._seed_google_identity("test-user", "test-user-google@example.test")

        class TestHandler(server.PlannerHandler):
            db_path = self.db_path
            auth_db_path = self.auth_db_path
            uploads_dir = self.uploads_dir
            GOOGLE_CLIENT_ID = "test-client-id"
            EMAIL_AUTH_ENABLED = True

            def _verify_id_token(self, token: str, audience: str) -> dict[str, str | bool]:
                return {
                    "sub": token,
                    "email": f"{token}@example.test",
                    "name": token,
                    "picture": "",
                    "email_verified": True,
                }

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        self.port = self.httpd.server_address[1]
        TestHandler.server_port = self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def _seed_google_identity(self, google_sub: str, email: str) -> None:
        conn = database.connect(self.auth_db_path)
        try:
            conn.execute(
                """
                INSERT INTO google_identities (google_sub, email, subject, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (google_sub, email, google_sub, "2026-01-01T00:00:00"),
            )
            conn.commit()
        finally:
            conn.close()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def test_local_env_file_loads_settings_without_overriding_process_values(self) -> None:
        env_path = Path(self.tmp_dir.name) / ".env"
        env_path.write_text(
            "# local mail settings\n"
            "SMTP_HOST=smtp-relay.brevo.com\n"
            "SMTP_PASSWORD=pasted-key-with-#-character\n"
            "PROCESS_ONLY=file-value\n",
            encoding="utf-8",
        )
        with mock.patch.dict(os.environ, {"PROCESS_ONLY": "process-value"}, clear=True):
            server.load_local_env(env_path)
            self.assertEqual(os.environ["SMTP_HOST"], "smtp-relay.brevo.com")
            self.assertEqual(os.environ["SMTP_PASSWORD"], "pasted-key-with-#-character")
            self.assertEqual(os.environ["PROCESS_ONLY"], "process-value")

    def _req(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        token: str = "test-user",
    ) -> tuple[int, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Authorization": f"Bearer {token}"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req) as resp:
                raw = resp.read().decode("utf-8")
                return resp.status, json.loads(raw)
        except urllib.error.HTTPError as exc:
            try:
                raw = exc.read().decode("utf-8")
                return exc.code, json.loads(raw)
            finally:
                exc.close()

    def test_bootstrap_and_static_index(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/") as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("StudyFlow", html)

    def test_auth_config_exposes_google_sign_in_alongside_email_auth(self) -> None:
        handler = self.httpd.RequestHandlerClass
        with (
            mock.patch.object(handler, "GOOGLE_CLIENT_ID", ""),
            mock.patch.dict(os.environ, {"GOOGLE_CLIENT_ID": ""}),
        ):
            status, config = self._req("GET", "/api/auth/config")

        self.assertEqual(status, 200)
        self.assertEqual(config["client_id"], "")
        self.assertTrue(config["email_password_enabled"])
        self.assertTrue(config["password_recovery_enabled"])

        with (
            mock.patch.object(handler, "GOOGLE_CLIENT_ID", ""),
            mock.patch.dict(os.environ, {"GOOGLE_CLIENT_ID": "owned.apps.googleusercontent.com"}),
        ):
            status, configured = self._req("GET", "/api/auth/config")
        self.assertEqual(status, 200)
        self.assertEqual(configured["client_id"], "owned.apps.googleusercontent.com")

        status, boot = self._req("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(boot["subjects"]), 6)
        self.assertGreaterEqual(len(boot["timetable"]["slots"]), 5)
        self.assertTrue(any(f["name"] == "Start Here — Guide" for f in boot["folders"]))
        self.assertEqual(len(boot["timetable"]["cells"]), 1)
        self.assertEqual(boot["goals"], [])
        self.assertEqual(boot["todos"], [])
        self.assertEqual(boot["syllabus"], [])
        self.assertEqual(boot["mocks"], [])
        self.assertEqual(boot["study_stats"]["focus_streak_days"], 0)
        self.assertEqual(
            boot["study_stats"]["study_history"],
            [{"date": date.today().isoformat(), "duration_minutes": 0}],
        )

        status_g, guide = self._req("GET", "/api/guide")
        self.assertEqual(status_g, 200)
        self.assertIn("StudyFlow", guide["markdown"])

        status_p, preset_data = self._req("POST", "/api/preset", {"preset": "coding"})
        self.assertEqual(status_p, 200)
        self.assertTrue(any(s["name"] == "DSA & Algorithms" for s in preset_data["subjects"]))
        self.assertEqual(len(preset_data["timetable"]["cells"]), 1)
        self.assertEqual(preset_data["goals"], [])
        self.assertEqual(preset_data["todos"], [])

    def test_email_signup_logs_in_immediately_without_sending_verification(self) -> None:
        with mock.patch.object(server, "send_auth_email") as send_email:
            status, signup = self._req(
                "POST",
                "/api/auth/signup",
                {
                    "name": "Test User",
                    "email": "test-user@example.test",
                    "password": "correct horse battery",
                },
                token="",
            )
        self.assertEqual(status, 201)
        self.assertTrue(signup["token"].startswith("sf1_"))
        send_email.assert_not_called()

        self._req(
            "PUT",
            "/api/settings",
            {"workspace_title": "Email Planner"},
            token=signup["token"],
        )
        status, login = self._req(
            "POST",
            "/api/auth/login",
            {"email": "TEST-USER@example.test", "password": "correct horse battery"},
            token="",
        )
        self.assertEqual(status, 200)
        _, password_boot = self._req("GET", "/api/bootstrap", token=login["token"])
        self.assertEqual(password_boot["settings"]["workspace_title"], "Email Planner")

    def test_email_and_google_link_only_after_password_confirmation(self) -> None:
        status, signup = self._req(
            "POST",
            "/api/auth/signup",
            {
                "name": "Email User",
                "email": "email-google@example.test",
                "password": "correct horse battery",
            },
            token="",
        )
        self.assertEqual(status, 201)
        self._req(
            "PUT",
            "/api/settings",
            {"workspace_title": "One Shared Planner"},
            token=signup["token"],
        )

        status, result = self._req(
            "POST",
            "/api/auth/google-login",
            {"credential": "email-google"},
            token="",
        )
        self.assertEqual(status, 409)
        self.assertEqual(result["code"], "email_account_link_required")

        status, _ = self._req(
            "POST",
            "/api/auth/link-google",
            {"credential": "email-google", "password": "wrong password"},
            token="",
        )
        self.assertEqual(status, 401)

        status, linked = self._req(
            "POST",
            "/api/auth/link-google",
            {"credential": "email-google", "password": "correct horse battery"},
            token="",
        )
        self.assertEqual(status, 200)
        _, google_boot = self._req("GET", "/api/bootstrap", token=linked["token"])
        self.assertEqual(google_boot["settings"]["workspace_title"], "One Shared Planner")

        status, google_login = self._req(
            "POST",
            "/api/auth/google-login",
            {"credential": "email-google"},
            token="",
        )
        self.assertEqual(status, 200)
        _, password_boot = self._req(
            "GET",
            "/api/bootstrap",
            token=google_login["token"],
        )
        self.assertEqual(password_boot["settings"]["workspace_title"], "One Shared Planner")

    def test_google_login_requires_an_existing_account(self) -> None:
        status, response = self._req(
            "POST",
            "/api/auth/google-login",
            {"credential": "new-google-user"},
            token="",
        )

        self.assertEqual(status, 409)
        self.assertEqual(response["code"], "account_not_found")
        self.assertIn("Create an account with your email and a password first", response["error"])
        conn = database.connect(self.auth_db_path)
        try:
            identity = conn.execute(
                "SELECT 1 FROM google_identities WHERE google_sub = ?",
                ("new-google-user",),
            ).fetchone()
        finally:
            conn.close()
        self.assertIsNone(identity)

    def test_google_planner_can_add_password_signin(self) -> None:
        self._seed_google_identity("google-first", "google-first@example.test")
        status, google_login = self._req(
            "POST",
            "/api/auth/google-login",
            {"credential": "google-first"},
            token="",
        )
        self.assertEqual(status, 200)
        self._req(
            "PUT",
            "/api/settings",
            {"workspace_title": "Google Planner"},
            token=google_login["token"],
        )

        status, signup_error = self._req(
            "POST",
            "/api/auth/signup",
            {
                "name": "Google User",
                "email": "google-first@example.test",
                "password": "correct horse battery",
            },
            token="",
        )
        self.assertEqual(status, 409)
        self.assertEqual(signup_error["code"], "google_account_exists")

        status, linked = self._req(
            "POST",
            "/api/auth/link-email-password",
            {
                "credential": "google-first",
                "name": "Google User",
                "email": "google-first@example.test",
                "password": "correct horse battery",
            },
            token="",
        )
        self.assertEqual(status, 200)
        _, email_boot = self._req("GET", "/api/bootstrap", token=linked["token"])
        self.assertEqual(email_boot["settings"]["workspace_title"], "Google Planner")

        status, email_login = self._req(
            "POST",
            "/api/auth/login",
            {"email": "google-first@example.test", "password": "correct horse battery"},
            token="",
        )
        self.assertEqual(status, 200)
        _, restored = self._req("GET", "/api/bootstrap", token=email_login["token"])
        self.assertEqual(restored["settings"]["workspace_title"], "Google Planner")

    def test_password_sign_up_rejects_weak_passwords(self) -> None:
        with mock.patch.object(server, "send_auth_email") as send_email:
            status, result = self._req(
                "POST",
                "/api/auth/signup",
                {"name": "Test User", "email": "weak@example.test", "password": "short"},
                token="",
            )
        self.assertEqual(status, 400)
        self.assertIn("12 characters", result["error"])
        send_email.assert_not_called()

    def test_login_rate_limit_does_not_block_a_different_account_from_same_ip(self) -> None:
        email = f"repeated-{self.port}@example.test"
        for _ in range(10):
            status, _ = self._req(
                "POST",
                "/api/auth/login",
                {"email": email, "password": "incorrect-password"},
            )
            self.assertEqual(status, 401)

        status, body = self._req(
            "POST",
            "/api/auth/login",
            {"email": email, "password": "incorrect-password"},
        )
        self.assertEqual(status, 429)
        self.assertIn("account", body["error"])

        status, body = self._req(
            "POST",
            "/api/auth/login",
            {"email": f"first-attempt-{self.port}@example.test", "password": "incorrect-password"},
        )
        self.assertEqual(status, 401)
        self.assertEqual(body["error"], "Email or password is incorrect.")

    def test_email_auth_requires_smtp_and_a_secure_public_base_url(self) -> None:
        smtp_config = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM_EMAIL": "studyflow@example.test",
            "SMTP_USERNAME": "studyflow-smtp-user",
            "SMTP_PASSWORD": "test-smtp-password",
            "APP_BASE_URL": "http://studyflow.example.test",
        }
        with mock.patch.dict(os.environ, smtp_config, clear=True):
            self.assertFalse(server.email_delivery_configured())

        smtp_config["APP_BASE_URL"] = "https://studyflow.example.test"
        with mock.patch.dict(os.environ, smtp_config, clear=True):
            self.assertTrue(server.email_delivery_configured())

        smtp_config["APP_BASE_URL"] = "http://127.0.0.1:8000"
        with mock.patch.dict(os.environ, smtp_config, clear=True):
            self.assertTrue(server.email_delivery_configured())

    def test_support_pages_send_contact_and_bug_reports_to_configured_email(self) -> None:
        support_config = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM_EMAIL": "no-reply@example.test",
            "SMTP_USERNAME": "studyflow-smtp-user",
            "SMTP_PASSWORD": "test-smtp-password",
            "CONTACT_EMAIL": "support@example.test",
        }
        with mock.patch.dict(os.environ, support_config, clear=True):
            status, config = self._req("GET", "/api/support/config", token="")
            self.assertEqual(status, 200)
            self.assertTrue(config["form_enabled"])
            self.assertEqual(config["contact_email"], "support@example.test")

            with mock.patch.object(server, "send_auth_email") as send_email:
                status, result = self._req(
                    "POST",
                    "/api/support/contact",
                    {
                        "name": "StudyFlow User",
                        "email": "user@example.test",
                        "topic": "Account help",
                        "message": "I need help updating my timetable.",
                    },
                    token="",
                )
                self.assertEqual(status, 202)
                self.assertIn("sent", result["message"])
                self.assertEqual(send_email.call_args.args[0], "support@example.test")
                self.assertIn("I need help updating my timetable.", send_email.call_args.args[2])
                self.assertEqual(send_email.call_args.kwargs["reply_to"], "user@example.test")

                status, _ = self._req(
                    "POST",
                    "/api/support/bug",
                    {
                        "title": "Timer does not stop",
                        "description": "The timer kept running after I clicked stop.",
                        "steps": "Open the dashboard and click stop.",
                        "page": "Dashboard",
                        "email": "user@example.test",
                    },
                    token="",
                )
                self.assertEqual(status, 202)
                self.assertEqual(send_email.call_count, 2)
                self.assertIn("Timer does not stop", send_email.call_args.args[2])

                status, invalid = self._req(
                    "POST",
                    "/api/support/contact",
                    {
                        "name": "StudyFlow User",
                        "email": "not-an-email",
                        "topic": "General question",
                        "message": "Hello",
                    },
                    token="",
                )
                self.assertEqual(status, 400)
                self.assertIn("valid email", invalid["error"])
                self.assertEqual(send_email.call_count, 2)

        with mock.patch.dict(
            os.environ,
            {
                "SMTP_HOST": "smtp.example.test",
                "SMTP_FROM_EMAIL": "no-reply@example.test",
                "CONTACT_EMAIL": "support@example.test",
            },
            clear=True,
        ):
            status, config = self._req("GET", "/api/support/config", token="")
            self.assertEqual(status, 200)
            self.assertFalse(config["form_enabled"])
            self.assertEqual(
                config["missing_settings"],
                ["SMTP_USERNAME", "SMTP_PASSWORD"],
            )
            status, unavailable = self._req(
                "POST",
                "/api/support/contact",
                {
                    "name": "StudyFlow User",
                    "email": "user@example.test",
                    "topic": "General question",
                    "message": "Hello",
                },
                token="",
            )
            self.assertEqual(status, 503)
            self.assertIn("not configured", unavailable["error"])

    def test_support_email_errors_identify_smtp_authentication_failure(self) -> None:
        support_config = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM_EMAIL": "no-reply@example.test",
            "SMTP_USERNAME": "studyflow-smtp-user",
            "SMTP_PASSWORD": "test-smtp-password",
            "CONTACT_EMAIL": "support@example.test",
        }
        smtp_error = server.smtplib.SMTPAuthenticationError(535, b"credentials rejected")
        with mock.patch.dict(os.environ, support_config, clear=True):
            with mock.patch.object(server, "send_auth_email", side_effect=smtp_error):
                status, result = self._req(
                    "POST",
                    "/api/support/contact",
                    {
                        "name": "StudyFlow User",
                        "email": "user@example.test",
                        "topic": "General question",
                        "message": "Hello",
                    },
                    token="",
                )

        self.assertEqual(status, 502)
        self.assertEqual(result["code"], "smtp_auth_failed")
        self.assertIn("SMTP_USERNAME and SMTP_PASSWORD", result["error"])
        self.assertNotIn("credentials rejected", result["error"])

    def test_support_email_errors_identify_unverified_sender(self) -> None:
        support_config = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_FROM_EMAIL": "no-reply@example.test",
            "SMTP_USERNAME": "studyflow-smtp-user",
            "SMTP_PASSWORD": "test-smtp-password",
            "CONTACT_EMAIL": "support@example.test",
        }
        smtp_error = server.smtplib.SMTPSenderRefused(
            550, b"sender rejected", "no-reply@example.test"
        )
        with mock.patch.dict(os.environ, support_config, clear=True):
            with mock.patch.object(server, "send_auth_email", side_effect=smtp_error):
                status, result = self._req(
                    "POST",
                    "/api/support/contact",
                    {
                        "name": "StudyFlow User",
                        "email": "user@example.test",
                        "topic": "General question",
                        "message": "Hello",
                    },
                    token="",
                )

        self.assertEqual(status, 502)
        self.assertEqual(result["code"], "smtp_sender_rejected")
        self.assertIn("Verify that address as a sender", result["error"])

    def test_timetable_save_and_persistence(self) -> None:
        _, slot = self._req("POST", "/api/timetable/slots", {"label": "22:15 - 23:00"})
        _, boot = self._req("GET", "/api/bootstrap")
        subj_id = boot["subjects"][0]["id"]
        slots = boot["timetable"]["slots"]
        cells = boot["timetable"]["cells"] + [
            {"slot_id": slot["id"], "day_index": 0, "title": "Night Revision", "subject_id": subj_id}
        ]
        status, saved = self._req("PUT", "/api/timetable", {"slots": slots, "cells": cells})
        self.assertEqual(status, 200)
        self.assertTrue(
            any(c["slot_id"] == slot["id"] and c["title"] == "Night Revision" for c in saved["cells"])
        )

    def test_goals_and_todos_checkbox_flow(self) -> None:
        status, goal = self._req(
            "POST",
            "/api/goals",
            {"scope": "weekly", "title": "Finish Probability", "target_date": "2026-12-20"},
        )
        self.assertEqual(status, 201)
        self.assertEqual(goal["completed"], 0)

        _, toggled = self._req("PATCH", f"/api/goals/{goal['id']}", {"completed": True})
        self.assertEqual(toggled["completed"], 1)

        status, todo = self._req("POST", "/api/todos", {"title": "Solve 20 MCQs", "priority": "high"})
        self.assertEqual(status, 201)
        _, todo_done = self._req("PATCH", f"/api/todos/{todo['id']}", {"completed": True})
        self.assertEqual(todo_done["completed"], 1)

        self._req("POST", "/api/todos/clear-completed", {})
        _, boot = self._req("GET", "/api/bootstrap")
        self.assertFalse(any(t["completed"] == 1 for t in boot["todos"]))

    def test_folders_multipart_upload_and_cascade_cleanup(self) -> None:
        _, folder = self._req("POST", "/api/folders", {"name": "Optics Notes", "color": "#059669"})
        _, md = self._req(
            "POST",
            "/api/notes/markdown",
            {"folder_id": folder["id"], "title": "Lens Formula", "content": "# 1/f = 1/v - 1/u", "needs_revision": True},
        )
        self.assertEqual(md["item_type"], "markdown")

        # Multipart file upload
        boundary = "----CDSTestBoundary789"
        body = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="folder_id"\r\n\r\n{folder["id"]}\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="title"\r\n\r\nHandwritten Diagram\r\n'
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="repro.txt"\r\n'
            f"Content-Type: text/plain\r\n\r\n"
            f"Binary fission in Amoeba\r\n"
            f"--{boundary}--\r\n"
        ).encode("utf-8")

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/notes/upload",
            data=body,
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": "Bearer test-user",
            },
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 201)
            uploaded = json.loads(resp.read().decode("utf-8"))

        stored_file = self.uploads_dir / uploaded["stored_name"]
        self.assertTrue(stored_file.is_file())

        # Fetch uploaded file back via /api/files/<id>
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/api/files/{uploaded['id']}",
            headers={"Authorization": "Bearer test-user"},
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn(b"Amoeba", resp.read())

        # Deleting the folder must delete the file on disk too
        self._req("DELETE", f"/api/folders/{folder['id']}")
        self.assertFalse(stored_file.exists())

    def test_syllabus_revision_sessions_mocks_and_export(self) -> None:
        _, boot = self._req("GET", "/api/bootstrap")
        subj_id = boot["subjects"][0]["id"]

        _, topic = self._req("POST", "/api/syllabus", {"subject_id": subj_id, "chapter": "Logarithms"})
        _, revised = self._req("PATCH", f"/api/syllabus/{topic['id']}", {"action": "mark_revised"})
        self.assertEqual(revised["status"], "revised")
        self.assertEqual(revised["revision_stage"], 1)
        self.assertTrue(bool(revised["next_revision_date"]))

        status, sess = self._req("POST", "/api/sessions", {"subject_id": subj_id, "duration_minutes": 45})
        self.assertEqual(status, 201)
        self.assertEqual(sess["duration_minutes"], 45)
        self.assertEqual(sess["topic"], "")

        _, custom_sess = self._req(
            "POST",
            "/api/sessions",
            {"duration_minutes": 15, "topic": "Integration by parts"},
        )
        self.assertEqual(custom_sess["topic"], "Integration by parts")

        status, mock = self._req(
            "POST",
            "/api/mocks",
            {"title": "CDS Mock 10", "paper": "Full Mock", "score": 152, "max_marks": 300, "accuracy": 81},
        )
        self.assertEqual(status, 201)

        _, export_data = self._req("GET", "/api/export")
        self.assertIn("timetable_cells", export_data)
        self.assertIn("mock_tests", export_data)

    def test_api_requires_google_identity(self) -> None:
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/api/bootstrap")
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(req)
        self.assertEqual(error.exception.code, 401)
        error.exception.close()
        self.assertEqual(error.exception.code, 401)

    def test_google_accounts_have_separate_planner_data(self) -> None:
        _, subject = self._req("POST", "/api/subjects", {"name": "Private Subject", "color": "#123456"})

        self._seed_google_identity("other-user", "other-user@example.test")
        _, other_account = self._req("GET", "/api/bootstrap", token="other-user")
        self.assertFalse(any(item["name"] == "Private Subject" for item in other_account["subjects"]))

        _, original_account = self._req("GET", "/api/bootstrap")
        self.assertIn(subject["id"], [item["id"] for item in original_account["subjects"]])

    def test_legacy_demo_timer_entries_do_not_create_a_focus_streak(self) -> None:
        created_at = "2024-01-01T10:00:00"
        with db.get_connection(self.db_path) as conn:
            conn.execute("DELETE FROM settings WHERE key = 'legacy_sample_sessions_marked'")
            for offset, minutes in enumerate((50, 60, 80, 105, 120)):
                session_date = (date.today() - timedelta(days=4 - offset)).isoformat()
                conn.execute(
                    """
                    INSERT INTO study_sessions (duration_minutes, mode, session_date, created_at)
                    VALUES (?, 'focus', ?, ?)
                    """,
                    (minutes, session_date, created_at),
                )

        db.init_db(self.db_path)
        with db.get_connection(self.db_path) as conn:
            modes = [row["mode"] for row in conn.execute("SELECT mode FROM study_sessions").fetchall()]
            stats = db.get_study_stats(conn)
        self.assertEqual(modes, ["sample"] * 5)
        self.assertEqual(stats["focus_streak_days"], 0)

    def test_legacy_demo_planner_content_is_removed_without_deleting_custom_data(self) -> None:
        with db.get_connection(self.db_path) as conn:
            conn.execute("DELETE FROM settings WHERE key = 'legacy_demo_content_removed'")
            conn.execute("DELETE FROM timetable_cells")
            conn.execute(
                "INSERT INTO timetable_cells (slot_id, day_index, title) VALUES (1, 0, 'Morning Concept Reading')"
            )
            conn.execute(
                """
                INSERT INTO timetable_cells (slot_id, day_index, title, notes)
                VALUES (2, 6, 'Morning Concept Reading', 'My customized version')
                """
            )
            conn.execute(
                """
                INSERT INTO goals (scope, title, created_at)
                VALUES ('daily', 'Complete today''s core chapter notes', '2024-01-01')
                """
            )
            conn.execute(
                "INSERT INTO goals (scope, title, created_at) VALUES ('daily', 'My own goal', '2024-01-01')"
            )

        db.init_db(self.db_path)
        with db.get_connection(self.db_path) as conn:
            cells = [
                (row["title"], row["notes"])
                for row in conn.execute("SELECT title, notes FROM timetable_cells").fetchall()
            ]
            goals = [row["title"] for row in conn.execute("SELECT title FROM goals").fetchall()]
        self.assertEqual(cells, [("Morning Concept Reading", "My customized version")])
        self.assertEqual(goals, ["My own goal"])

    def test_legacy_demo_cleanup_adds_one_example_when_no_custom_timetable_remains(self) -> None:
        with db.get_connection(self.db_path) as conn:
            conn.execute("DELETE FROM settings WHERE key = 'legacy_demo_content_removed'")
            conn.execute("DELETE FROM timetable_cells")
            conn.execute(
                "INSERT INTO timetable_cells (slot_id, day_index, title) VALUES (1, 0, 'Morning Concept Reading')"
            )

        db.init_db(self.db_path)
        with db.get_connection(self.db_path) as conn:
            cells = [row["title"] for row in conn.execute("SELECT title FROM timetable_cells").fetchall()]
        self.assertEqual(cells, ["Example: Study Mathematics"])

    def test_timetable_streak_requires_all_sessions_and_focus_time_is_historic(self) -> None:
        _, boot = self._req("GET", "/api/bootstrap")
        day_index = (date.today().weekday()) % 7
        slots = boot["timetable"]["slots"][:2]
        cells = [
            {"slot_id": slots[0]["id"], "day_index": day_index, "title": "Session one", "subject_id": None},
            {"slot_id": slots[1]["id"], "day_index": day_index, "title": "Session two", "subject_id": None},
        ]
        self._req("PUT", "/api/timetable", {"slots": boot["timetable"]["slots"], "cells": cells})

        _, first = self._req(
            "POST",
            "/api/timetable/completions",
            {"slot_id": slots[0]["id"], "completed": True},
        )
        self.assertEqual(first["study_stats"]["schedule_streak_days"], 0)

        _, second = self._req(
            "POST",
            "/api/timetable/completions",
            {"slot_id": slots[1]["id"], "completed": True},
        )
        self.assertEqual(second["study_stats"]["schedule_streak_days"], 1)

        _, session = self._req(
            "POST",
            "/api/sessions",
            {"duration_minutes": 75, "mode": "focus"},
        )
        self.assertEqual(session["study_stats"]["focus_streak_days"], 1)
        today = date.today().isoformat()
        self.assertEqual(
            next(row["duration_minutes"] for row in session["study_stats"]["study_history"] if row["date"] == today),
            75,
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
