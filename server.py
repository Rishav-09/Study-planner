"""HTTP server and REST API for the CDS Study Planner web application."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import mimetypes
import os
import re
import socket
import smtplib
import ssl
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, unquote, urlparse

import auth
import database
import db
import file_storage
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2 import id_token

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
REVISION_INTERVALS = [1, 3, 7, 21, 30]
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB per uploaded note file
MAX_AUTH_BODY_BYTES = 16 * 1024
MAX_FEEDBACK_BODY_BYTES = 16 * 1024
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
DEFAULT_SUPPORT_NAME = "StudyFlow Support"
DEFAULT_CONTACT_EMAIL = "officalrishav7@gmail.com"
DEFAULT_CONTACT_PHONE = "9258136894"
_verified_token_cache: dict[str, tuple[float, dict[str, Any]]] = {}
_verified_token_lock = threading.Lock()
_user_storage_lock = threading.Lock()
_auth_rate_lock = threading.Lock()
_auth_rate_attempts: dict[tuple[str, str], list[float]] = {}


def load_local_env(path: Path = BASE_DIR / ".env") -> None:
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise RuntimeError(f"Unable to read {path.name}.") from exc

    for line_number, raw_line in enumerate(lines, start=1):
        line = raw_line.lstrip("\ufeff").strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise ValueError(f"Invalid {path.name} entry on line {line_number}; expected NAME=value.")
        name, value = line.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            raise ValueError(f"Invalid setting name in {path.name} on line {line_number}.")
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if name not in os.environ:
            os.environ[name] = value


load_local_env()


def verify_google_id_token(token: str, audience: str) -> dict[str, Any]:
    """Verify a Google ID token and cache its claims until it expires."""
    cache_key = hashlib.sha256(f"{audience}:{token}".encode("utf-8")).hexdigest()
    now = datetime.now().timestamp()
    with _verified_token_lock:
        for key, (expires_at, _) in list(_verified_token_cache.items()):
            if expires_at <= now:
                _verified_token_cache.pop(key, None)
        cached = _verified_token_cache.get(cache_key)
        if cached and cached[0] > now:
            return cached[1]

    claims = id_token.verify_oauth2_token(token, GoogleAuthRequest(), audience)
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise ValueError("Google token is missing its subject")
    profile = {
        "sub": subject,
        "email": str(claims.get("email", "")),
        "name": str(claims.get("name", "")),
        "picture": str(claims.get("picture", "")),
        "email_verified": claims.get("email_verified") is True,
    }
    expires_at = float(claims["exp"])
    with _verified_token_lock:
        _verified_token_cache[cache_key] = (expires_at, profile)
    return profile


def smtp_delivery_configured() -> bool:
    return not smtp_missing_settings()


def smtp_missing_settings() -> list[str]:
    missing = [
        name
        for name in ("SMTP_HOST", "SMTP_FROM_EMAIL", "SMTP_USERNAME", "SMTP_PASSWORD")
        if not os.environ.get(name, "").strip()
    ]
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError:
        return [*missing, "SMTP_PORT (must be a number from 1 to 65535)"]
    if not 1 <= port <= 65535:
        missing.append("SMTP_PORT (must be a number from 1 to 65535)")
    return missing


def email_delivery_configured() -> bool:
    base_url = os.environ.get("APP_BASE_URL", "").strip()
    parsed_base_url = urlparse(base_url)
    secure_base_url = parsed_base_url.scheme == "https" or (
        parsed_base_url.scheme == "http" and parsed_base_url.hostname in LOCAL_HOSTS
    )
    return bool(
        smtp_delivery_configured()
        and parsed_base_url.netloc
        and secure_base_url
        and not parsed_base_url.username
        and not parsed_base_url.password
        and not parsed_base_url.query
        and not parsed_base_url.fragment
    )


def support_contact_email() -> str:
    email = os.environ.get("CONTACT_EMAIL", DEFAULT_CONTACT_EMAIL).strip()
    try:
        return auth.normalize_email(email) if email else ""
    except ValueError:
        return ""


def support_contact_name() -> str:
    return os.environ.get("SUPPORT_NAME", DEFAULT_SUPPORT_NAME).strip() or DEFAULT_SUPPORT_NAME


def support_contact_phone() -> str:
    return os.environ.get("CONTACT_PHONE", DEFAULT_CONTACT_PHONE).strip()


def send_auth_email(recipient: str, subject: str, body: str, reply_to: str | None = None) -> None:
    host = os.environ.get("SMTP_HOST", "").strip()
    sender = os.environ.get("SMTP_FROM_EMAIL", "").strip()
    if not host or not sender:
        raise RuntimeError("Email delivery is not configured.")
    try:
        port = int(os.environ.get("SMTP_PORT", "587"))
    except ValueError as exc:
        raise RuntimeError("SMTP_PORT must be a valid port number.") from exc
    if not 1 <= port <= 65535:
        raise RuntimeError("SMTP_PORT must be between 1 and 65535.")

    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipient
    message["Subject"] = subject
    if reply_to:
        message["Reply-To"] = reply_to
    message.set_content(body)
    with smtplib.SMTP(host, port, timeout=15) as smtp:
        smtp.ehlo()
        smtp.starttls(context=ssl.create_default_context())
        smtp.ehlo()
        username = os.environ.get("SMTP_USERNAME", "").strip()
        password = os.environ.get("SMTP_PASSWORD", "")
        if username:
            smtp.login(username, password)
        smtp.send_message(message)


def allow_auth_attempt(
    remote_address: str,
    route: str,
    limit: int = 10,
    window_seconds: int = 900,
    identity: str | None = None,
) -> bool:
    now = time.monotonic()
    if identity is not None:
        identity_hash = hashlib.sha256(identity.strip().casefold().encode("utf-8")).hexdigest()
        route = f"{route}:{identity_hash}"
    key = (remote_address, route)
    with _auth_rate_lock:
        attempts = [item for item in _auth_rate_attempts.get(key, []) if now - item < window_seconds]
        if len(attempts) >= limit:
            _auth_rate_attempts[key] = attempts
            return False
        attempts.append(now)
        _auth_rate_attempts[key] = attempts
        if len(_auth_rate_attempts) > 5000:
            for old_key, old_attempts in list(_auth_rate_attempts.items()):
                if not old_attempts or now - old_attempts[-1] >= window_seconds:
                    _auth_rate_attempts.pop(old_key, None)
    return True


def rate_limit_remote_address(
    remote_address: str,
    forwarded_for: str = "",
    *,
    trusted_proxy: bool = False,
) -> str:
    if trusted_proxy:
        candidate = forwarded_for.split(",", 1)[0].strip()
        try:
            return str(ipaddress.ip_address(candidate))
        except ValueError:
            pass
    return remote_address or "unknown"


def get_lan_ip() -> str:
    """Best-effort detection of the machine's local network IP for mobile access."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("10.255.255.255", 1))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def sanitize_filename(name: str) -> str:
    """Keep filename safe for disk storage without path traversal."""
    clean = Path(name).name
    clean = re.sub(r"[^A-Za-z0-9._-]+", "_", clean).strip("._")
    return clean or "note_file"


