"""HTTP server and REST API for the CDS Study Planner web application."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import socket
import uuid
from datetime import date, datetime, timedelta
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import db

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
REVISION_INTERVALS = [1, 3, 7, 21, 30]
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB per uploaded note file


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
    uploads_dir: Path = db.UPLOADS_DIR
    server_port: int = 8000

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

    def _send_error_json(self, status: int, message: str) -> None:
        self._send_json(status, {"error": message})

    def _read_json_body(self) -> dict[str, Any] | None:
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid Content-Length")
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
        if path.startswith("/api/files/"):
            self._handle_get_file(path, parsed.query)
            return
        if path == "/api/bootstrap":
            self._handle_bootstrap()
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

    def _handle_bootstrap(self) -> None:
        cutoff = (date.today() - timedelta(days=13)).isoformat()
        with db.get_connection(self.db_path) as conn:
            settings = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings").fetchall()}
            subjects = db.rows_to_dicts(conn.execute("SELECT * FROM subjects ORDER BY sort_order, id").fetchall())
            slots = db.rows_to_dicts(conn.execute("SELECT * FROM timetable_slots ORDER BY sort_order, id").fetchall())
            cells = db.rows_to_dicts(conn.execute("SELECT * FROM timetable_cells").fetchall())
            goals = db.rows_to_dicts(conn.execute("SELECT * FROM goals ORDER BY completed ASC, id DESC").fetchall())
            todos = db.rows_to_dicts(conn.execute("SELECT * FROM todos ORDER BY completed ASC, id DESC").fetchall())
            folders = db.rows_to_dicts(conn.execute("SELECT * FROM note_folders ORDER BY name COLLATE NOCASE").fetchall())
            notes = db.rows_to_dicts(
                conn.execute("SELECT * FROM notes_items ORDER BY updated_at DESC, id DESC").fetchall()
            )
            syllabus = db.rows_to_dicts(
                conn.execute("SELECT * FROM syllabus_topics ORDER BY subject_id, id").fetchall()
            )
            sessions = db.rows_to_dicts(
                conn.execute(
                    "SELECT * FROM study_sessions WHERE session_date >= ? ORDER BY session_date ASC, id ASC",
                    (cutoff,),
                ).fetchall()
            )
            mocks = db.rows_to_dicts(
                conn.execute("SELECT * FROM mock_tests ORDER BY test_date ASC, id ASC").fetchall()
            )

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

        target = (self.uploads_dir / row["stored_name"]).resolve()
        if not str(target).startswith(str(self.uploads_dir.resolve())) or not target.is_file():
            self._send_error_json(HTTPStatus.NOT_FOUND, "Stored file missing on disk")
            return

        params = parse_qs(query)
        disp_type = "attachment" if params.get("download") == ["1"] else "inline"
        data = target.read_bytes()
        safe_name = row["file_name"].replace('"', "")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", row["mime_type"] or "application/octet-stream")
        self.send_header("Content-Disposition", f'{disp_type}; filename="{safe_name}"')
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # ----------------------------------------------------------------- POST --
    def do_POST(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)

        if path == "/api/notes/upload":
            self._handle_upload_note()
            return

        body = self._read_json_body()
        if body is None:
            return

        if path == "/api/subjects":
            self._create_subject(body)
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
        elif path == "/api/mocks":
            self._create_mock(body)
        elif path == "/api/preset":
            preset = str(body.get("preset", "general")).strip()
            if preset not in ("general", "competitive", "coding", "blank"):
                self._send_error_json(HTTPStatus.BAD_REQUEST, "Invalid preset name")
                return
            if self.uploads_dir.is_dir():
                for f in self.uploads_dir.iterdir():
                    if f.is_file():
                        f.unlink(missing_ok=True)
            db.apply_preset(preset, self.db_path)
            self._handle_bootstrap()
        else:
            self._send_error_json(HTTPStatus.NOT_FOUND, "Endpoint not found")

    # ------------------------------------------------------------------ PUT --
    def do_PUT(self) -> None:  # noqa: N802
        path = unquote(urlparse(self.path).path)
        body = self._read_json_body()
        if body is None:
            return

        if path == "/api/settings":
            with db.get_connection(self.db_path) as conn:
                for key in ("workspace_title", "exam_name", "exam_date", "streak_days", "theme", "has_seen_guide"):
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
                max_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM subjects").fetchone()[0]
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
            max_order = conn.execute("SELECT COALESCE(MAX(sort_order), 0) FROM timetable_slots").fetchone()[0]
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
            for idx, s in enumerate(slots):
                slot_id = s.get("id")
                label = str(s.get("label", "")).strip()
                if slot_id and label:
                    conn.execute(
                        "UPDATE timetable_slots SET label = ?, sort_order = ? WHERE id = ?",
                        (label, idx + 1, int(slot_id)),
                    )
            for cell in cells:
                slot_id = int(cell["slot_id"])
                day_index = int(cell["day_index"])
                title = str(cell.get("title", "")).strip()
                subject_id = cell.get("subject_id")
                subject_id = int(subject_id) if subject_id not in (None, "", 0) else None
                notes = str(cell.get("notes", ""))
                if title == "" and subject_id is None and notes == "":
                    conn.execute(
                        "DELETE FROM timetable_cells WHERE slot_id = ? AND day_index = ?",
                        (slot_id, day_index),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO timetable_cells (slot_id, day_index, title, subject_id, notes)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(slot_id, day_index) DO UPDATE SET
                            title = excluded.title,
                            subject_id = excluded.subject_id,
                            notes = excluded.notes
                        """,
                        (slot_id, day_index, title, subject_id, notes),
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
                fpath = self.uploads_dir / fr["stored_name"]
                if fpath.is_file():
                    fpath.unlink(missing_ok=True)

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
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        (self.uploads_dir / stored_name).write_bytes(upload["data"])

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
                (self.uploads_dir / existing["stored_name"]).unlink(missing_ok=True)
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
        today_str = date.today().isoformat()
        now_iso = datetime.now().isoformat(timespec="seconds")
        with db.get_connection(self.db_path) as conn:
            cur = conn.execute(
                """
                INSERT INTO study_sessions (subject_id, duration_minutes, mode, session_date, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (subject_id, mins, mode, today_str, now_iso),
            )
            row = dict(conn.execute("SELECT * FROM study_sessions WHERE id = ?", (cur.lastrowid,)).fetchone())
        self._send_json(HTTPStatus.CREATED, row)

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
