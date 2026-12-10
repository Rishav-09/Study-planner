"""End-to-end API and database tests for the CDS Study Planner."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import db  # noqa: E402
import server  # noqa: E402


class StudyPlannerAPITests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        tmp_path = Path(self.tmp_dir.name)
        self.db_path = tmp_path / "test_planner.db"
        self.uploads_dir = tmp_path / "uploads"
        db.init_db(self.db_path)

        class TestHandler(server.PlannerHandler):
            db_path = self.db_path
            uploads_dir = self.uploads_dir

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), TestHandler)
        self.port = self.httpd.server_address[1]
        TestHandler.server_port = self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.tmp_dir.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if body is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        with urllib.request.urlopen(req) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, json.loads(raw)

    def test_bootstrap_and_static_index(self) -> None:
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/") as resp:
            html = resp.read().decode("utf-8")
            self.assertEqual(resp.status, 200)
            self.assertIn("StudyFlow", html)

        status, boot = self._req("GET", "/api/bootstrap")
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(boot["subjects"]), 6)
        self.assertGreaterEqual(len(boot["timetable"]["slots"]), 5)
        self.assertTrue(any(f["name"] == "Start Here — Guide" for f in boot["folders"]))

        status_g, guide = self._req("GET", "/api/guide")
        self.assertEqual(status_g, 200)
        self.assertIn("StudyFlow", guide["markdown"])

        status_p, preset_data = self._req("POST", "/api/preset", {"preset": "coding"})
        self.assertEqual(status_p, 200)
        self.assertTrue(any(s["name"] == "DSA & Algorithms" for s in preset_data["subjects"]))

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
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 201)
            uploaded = json.loads(resp.read().decode("utf-8"))

        stored_file = self.uploads_dir / uploaded["stored_name"]
        self.assertTrue(stored_file.is_file())

        # Fetch uploaded file back via /api/files/<id>
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/api/files/{uploaded['id']}") as resp:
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

        status, mock = self._req(
            "POST",
            "/api/mocks",
            {"title": "CDS Mock 10", "paper": "Full Mock", "score": 152, "max_marks": 300, "accuracy": 81},
        )
        self.assertEqual(status, 201)

        _, export_data = self._req("GET", "/api/export")
        self.assertIn("timetable_cells", export_data)
        self.assertIn("mock_tests", export_data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