def parse_multipart_form(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """Parse multipart/form-data cleanly using stdlib email.parser (Python 3.14 safe)."""
    header_block = f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("utf-8")
    msg = BytesParser(policy=email_default_policy).parsebytes(header_block + body)
    fields: dict[str, str] = {}
    files: dict[str, dict[str, Any]] = {}
    if not msg.is_multipart():
        return fields, files
    for part in msg.iter_parts():
        disp = part.get("Content-Disposition", "")
        if "form-data" not in disp:
            continue
        name = part.get_param("name", header="Content-Disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename is not None:
            files[name] = {
                "filename": filename,
                "content_type": part.get_content_type() or "application/octet-stream",
                "data": payload,
            }
        else:
            fields[name] = payload.decode("utf-8", errors="replace")
    return fields, files


def next_revision(stage: int) -> tuple[int, str]:
    """Advance spaced repetition stage and compute next revision date."""
    idx = min(stage, len(REVISION_INTERVALS) - 1)
    days = REVISION_INTERVALS[idx]
    next_date = (date.today() + timedelta(days=days)).isoformat()
    return stage + 1, next_date


class PlannerHandler(BaseHTTPRequestHandler):
    """Handles static file serving and REST API requests."""

    db_path: Path = db.DEFAULT_DB_PATH
    auth_db_path: Path = auth.DEFAULT_AUTH_DB_PATH
    uploads_dir: Path = db.UPLOADS_DIR
    server_port: int = 8000
    GOOGLE_CLIENT_ID: str = ""
    EMAIL_AUTH_ENABLED: bool | None = None

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep terminal output clean and concise
        return

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_error_json(self, status: int, message: str, code: str | None = None) -> None:
        payload = {"error": message}
        if code:
            payload["code"] = code
        self._send_json(status, payload)

    def _rate_limit_remote_address(self) -> str:
        remote_address = self.client_address[0] if self.client_address else "unknown"
        return rate_limit_remote_address(
            remote_address,
            self.headers.get("x-forwarded-for", ""),
            trusted_proxy=os.environ.get("VERCEL") == "1",
        )

    def _read_json_body(self, max_bytes: int | None = None) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid Content-Length")
            return None
        if max_bytes is not None and length > max_bytes:
            self._send_error_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request body is too large.")
            return None
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                self._send_error_json(HTTPStatus.BAD_REQUEST, "JSON body must be an object")
                return None
            return data
        except (UnicodeDecodeError, json.JSONDecodeError):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Malformed JSON payload")
            return None

    def _authenticate_api(self, path: str) -> bool:
        if not path.startswith("/api/") or path in ("/api/auth/config", "/api/support/config"):
            return True

        authorization = self.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            self._send_error_json(HTTPStatus.UNAUTHORIZED, "Sign in to access your planner.")
            return False

        token = token.strip()
        if token.startswith("sf1_"):
            profile = auth.authenticate_session(token, self.auth_db_path)
            if not profile:
                self._send_error_json(HTTPStatus.UNAUTHORIZED, "Your sign-in has expired. Please sign in again.")
                return False
        else:
            client_id = self._google_client_id()
            if not client_id:
                self._send_error_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "Google sign-in is not configured. Set GOOGLE_CLIENT_ID on the server.",
                )
                return False
            try:
                profile = self._verify_id_token(token, client_id)
                profile["sub"] = auth.resolve_google_identity(profile, self.auth_db_path)
            except auth.GoogleAccountNotFoundError as exc:
                self._send_error_json(HTTPStatus.UNAUTHORIZED, str(exc), "account_not_found")
                return False
            except auth.GoogleEmailLinkRequired as exc:
                self._send_error_json(
                    HTTPStatus.CONFLICT,
                    str(exc),
                    "email_account_link_required",
                )
                return False
            except (ValueError, GoogleAuthError):
                self._send_error_json(HTTPStatus.UNAUTHORIZED, "Your Google sign-in has expired. Please sign in again.")
                return False
        self.user_profile = profile
        self.db_path, self.uploads_dir = self._user_storage(profile["sub"])
        return True

    def _email_auth_enabled(self) -> bool:
        if self.EMAIL_AUTH_ENABLED is not None:
            return self.EMAIL_AUTH_ENABLED
        return email_delivery_configured()

    def _google_client_id(self) -> str:
        return self.GOOGLE_CLIENT_ID or os.environ.get("GOOGLE_CLIENT_ID", "").strip()

    def _auth_base_url(self) -> str:
        configured = os.environ.get("APP_BASE_URL", "").strip().rstrip("/")
        if configured:
            parsed = urlparse(configured)
            if (
                not parsed.netloc
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
                or not (
                    parsed.scheme == "https"
                    or parsed.scheme == "http" and parsed.hostname in LOCAL_HOSTS
                )
            ):
                raise RuntimeError("APP_BASE_URL must use HTTPS outside local development.")
            return configured
        return f"http://127.0.0.1:{self.server_port}"

    def _require_auth_database(self) -> bool:
        if os.environ.get("VERCEL") == "1" and not database.postgres_enabled():
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Configure DATABASE_URL for this Vercel deployment before signing in.",
                "database_not_configured",
            )
            return False
        return True

    def _verify_id_token(self, token: str, audience: str) -> dict[str, Any]:
        return verify_google_id_token(token, audience)

    def _parse_activity_date(self, value: Any) -> date | None:
        if value in (None, ""):
            return date.today()
        try:
            parsed = date.fromisoformat(str(value))
        except ValueError:
            return None
        if parsed.isoformat() != str(value) or abs((parsed - date.today()).days) > 1:
            return None
        return parsed

    def _user_storage(self, subject: str) -> tuple[Path, Path]:
        owner_hash = hashlib.sha256(subject.encode("utf-8")).hexdigest()
        legacy_path = Path(self.db_path)
        if database.postgres_enabled():
            user_dir = legacy_path.parent / "users" / owner_hash
            user_db = user_dir / "planner.db"
            with _user_storage_lock:
                if not db.is_initialized(user_db):
                    db.init_db(user_db)
            return user_db, user_dir / "uploads"

        with db.get_connection(legacy_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT value FROM settings WHERE key = 'auth_owner_hash'").fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES ('auth_owner_hash', ?)",
                    (owner_hash,),
                )
                row = {"value": owner_hash}

        if row["value"] == owner_hash:
            return legacy_path, Path(self.uploads_dir)

        user_dir = legacy_path.parent / "users" / owner_hash
        user_db = user_dir / "planner.db"
        with _user_storage_lock:
            if not user_db.exists():
                db.init_db(user_db)
        return user_db, user_dir / "uploads"

    def _serve_static(self, rel_path: str) -> None:
        target = (STATIC_DIR / rel_path.lstrip("/")).resolve()
        if not str(target).startswith(str(STATIC_DIR.resolve())) or not target.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, "Static file not found")
            return
        mime, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            mime = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            mime = "text/html; charset=utf-8"
        content = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    # ------------------------------------------------------------------ GET --
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/":
            self._serve_static("index.html")
            return
        if path == "/api/auth/config":
            self._send_json(
                HTTPStatus.OK,
                {
                    "client_id": self._google_client_id(),
                    "email_password_enabled": True,
                    "password_recovery_enabled": self._email_auth_enabled(),
                },
            )
            return
        if path == "/api/support/config":
            contact_email = support_contact_email()
            missing_settings = smtp_missing_settings()
            if not contact_email:
                missing_settings.append("CONTACT_EMAIL")
            self._send_json(
                HTTPStatus.OK,
                {
                    "support_name": support_contact_name(),
                    "contact_email": contact_email,
                    "contact_phone": support_contact_phone(),
                    "missing_settings": missing_settings,
                    "form_enabled": not missing_settings,
                },
            )
            return
        if not self._authenticate_api(path):
            return
        if path.startswith("/api/files/"):
            self._handle_get_file(path, parsed.query)
            return
        if path == "/api/bootstrap":
            today_value = parse_qs(parsed.query).get("today", [None])[0]
            local_today = self._parse_activity_date(today_value)
            if local_today is None:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid local date")
                return
            self._handle_bootstrap(local_today)
            return
        if path == "/api/guide":
            guide_path = BASE_DIR / "GUIDE.md"
            text = guide_path.read_text(encoding="utf-8") if guide_path.is_file() else "# StudyFlow Guide\nWelcome!"
            self._send_json(HTTPStatus.OK, {"markdown": text})
            return
        if path == "/api/export":
            snapshot = db.export_all_data(self.db_path)
            raw = json.dumps(snapshot, indent=2).encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="studyflow-planner-backup.json"')
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if not path.startswith("/api/"):
            self._serve_static(path)
            return
        self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def _handle_bootstrap(self, local_today: date | None = None) -> None:
        local_today = local_today or date.today()
        cutoff = (local_today - timedelta(days=13)).isoformat()
        with db.get_connection(self.db_path) as conn:
            account_started = db.get_account_started_date(conn, local_today)
            bootstrap_queries = [
                ("SELECT key, value FROM settings", ()),
                ("SELECT * FROM subjects ORDER BY sort_order, id", ()),
                ("SELECT * FROM timetable_slots ORDER BY sort_order, id", ()),
                ("SELECT * FROM timetable_cells", ()),
                ("SELECT * FROM goals ORDER BY completed ASC, id DESC", ()),
                ("SELECT * FROM todos ORDER BY completed ASC, id DESC", ()),
                ("SELECT * FROM note_folders ORDER BY name COLLATE NOCASE", ()),
                ("SELECT * FROM notes_items ORDER BY updated_at DESC, id DESC", ()),
                ("SELECT * FROM syllabus_topics ORDER BY subject_id, id", ()),
                (
                    "SELECT * FROM study_sessions WHERE session_date >= ? ORDER BY session_date ASC, id ASC",
                    (cutoff,),
                ),
                ("SELECT * FROM mock_tests ORDER BY test_date ASC, id ASC", ()),
                (
                    "SELECT slot_id FROM timetable_completions WHERE activity_date = ?",
                    (local_today.isoformat(),),
                ),
            ]
            query_cursors = (
                conn.execute_batch(bootstrap_queries)
                if isinstance(conn, database.PostgresConnection)
                else [conn.execute(query, params) for query, params in bootstrap_queries]
            )
            (
                settings_rows,
                subject_rows,
                slot_rows,
                cell_rows,
                goal_rows,
                todo_rows,
                folder_rows,
                note_rows,
                syllabus_rows,
                session_rows,
                mock_rows,
                completed_slot_rows,
            ) = [cursor.fetchall() for cursor in query_cursors]
            settings = {row["key"]: row["value"] for row in settings_rows}
            subjects = db.rows_to_dicts(subject_rows)
            slots = db.rows_to_dicts(slot_rows)
            cells = db.rows_to_dicts(cell_rows)
            goals = db.rows_to_dicts(goal_rows)
            todos = db.rows_to_dicts(todo_rows)
            folders = db.rows_to_dicts(folder_rows)
            notes = db.rows_to_dicts(note_rows)
            syllabus = db.rows_to_dicts(syllabus_rows)
            sessions = db.rows_to_dicts(session_rows)
            mocks = db.rows_to_dicts(mock_rows)
            completed_slots = [row["slot_id"] for row in completed_slot_rows]
            stats = db.get_study_stats(conn, local_today, account_started)

        self._send_json(
            HTTPStatus.OK,
            {
                "settings": settings,
                "subjects": subjects,
                "timetable": {"slots": slots, "cells": cells},
                "goals": goals,
                "todos": todos,
                "folders": folders,
                "notes": notes,
                "syllabus": syllabus,
                "sessions": sessions,
                "mocks": mocks,
                "completed_timetable_slots": completed_slots,
                "study_stats": stats,
                "account_started_date": account_started.isoformat(),
                "user": {
                    "name": self.user_profile.get("name", ""),
                    "email": self.user_profile.get("email", ""),
                    "picture": self.user_profile.get("picture", ""),
                },
                "server": {
                    "lan_url": f"http://{get_lan_ip()}:{self.server_port}",
                    "local_url": f"http://127.0.0.1:{self.server_port}",
                },
            },
        )

    def _handle_get_file(self, path: str, query: str) -> None:
        try:
            note_id = int(path.split("/api/files/")[1])
        except (IndexError, ValueError):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid file ID")
            return

        with db.get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT file_name, stored_name, mime_type, item_type FROM notes_items WHERE id = ?",
                (note_id,),
            ).fetchone()
        if not row or row["item_type"] != "file" or not row["stored_name"]:
            self._send_error_json(HTTPStatus.NOT_FOUND, "File note not found")
            return

        try:
            data = file_storage.read_upload(
                row["stored_name"], self.uploads_dir, self.db_path
            )
        except FileNotFoundError:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Stored file is missing")
            return
        except RuntimeError:
            logging.exception("Could not read an uploaded note file")
            self._send_error_json(HTTPStatus.BAD_GATEWAY, "File storage is unavailable")
            return

        params = parse_qs(query)
        disp_type = "attachment" if params.get("download") == ["1"] else "inline"
        safe_name = row["file_name"].replace('"', "")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", row["mime_type"] or "application/octet-stream")
        self.send_header("Content-Disposition", f'{disp_type}; filename="{safe_name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _delete_stored_upload(self, stored_name: str) -> bool:
        try:
            file_storage.delete_upload(
                stored_name, self.uploads_dir, self.db_path
            )
        except RuntimeError:
            logging.exception("Could not delete an uploaded note file")
            self._send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, "File storage is unavailable")
            return False
        return True

    # ----------------------------------------------------------------- POST --
    def do_POST(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)

        if path in ("/api/support/contact", "/api/support/bug"):
            remote_address = self._rate_limit_remote_address()
            if not allow_auth_attempt(remote_address, path, limit=5):
                self._send_error_json(HTTPStatus.TOO_MANY_REQUESTS, "Too many messages. Please wait and try again.")
                return
            body = self._read_json_body(MAX_FEEDBACK_BODY_BYTES)
            if body is None:
                return
            self._handle_support_message(path, body)
            return

        if path == "/api/auth/login":
            if not self._require_auth_database():
                return
            body = self._read_json_body(MAX_AUTH_BODY_BYTES)
            if body is None:
                return
            remote_address = self._rate_limit_remote_address()
            email = body.get("email")
            identity = email if isinstance(email, str) else ""
            if not allow_auth_attempt(remote_address, path, limit=60):
                self._send_error_json(HTTPStatus.TOO_MANY_REQUESTS, "Too many login requests from this network. Please wait and try again.")
                return
            if not allow_auth_attempt(remote_address, path, limit=10, identity=identity):
                self._send_error_json(HTTPStatus.TOO_MANY_REQUESTS, "Too many attempts for this account. Please wait and try again.")
                return
            self._handle_public_auth(path, body)
            return

        if path in {
            "/api/auth/signup",
            "/api/auth/verify",
            "/api/auth/forgot-password",
            "/api/auth/reset-password",
            "/api/auth/google-login",
            "/api/auth/link-google",
            "/api/auth/link-email-password",
        }:
            if not self._require_auth_database():
                return
            remote_address = self._rate_limit_remote_address()
            if not allow_auth_attempt(remote_address, path, limit=5):
                self._send_error_json(HTTPStatus.TOO_MANY_REQUESTS, "Too many attempts. Please wait and try again.")
                return
            body = self._read_json_body(MAX_AUTH_BODY_BYTES)
            if body is None:
                return
            self._handle_public_auth(path, body)
            return

        if not self._authenticate_api(path):
            return
        if path == "/api/notes/upload":
            self._handle_upload_note()
            return

        body = self._read_json_body()
        if body is None:
            return

        if path == "/api/subjects":
            self._create_subject(body)
        elif path == "/api/auth/logout":
            authorization = self.headers.get("Authorization", "")
            _, _, token = authorization.partition(" ")
            auth.revoke_session(token.strip(), self.auth_db_path)
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path == "/api/timetable/slots":
            self._create_slot(body)
        elif path == "/api/goals":
            self._create_goal(body)
        elif path == "/api/todos":
            self._create_todo(body)
        elif path == "/api/todos/clear-completed":
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM todos WHERE completed = 1")
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path == "/api/folders":
            self._create_folder(body)
        elif path == "/api/notes/markdown":
            self._create_markdown_note(body)
        elif path == "/api/syllabus":
            self._create_syllabus_topic(body)
        elif path == "/api/sessions":
            self._create_session(body)
        elif path == "/api/timetable/completions":
            self._set_timetable_completion(body)
        elif path == "/api/mocks":
            self._create_mock(body)
        elif path == "/api/preset":
            preset = str(body.get("preset", "general")).strip()
            if preset not in ("general", "competitive", "coding", "blank"):
                self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid preset name")
                return
            local_today = self._parse_activity_date(body.get("today"))
            if local_today is None:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid local date")
                return
            with db.get_connection(self.db_path) as conn:
                stored_files = conn.execute(
                    "SELECT stored_name FROM notes_items WHERE item_type = 'file' AND stored_name != ''"
                ).fetchall()
            for stored_file in stored_files:
                if not self._delete_stored_upload(stored_file["stored_name"]):
                    return
            db.apply_preset(preset, self.db_path)
            self._handle_bootstrap(local_today)
        else:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found")

    def _send_auth_link(self, recipient: str, token: str, query_key: str, purpose: str) -> None:
        link = f"{self._auth_base_url()}/?{query_key}={quote(token)}"
        send_auth_email(
            recipient,
            f"StudyFlow {purpose}",
            (
                f"Use this link to {purpose.lower()} for StudyFlow:\n\n{link}\n\n"
                "If you did not request this, you can ignore this message."
            ),
        )

    def _handle_public_auth(self, path: str, body: dict[str, Any]) -> None:
        if path in {
            "/api/auth/google-login",
            "/api/auth/link-google",
            "/api/auth/link-email-password",
        }:
            credential = body.get("credential")
            if not isinstance(credential, str) or not credential:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "Google sign-in credential is required.")
                return
            try:
                profile = self._verify_id_token(credential, self._google_client_id())
            except (ValueError, GoogleAuthError):
                self._send_error_json(HTTPStatus.UNAUTHORIZED, "Google sign-in could not be verified.")
                return

            try:
                if path == "/api/auth/google-login":
                    profile["sub"] = auth.resolve_google_identity(profile, self.auth_db_path)
                elif path == "/api/auth/link-google":
                    linked = auth.link_google_to_email_account(
                        profile,
                        str(body.get("password", "")),
                        self.auth_db_path,
                    )
                    if not linked:
                        self._send_error_json(HTTPStatus.UNAUTHORIZED, "Email or password is incorrect.")
                        return
                    profile = linked
                else:
                    profile = auth.link_email_password_to_google(
                        profile,
                        str(body.get("name", "")),
                        str(body.get("password", "")),
                        self.auth_db_path,
                        expected_email=str(body.get("email", "")),
                    )
            except auth.GoogleEmailLinkRequired as exc:
                self._send_error_json(
                    HTTPStatus.CONFLICT,
                    str(exc),
                    "email_account_link_required",
                )
                return
            except auth.GoogleAccountNotFoundError as exc:
                self._send_error_json(
                    HTTPStatus.CONFLICT,
                    str(exc),
                    "account_not_found",
                )
                return
            except auth.EmailAccountExistsError as exc:
                self._send_error_json(HTTPStatus.CONFLICT, str(exc), "email_account_exists")
                return
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return

            token = auth.issue_session(profile, self.auth_db_path)
            self._send_json(HTTPStatus.OK, {"token": token, "user": profile})
            return

        if path == "/api/auth/signup":
            try:
                profile = auth.create_email_account(
                    str(body.get("email", "")),
                    str(body.get("name", "")),
                    str(body.get("password", "")),
                    self.auth_db_path,
                )
            except auth.EmailAccountExistsError as exc:
                self._send_error_json(HTTPStatus.CONFLICT, str(exc), "email_account_exists")
                return
            except auth.GoogleAccountExistsError as exc:
                self._send_error_json(HTTPStatus.CONFLICT, str(exc), "google_account_exists")
                return
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return
            token = auth.issue_session(profile, self.auth_db_path)
            self._send_json(HTTPStatus.CREATED, {"token": token, "user": profile})
            return

        if path == "/api/auth/login":
            try:
                profile = auth.authenticate_password(
                    str(body.get("email", "")),
                    str(body.get("password", "")),
                    self.auth_db_path,
                )
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return
            if not profile:
                self._send_error_json(HTTPStatus.UNAUTHORIZED, "Email or password is incorrect.")
                return
            token = auth.issue_session(profile, self.auth_db_path)
            self._send_json(HTTPStatus.OK, {"token": token, "user": profile})
            return

        if path == "/api/auth/verify":
            if not auth.verify_email_token(str(body.get("token", "")), self.auth_db_path):
                self._send_error_json(HTTPStatus.BAD_REQUEST, "This verification link is invalid or has expired.")
                return
            self._send_json(HTTPStatus.OK, {"message": "Email verified. You can now sign in."})
            return

        if path == "/api/auth/forgot-password":
            if not self._email_auth_enabled():
                self._send_error_json(
                    HTTPStatus.SERVICE_UNAVAILABLE,
                    "Password recovery is unavailable until SMTP is configured.",
                )
                return
            try:
                email = auth.normalize_email(str(body.get("email", "")))
                token = auth.create_password_reset_token(email, self.auth_db_path)
                if token:
                    self._send_auth_link(email, token, "reset_password", "Reset your password")
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return
            except (OSError, RuntimeError, smtplib.SMTPException):
                self._send_error_json(
                    HTTPStatus.BAD_GATEWAY,
                    "We could not send the password reset email. Please try again later.",
                )
                return
            self._send_json(
                HTTPStatus.ACCEPTED,
                {"message": "If an account exists for that email, a reset link has been sent."},
            )
            return

        if path == "/api/auth/reset-password":
            try:
                reset = auth.reset_password(
                    str(body.get("token", "")),
                    str(body.get("password", "")),
                    self.auth_db_path,
                )
            except ValueError as exc:
                self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
                return
            if not reset:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "This password reset link is invalid or has expired.")
                return
            self._send_json(HTTPStatus.OK, {"message": "Password changed. Please sign in again."})

    @staticmethod
    def _feedback_text(
        body: dict[str, Any],
        field: str,
        label: str,
        max_length: int,
        required: bool = True,
    ) -> str:
        value = body.get(field, "")
        if not isinstance(value, str):
            raise ValueError(f"{label} must be text.")
        value = value.strip()
        if required and not value:
            raise ValueError(f"{label} is required.")
        if len(value) > max_length:
            raise ValueError(f"{label} must be {max_length} characters or fewer.")
        return value

    def _handle_support_message(self, path: str, body: dict[str, Any]) -> None:
        recipient = support_contact_email()
        if not recipient or not smtp_delivery_configured():
            self._send_error_json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "Support forms are not configured yet. Please try again later.",
            )
            return

        try:
            name = self._feedback_text(body, "name", "Name", 100, required=path.endswith("/contact"))
            email = self._feedback_text(body, "email", "Email address", 254, required=path.endswith("/contact"))
            if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
                raise ValueError("Enter a valid email address.")

            if path.endswith("/contact"):
                topic = self._feedback_text(body, "topic", "Topic", 80)
                if topic not in {"General question", "Account help", "Suggestion", "Other"}:
                    raise ValueError("Choose a valid message topic.")
                message = self._feedback_text(body, "message", "Message", 5000)
                subject = "StudyFlow contact message"
                content = f"Contact form message\nName: {name}\nReply email: {email}\nTopic: {topic}\n\n{message}"
            else:
                title = self._feedback_text(body, "title", "Issue summary", 160)
                page = self._feedback_text(body, "page", "Area", 80, required=False)
                description = self._feedback_text(body, "description", "What happened", 5000)
                steps = self._feedback_text(body, "steps", "Steps to reproduce", 5000, required=False)
                subject = "StudyFlow bug report"
                content = (
                    f"Bug report\nSummary: {title}\nReported by: {name or 'Not provided'}"
                    f"\nReply email: {email or 'Not provided'}\nArea: {page or 'Not provided'}"
                    f"\n\nWhat happened:\n{description}\n\nSteps to reproduce:\n{steps or 'Not provided'}"
                )
        except ValueError as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, str(exc))
            return

        try:
            send_auth_email(recipient, subject, content, reply_to=email or None)
        except smtplib.SMTPAuthenticationError as exc:
            logging.warning("Support email delivery failed: SMTP authentication rejected (code %s)", exc.smtp_code)
            self._send_error_json(
                HTTPStatus.BAD_GATEWAY,
                "The email provider rejected the SMTP login. Check SMTP_USERNAME and SMTP_PASSWORD on the server, then restart it.",
                "smtp_auth_failed",
            )
            return
        except smtplib.SMTPSenderRefused as exc:
            logging.warning("Support email delivery failed: sender rejected (code %s)", exc.smtp_code)
            self._send_error_json(
                HTTPStatus.BAD_GATEWAY,
                "The email provider rejected SMTP_FROM_EMAIL. Verify that address as a sender in your email provider, then restart the server.",
                "smtp_sender_rejected",
            )
            return
        except smtplib.SMTPRecipientsRefused:
            logging.warning("Support email delivery failed: configured recipient rejected")
            self._send_error_json(
                HTTPStatus.BAD_GATEWAY,
                "The email provider rejected CONTACT_EMAIL. Check that the support address is correct and can receive mail.",
                "smtp_recipient_rejected",
            )
            return
        except (OSError, RuntimeError, smtplib.SMTPException) as exc:
            code = getattr(exc, "smtp_code", None)
            logging.warning(
                "Support email delivery failed: %s (SMTP code %s)",
                type(exc).__name__,
                code if isinstance(code, int) else "unavailable",
            )
            self._send_error_json(
                HTTPStatus.BAD_GATEWAY,
                "The email provider could not deliver your message. Check the server's SMTP host and port, confirm the sender is approved, and review the server console for the SMTP error code.",
                "smtp_delivery_failed",
            )
            return
        self._send_json(HTTPStatus.ACCEPTED, {"message": "Thanks — your message has been sent."})

    # ------------------------------------------------------------------ PUT --
    def do_PUT(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if not self._authenticate_api(path):
            return
        body = self._read_json_body()
        if body is None:
            return

        if path == "/api/settings":
            with db.get_connection(self.db_path) as conn:
                for key in ("workspace_title", "exam_name", "exam_date", "theme", "has_seen_guide"):
                    if key in body:
                        conn.execute(
                            "INSERT INTO settings (key, value) VALUES (?, ?) "
                            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                            (key, str(body[key])),
                        )
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path == "/api/timetable":
            self._save_timetable(body)
        else:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found")

    # ---------------------------------------------------------------- PATCH --
    def do_PATCH(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if not self._authenticate_api(path):
            return
        body = self._read_json_body()
        if body is None:
            return

        if path.startswith("/api/goals/"):
            self._update_goal(path, body)
        elif path.startswith("/api/todos/"):
            self._update_todo(path, body)
        elif path.startswith("/api/folders/"):
            self._update_folder(path, body)
        elif path.startswith("/api/notes/"):
            self._update_note(path, body)
        elif path.startswith("/api/syllabus/"):
            self._update_syllabus_topic(path, body)
        else:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found")

    # ------------------------------- DELETE ----------------------------------
    def do_DELETE(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        if not self._authenticate_api(path):
            return
        item_id = self._parse_trailing_id(path)
        if item_id is None:
            return

        if path.startswith("/api/subjects/"):
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM subjects WHERE id = ?", (item_id,))
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path.startswith("/api/timetable/slots/"):
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM timetable_slots WHERE id = ?", (item_id,))
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path.startswith("/api/goals/"):
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM goals WHERE id = ?", (item_id,))
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path.startswith("/api/todos/"):
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM todos WHERE id = ?", (item_id,))
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path.startswith("/api/folders/"):
            self._delete_folder(item_id)
        elif path.startswith("/api/notes/"):
            self._delete_note(item_id)
        elif path.startswith("/api/syllabus/"):
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM syllabus_topics WHERE id = ?", (item_id,))
            self._send_json(HTTPStatus.OK, {"ok": True})
        elif path.startswith("/api/mocks/"):
            with db.get_connection(self.db_path) as conn:
                conn.execute("DELETE FROM mock_tests WHERE id = ?", (item_id,))
            self._send_json(HTTPStatus.OK, {"ok": True})
        else:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found")

    # ---------------------------- Handlers -----------------------------------
    def _parse_trailing_id(self, path: str) -> int | None:
        try:
            return int(path.rstrip("/").split("/")[-1])
        except ValueError:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid resource ID")
            return None

    def _create_subject(self, body: dict[str, Any]) -> None:
        name = str(body.get("name", "")).strip()
        color = str(body.get("color", "#2563eb")).strip() or "#2563eb"
        bg_tint = str(body.get("bg_tint", "#dbeafe")).strip() or "#dbeafe"
        if not name:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Subject name is required")
            return
        try:
            with db.get_connection(self.db_path) as conn:
                max_order = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), 0) AS max_order FROM subjects"
                ).fetchone()["max_order"]
                cur = conn.execute(
                    "INSERT INTO subjects (name, color, bg_tint, sort_order) VALUES (?, ?, ?, ?)",
                    (name, color, bg_tint, max_order + 1),
                )
                row = dict(conn.execute("SELECT * FROM subjects WHERE id = ?", (cur.lastrowid,)).fetchone())
            self._send_json(HTTPStatus.CREATED, row)
        except Exception as exc:
            self._send_error_json(HTTPStatus.BAD_REQUEST, f"Could not create subject: {exc}")

    def _create_slot(self, body: dict[str, Any]) -> None:
        label = str(body.get("label", "")).strip()
        if not label:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Slot label is required")
            return
        with db.get_connection(self.db_path) as conn:
            max_order = conn.execute(
                "SELECT COALESCE(MAX(sort_order), 0) AS max_order FROM timetable_slots"
            ).fetchone()["max_order"]
            cur = conn.execute(
                "INSERT INTO timetable_slots (label, sort_order) VALUES (?, ?)",
                (label, max_order + 1),
            )
            row = dict(conn.execute("SELECT * FROM timetable_slots WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _save_timetable(self, body: dict[str, Any]) -> None:
        slots = body.get("slots", [])
        cells = body.get("cells", [])
        if not isinstance(slots, list) or not isinstance(cells, list):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "slots and cells must be arrays")
            return
        with db.get_connection(self.db_path) as conn:
            slot_updates = []
            for idx, s in enumerate(slots):
                slot_id = s.get("id")
                label = str(s.get("label", "")).strip()
                if slot_id and label:
                    slot_updates.append((label, idx + 1, int(slot_id)))
            if slot_updates:
                conn.executemany(
                    "UPDATE timetable_slots SET label = ?, sort_order = ? WHERE id = ?",
                    slot_updates,
                )

            cell_changes = {}
            for cell in cells:
                slot_id = int(cell["slot_id"])
                day_index = int(cell["day_index"])
                title = str(cell.get("title", "")).strip()
                subject_id = cell.get("subject_id")
                subject_id = int(subject_id) if subject_id not in (None, "", 0) else None
                notes = str(cell.get("notes", ""))
                key = (slot_id, day_index)
                if title == "" and subject_id is None and notes == "":
                    cell_changes[key] = None
                else:
                    cell_changes[key] = (slot_id, day_index, title, subject_id, notes)

            cell_deletes = [key for key, value in cell_changes.items() if value is None]
            cell_upserts = [value for value in cell_changes.values() if value is not None]
            if cell_deletes:
                conn.executemany(
                    "DELETE FROM timetable_cells WHERE slot_id = ? AND day_index = ?",
                    cell_deletes,
                )
            if cell_upserts:
                conn.executemany(
                    """
                    INSERT INTO timetable_cells (slot_id, day_index, title, subject_id, notes)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(slot_id, day_index) DO UPDATE SET
                        title = excluded.title,
                        subject_id = excluded.subject_id,
                        notes = excluded.notes
                    """,
                    cell_upserts,
                )
            new_slots = db.rows_to_dicts(
                conn.execute("SELECT * FROM timetable_slots ORDER BY sort_order, id").fetchall()
            )
            new_cells = db.rows_to_dicts(conn.execute("SELECT * FROM timetable_cells").fetchall())
        self._send_json(HTTPStatus.OK, {"slots": new_slots, "cells": new_cells})

    def _create_goal(self, body: dict[str, Any]) -> None:
        scope = str(body.get("scope", "daily")).strip()
        title = str(body.get("title", "")).strip()
        if scope not in ("daily", "weekly", "monthly") or not title:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Valid scope and title are required")
            return
        subject_id = body.get("subject_id")
        subject_id = int(subject_id) if subject_id not in (None, "", 0) else None
        target_date = str(body.get("target_date", "")).strip()
        notes = str(body.get("notes", "")).strip()
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO goals (scope, title, subject_id, target_date, notes, completed, created_at, completed_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, '')
                """,
                (scope, title, subject_id, target_date, notes, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM goals WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _update_goal(self, path: str, body: dict[str, Any]) -> None:
        goal_id = self._parse_trailing_id(path)
        if goal_id is None:
            return
        with db.get_connection(self.db_path) as conn:
            existing = conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone()
            if not existing:
                self._send_error_json(HTTPStatus.NOT_FOUND, "Goal not found")
                return
            completed = int(bool(body["completed"])) if "completed" in body else existing["completed"]
            completed_at = (
                datetime.now().isoformat(timespec="seconds") if completed and not existing["completed"] else existing["completed_at"]
            )
            if not completed:
                completed_at = ""
            title = str(body.get("title", existing["title"])).strip() or existing["title"]
            scope = body.get("scope", existing["scope"])
            if scope not in ("daily", "weekly", "monthly"):
                scope = existing["scope"]
            subject_id = body["subject_id"] if "subject_id" in body else existing["subject_id"]
            subject_id = int(subject_id) if subject_id not in (None, "", 0) else None
            target_date = str(body.get("target_date", existing["target_date"])).strip()
            notes = str(body.get("notes", existing["notes"]))
            conn.execute(
                """
                UPDATE goals SET scope = ?, title = ?, subject_id = ?, target_date = ?,
                    notes = ?, completed = ?, completed_at = ?
                WHERE id = ?
                """,
                (scope, title, subject_id, target_date, notes, completed, completed_at, goal_id),
            )
            row = dict(conn.execute("SELECT * FROM goals WHERE id = ?", (goal_id,)).fetchone())
        self._send_json(HTTPStatus.OK, row)

    def _create_todo(self, body: dict[str, Any]) -> None:
        title = str(body.get("title", "")).strip()
        if not title:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "To-Do title is required")
            return
        priority = body.get("priority", "medium")
        if priority not in ("high", "medium", "low"):
            priority = "medium"
        subject_id = body.get("subject_id")
        subject_id = int(subject_id) if subject_id not in (None, "", 0) else None
        due_date = str(body.get("due_date", "")).strip()
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO todos (title, priority, subject_id, due_date, completed, created_at)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (title, priority, subject_id, due_date, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM todos WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _update_todo(self, path: str, body: dict[str, Any]) -> None:
        todo_id = self._parse_trailing_id(path)
        if todo_id is None:
            return
        with db.get_connection(self.db_path) as conn:
            existing = conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone()
            if not existing:
                self._send_error_json(HTTPStatus.NOT_FOUND, "To-Do not found")
                return
            completed = int(bool(body["completed"])) if "completed" in body else existing["completed"]
            title = str(body.get("title", existing["title"])).strip() or existing["title"]
            priority = body.get("priority", existing["priority"])
            if priority not in ("high", "medium", "low"):
                priority = existing["priority"]
            due_date = str(body.get("due_date", existing["due_date"])).strip()
            conn.execute(
                "UPDATE todos SET title = ?, priority = ?, due_date = ?, completed = ? WHERE id = ?",
                (title, priority, due_date, completed, todo_id),
            )
            row = dict(conn.execute("SELECT * FROM todos WHERE id = ?", (todo_id,)).fetchone())
        self._send_json(HTTPStatus.OK, row)

    def _create_folder(self, body: dict[str, Any]) -> None:
        name = str(body.get("name", "")).strip()
        if not name:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Folder name is required")
            return
        parent_id = body.get("parent_id")
        parent_id = int(parent_id) if parent_id not in (None, "", 0) else None
        color = str(body.get("color", "#3b82f6")).strip() or "#3b82f6"
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                "INSERT INTO note_folders (name, parent_id, color, created_at) VALUES (?, ?, ?, ?)",
                (name, parent_id, color, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM note_folders WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _update_folder(self, path: str, body: dict[str, Any]) -> None:
        folder_id = self._parse_trailing_id(path)
        if folder_id is None:
            return
        with db.get_connection(self.db_path) as conn:
            existing = conn.execute("SELECT * FROM note_folders WHERE id = ?", (folder_id,)).fetchone()
            if not existing:
                self._send_error_json(HTTPStatus.NOT_FOUND, "Folder not found")
                return
            name = str(body.get("name", existing["name"])).strip() or existing["name"]
            color = str(body.get("color", existing["color"])).strip() or existing["color"]
            conn.execute(
                "UPDATE note_folders SET name = ?, color = ? WHERE id = ?",
                (name, color, folder_id),
            )
            row = dict(conn.execute("SELECT * FROM note_folders WHERE id = ?", (folder_id,)).fetchone())
        self._send_json(HTTPStatus.OK, row)

    def _delete_folder(self, folder_id: int) -> None:
        # Find all descendant folders so we can clean up physical uploaded files too
        with db.get_connection(self.db_path) as conn:
            all_folders = conn.execute("SELECT id, parent_id FROM note_folders").fetchall()
            children_map: dict[int | None, list[int]] = {}
            for f in all_folders:
                children_map.setdefault(f["parent_id"], []).append(f["id"])

            to_delete: list[int] = []
            stack = [folder_id]
            while stack:
                fid = stack.pop()
                to_delete.append(fid)
                stack.extend(children_map.get(fid, []))

            placeholders = ",".join("?" for _ in to_delete)
            file_rows = conn.execute(
                f"SELECT stored_name FROM notes_items WHERE folder_id IN ({placeholders}) AND stored_name != ''",
                to_delete,
            ).fetchall()
            for fr in file_rows:
                if not self._delete_stored_upload(fr["stored_name"]):
                    return

            conn.execute("DELETE FROM note_folders WHERE id = ?", (folder_id,))
        self._send_json(HTTPStatus.OK, {"ok": True})

    def _create_markdown_note(self, body: dict[str, Any]) -> None:
        folder_id = body.get("folder_id")
        title = str(body.get("title", "")).strip()
        if not folder_id or not title:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "folder_id and title are required")
            return
        content = str(body.get("content", ""))
        tags = str(body.get("tags", "")).strip()
        needs_revision = int(bool(body.get("needs_revision", False)))
        next_rev = date.today().isoformat() if needs_revision else ""
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO notes_items (
                    folder_id, title, item_type, content, tags, needs_revision,
                    revision_stage, next_revision_date, created_at, updated_at
                ) VALUES (?, ?, 'markdown', ?, ?, ?, 0, ?, ?, ?)
                """,
                (int(folder_id), title, content, tags, needs_revision, next_rev, now_iso, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM notes_items WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _handle_upload_note(self) -> None:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Expected multipart/form-data")
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid Content-Length")
            return
        if length <= 0 or length > MAX_UPLOAD_BYTES:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "File must be between 1 byte and 25 MB")
            return

        raw = self.rfile.read(length)
        fields, files = parse_multipart_form(content_type, raw)
        upload = files.get("file")
        if not upload or not upload["data"]:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "No file uploaded")
            return

        try:
            folder_id = int(fields.get("folder_id", "0"))
        except ValueError:
            folder_id = 0
        if folder_id <= 0:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Valid folder_id is required")
            return

        orig_name = sanitize_filename(upload["filename"])
        stored_name = f"{uuid.uuid4().hex}_{orig_name}"
        try:
            file_storage.save_upload(
                upload["data"], stored_name, self.uploads_dir, self.db_path
            )
        except RuntimeError:
            logging.exception("Could not save an uploaded note file")
            self._send_error_json(HTTPStatus.SERVICE_UNAVAILABLE, "File storage is unavailable")
            return

        title = fields.get("title", "").strip() or orig_name
        tags = fields.get("tags", "").strip()
        needs_revision = 1 if fields.get("needs_revision", "").lower() in ("1", "true", "yes") else 0
        next_rev = date.today().isoformat() if needs_revision else ""
        mime_type = upload["content_type"] or mimetypes.guess_type(orig_name)[0] or "application/octet-stream"
        now_iso = datetime.now().isoformat(timespec="seconds")

        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO notes_items (
                    folder_id, title, item_type, content, file_name, stored_name,
                    mime_type, file_size, tags, needs_revision, revision_stage,
                    next_revision_date, created_at, updated_at
                ) VALUES (?, ?, 'file', '', ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    folder_id,
                    title,
                    orig_name,
                    stored_name,
                    mime_type,
                    len(upload["data"]),
                    tags,
                    needs_revision,
                    next_rev,
                    now_iso,
                    now_iso,
                ),
            )
            row = dict(conn.execute("SELECT * FROM notes_items WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _update_note(self, path: str, body: dict[str, Any]) -> None:
        note_id = self._parse_trailing_id(path)
        if note_id is None:
            return
        with db.get_connection(self.db_path) as conn:
            existing = conn.execute("SELECT * FROM notes_items WHERE id = ?", (note_id,)).fetchone()
            if not existing:
                self._send_error_json(HTTPStatus.NOT_FOUND, "Note not found")
                return

            title = str(body.get("title", existing["title"])).strip() or existing["title"]
            content = str(body.get("content", existing["content"]))
            tags = str(body.get("tags", existing["tags"])).strip()
            needs_revision = existing["needs_revision"]
            rev_stage = existing["revision_stage"]
            next_rev = existing["next_revision_date"]

            if body.get("action") == "mark_revised":
                needs_revision = 1
                rev_stage, next_rev = next_revision(rev_stage)
            elif "needs_revision" in body:
                needs_revision = int(bool(body["needs_revision"]))
                if needs_revision and not next_rev:
                    next_rev = date.today().isoformat()
                elif not needs_revision:
                    rev_stage = 0
                    next_rev = ""

            now_iso = datetime.now().isoformat(timespec="seconds")
            conn.execute(
                """
                UPDATE notes_items SET title = ?, content = ?, tags = ?, needs_revision = ?,
                    revision_stage = ?, next_revision_date = ?, updated_at = ?
                WHERE id = ?
                """,
                (title, content, tags, needs_revision, rev_stage, next_rev, now_iso, note_id),
            )
            row = dict(conn.execute("SELECT * FROM notes_items WHERE id = ?", (note_id,)).fetchone())
        self._send_json(HTTPStatus.OK, row)

    def _delete_note(self, note_id: int) -> None:
        with db.get_connection(self.db_path) as conn:
            existing = conn.execute("SELECT stored_name FROM notes_items WHERE id = ?", (note_id,)).fetchone()
            if existing and existing["stored_name"]:
                if not self._delete_stored_upload(existing["stored_name"]):
                    return
            conn.execute("DELETE FROM notes_items WHERE id = ?", (note_id,))
        self._send_json(HTTPStatus.OK, {"ok": True})

    def _create_syllabus_topic(self, body: dict[str, Any]) -> None:
        subject_id = body.get("subject_id")
        chapter = str(body.get("chapter", "")).strip()
        if not subject_id or not chapter:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "subject_id and chapter are required")
            return
        status = body.get("status", "not_started")
        if status not in ("not_started", "studying", "revised", "mastered"):
            status = "not_started"
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                "INSERT INTO syllabus_topics (subject_id, chapter, status) VALUES (?, ?, ?)",
                (int(subject_id), chapter, status),
            )
            row = dict(conn.execute("SELECT * FROM syllabus_topics WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

    def _update_syllabus_topic(self, path: str, body: dict[str, Any]) -> None:
        topic_id = self._parse_trailing_id(path)
        if topic_id is None:
            return
        with db.get_connection(self.db_path) as conn:
            existing = conn.execute("SELECT * FROM syllabus_topics WHERE id = ?", (topic_id,)).fetchone()
            if not existing:
                self._send_error_json(HTTPStatus.NOT_FOUND, "Topic not found")
                return
            status = body.get("status", existing["status"])
            if status not in ("not_started", "studying", "revised", "mastered"):
                status = existing["status"]
            chapter = str(body.get("chapter", existing["chapter"])).strip() or existing["chapter"]
            notes = str(body.get("notes", existing["notes"]))
            needs_revision = existing["needs_revision"]
            rev_stage = existing["revision_stage"]
            next_rev = existing["next_revision_date"]

            if body.get("action") == "mark_revised":
                needs_revision = 1
                rev_stage, next_rev = next_revision(rev_stage)
                if status == "not_started" or status == "studying":
                    status = "revised"
            elif "needs_revision" in body:
                needs_revision = int(bool(body["needs_revision"]))
                if needs_revision and not next_rev:
                    next_rev = date.today().isoformat()
                elif not needs_revision:
                    rev_stage = 0
                    next_rev = ""

            conn.execute(
                """
                UPDATE syllabus_topics SET chapter = ?, status = ?, needs_revision = ?,
                    revision_stage = ?, next_revision_date = ?, notes = ?
                WHERE id = ?
                """,
                (chapter, status, needs_revision, rev_stage, next_rev, notes, topic_id),
            )
            row = dict(conn.execute("SELECT * FROM syllabus_topics WHERE id = ?", (topic_id,)).fetchone())
        self._send_json(HTTPStatus.OK, row)

    def _create_session(self, body: dict[str, Any]) -> None:
        try:
            mins = int(body.get("duration_minutes", 0))
        except (TypeError, ValueError):
            mins = 0
        if mins <= 0:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "duration_minutes must be positive")
            return
        subject_id = body.get("subject_id")
        subject_id = int(subject_id) if subject_id not in (None, "", 0) else None
        mode = str(body.get("mode", "focus"))
        local_today = self._parse_activity_date(body.get("session_date"))
        if local_today is None:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid session_date")
            return
        today_str = local_today.isoformat()
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO study_sessions (subject_id, topic, duration_minutes, mode, session_date, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (subject_id, str(body.get("topic", "")).strip(), mins, mode, today_str, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM study_sessions WHERE id = ?", (cur.lastrowid,)).fetchone())
            account_started = db.get_account_started_date(conn, local_today)
            row["study_stats"] = db.get_study_stats(conn, local_today, account_started)
        self._send_json(HTTPStatus.CREATED, row)

    def _set_timetable_completion(self, body: dict[str, Any]) -> None:
        try:
            slot_id = int(body.get("slot_id", 0))
        except (TypeError, ValueError):
            slot_id = 0
        if slot_id <= 0 or not isinstance(body.get("completed"), bool):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "slot_id and a boolean completed value are required")
            return

        local_today = self._parse_activity_date(body.get("activity_date"))
        if local_today is None:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid local date")
            return
        try:
            day_index = int(body.get("day_index", local_today.weekday()))
        except (TypeError, ValueError):
            day_index = -1
        if day_index != local_today.weekday():
            self._send_error_json(HTTPStatus.BAD_REQUEST, "day_index must match activity_date")
            return
        today = local_today.isoformat()
        with db.get_connection(self.db_path) as conn:
            scheduled_slots = conn.execute(
                """
                SELECT slot.id
                FROM timetable_slots AS slot
                JOIN timetable_cells AS cell ON cell.slot_id = slot.id
                WHERE cell.day_index = ? AND (TRIM(cell.title) != '' OR cell.subject_id IS NOT NULL)
                """,
                (day_index,),
            ).fetchall()
            slot_ids = {row["id"] for row in scheduled_slots}
            if slot_id not in slot_ids:
                self._send_error_json(HTTPStatus.BAD_REQUEST, "That slot is not scheduled for today.")
                return

            conn.execute(
                "INSERT OR IGNORE INTO schedule_day_snapshots (activity_date, required_count) VALUES (?, ?)",
                (today, len(slot_ids)),
            )
            if body["completed"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO timetable_completions (activity_date, slot_id, completed_at)
                    VALUES (?, ?, ?)
                    """,
                    (today, slot_id, datetime.now().isoformat(timespec="seconds")),
                )
            else:
                conn.execute(
                    "DELETE FROM timetable_completions WHERE activity_date = ? AND slot_id = ?",
                    (today, slot_id),
                )

            completed_slots = [
                row["slot_id"]
                for row in conn.execute(
                    "SELECT slot_id FROM timetable_completions WHERE activity_date = ?",
                    (today,),
                ).fetchall()
            ]
            account_started = db.get_account_started_date(conn, local_today)
            stats = db.get_study_stats(conn, local_today, account_started)

        self._send_json(
            HTTPStatus.OK,
            {"completed_timetable_slots": completed_slots, "study_stats": stats},
        )

    def _create_mock(self, body: dict[str, Any]) -> None:
        title = str(body.get("title", "")).strip()
        if not title:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Mock title is required")
            return
        try:
            score = float(body.get("score", 0))
            max_marks = float(body.get("max_marks", 100))
            accuracy = float(body.get("accuracy", 0))
        except (TypeError, ValueError):
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Score, max_marks, and accuracy must be numeric")
            return
        if max_marks <= 0:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "max_marks must be positive")
            return
        paper = str(body.get("paper", "Full Mock")).strip() or "Full Mock"
        test_date = str(body.get("test_date", date.today().isoformat())).strip() or date.today().isoformat()
        weak_topics = str(body.get("weak_topics", "")).strip()
        notes = str(body.get("notes", "")).strip()
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO mock_tests (title, paper, score, max_marks, accuracy, test_date, weak_topics, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (title, paper, score, max_marks, accuracy, test_date, weak_topics, notes, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM mock_tests WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)


class handler(PlannerHandler):
    """Vercel's Python Functions entrypoint for the existing HTTP routes."""


def run_server(host: str = "0.0.0.0", port: int = 8000) -> None:
    """Initialize SQLite DB and run the multi-threaded HTTP server."""
    db.init_db()
    PlannerHandler.server_port = port
    httpd = ThreadingHTTPServer((host, port), PlannerHandler)
    lan_ip = get_lan_ip()
    print("StudyFlow Planner running!")
    print(f"  Local:   http://127.0.0.1:{port}")
    print(f"  Network: http://{lan_ip}:{port}")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down...")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    env_port = int(os.environ.get("PORT", "8000"))
    run_server(port=env_port)
