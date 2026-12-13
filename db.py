"""SQLite database layer for the CDS Study Planner web application."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

import database
from storage import get_data_dir

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = get_data_dir()
UPLOADS_DIR = DATA_DIR / "uploads"
DEFAULT_DB_PATH = DATA_DIR / "planner.db"
_initialized_database_paths: set[Path] = set()


@contextmanager
def get_connection(db_path: Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection, commit/rollback on exit, and close it."""
    conn = database.connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path = DEFAULT_DB_PATH) -> None:
    """Create tables if they do not exist and seed initial CDS starter data."""
    resolved_path = db_path.resolve()
    if database.postgres_enabled() and resolved_path in _initialized_database_paths:
        return
    with get_connection(db_path) as conn:
        if database.postgres_enabled():
            conn.execute(
                "SELECT pg_advisory_xact_lock(hashtext(current_schema())::bigint)"
            ).fetchone()
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS subjects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                color TEXT NOT NULL,
                bg_tint TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS timetable_slots (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                label TEXT NOT NULL,
                sort_order INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS timetable_cells (
                slot_id INTEGER NOT NULL,
                day_index INTEGER NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                subject_id INTEGER,
                notes TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (slot_id, day_index),
                FOREIGN KEY (slot_id) REFERENCES timetable_slots(id) ON DELETE CASCADE,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS schedule_day_snapshots (
                activity_date TEXT PRIMARY KEY,
                required_count INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS timetable_completions (
                activity_date TEXT NOT NULL,
                slot_id INTEGER NOT NULL,
                completed_at TEXT NOT NULL,
                PRIMARY KEY (activity_date, slot_id)
            );

            CREATE TABLE IF NOT EXISTS goals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope TEXT NOT NULL CHECK(scope IN ('daily', 'weekly', 'monthly')),
                title TEXT NOT NULL,
                subject_id INTEGER,
                target_date TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                completed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                completed_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS todos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                priority TEXT NOT NULL DEFAULT 'medium' CHECK(priority IN ('high', 'medium', 'low')),
                subject_id INTEGER,
                due_date TEXT NOT NULL DEFAULT '',
                completed INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS note_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                parent_id INTEGER,
                color TEXT NOT NULL DEFAULT '#3b82f6',
                created_at TEXT NOT NULL,
                FOREIGN KEY (parent_id) REFERENCES note_folders(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS notes_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                folder_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                item_type TEXT NOT NULL CHECK(item_type IN ('markdown', 'file')),
                content TEXT NOT NULL DEFAULT '',
                file_name TEXT NOT NULL DEFAULT '',
                stored_name TEXT NOT NULL DEFAULT '',
                mime_type TEXT NOT NULL DEFAULT '',
                file_size INTEGER NOT NULL DEFAULT 0,
                tags TEXT NOT NULL DEFAULT '',
                needs_revision INTEGER NOT NULL DEFAULT 0,
                revision_stage INTEGER NOT NULL DEFAULT 0,
                next_revision_date TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (folder_id) REFERENCES note_folders(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS syllabus_topics (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER NOT NULL,
                chapter TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'not_started'
                    CHECK(status IN ('not_started', 'studying', 'revised', 'mastered')),
                needs_revision INTEGER NOT NULL DEFAULT 0,
                revision_stage INTEGER NOT NULL DEFAULT 0,
                next_revision_date TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS study_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject_id INTEGER,
                topic TEXT NOT NULL DEFAULT '',
                duration_minutes INTEGER NOT NULL,
                mode TEXT NOT NULL DEFAULT 'focus',
                session_date TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS mock_tests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                paper TEXT NOT NULL DEFAULT 'Full Mock',
                score REAL NOT NULL,
                max_marks REAL NOT NULL,
                accuracy REAL NOT NULL DEFAULT 0,
                test_date TEXT NOT NULL,
                weak_topics TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS study_activity (
                activity_date TEXT PRIMARY KEY,
                actions_count INTEGER NOT NULL DEFAULT 1,
                last_action TEXT NOT NULL DEFAULT 'visit'
            );

            CREATE TABLE IF NOT EXISTS quiz_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                intensity TEXT NOT NULL,
                source_mode TEXT NOT NULL,
                matched_notes TEXT NOT NULL DEFAULT '',
                score INTEGER NOT NULL,
                total INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        session_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(study_sessions)").fetchall()
        }
        if "topic" not in session_columns:
            conn.execute("ALTER TABLE study_sessions ADD COLUMN topic TEXT NOT NULL DEFAULT ''")

        # Seed default settings & starter data only on a fresh database
        existing_subjects = conn.execute(
            "SELECT COUNT(*) AS count FROM subjects"
        ).fetchone()["count"]
        if existing_subjects == 0:
            _seed_initial_data(conn)
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('has_seen_guide', '0')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('workspace_title', 'STUDYFLOW')"
        )
        _mark_legacy_sample_sessions(conn)
        _remove_legacy_demo_content(conn)
    if database.postgres_enabled():
        _initialized_database_paths.add(resolved_path)


def is_initialized(db_path: Path) -> bool:
    if database.postgres_enabled():
        return db_path.resolve() in _initialized_database_paths
    return db_path.is_file()


def _mark_legacy_sample_sessions(conn: sqlite3.Connection) -> None:
    """Keep the original demo timer entries from counting as real study time."""
    migration_key = "legacy_sample_sessions_marked"
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (migration_key,)).fetchone():
        return

    grouped: dict[str, list[sqlite3.Row]] = {}
    for row in conn.execute(
        "SELECT id, session_date, duration_minutes, mode, created_at FROM study_sessions"
    ).fetchall():
        grouped.setdefault(row["created_at"], []).append(row)

    expected_durations = [50, 60, 80, 105, 120]
    for rows in grouped.values():
        if len(rows) != len(expected_durations):
            continue
        if sorted(row["duration_minutes"] for row in rows) != expected_durations:
            continue
        if any(row["mode"] != "focus" for row in rows):
            continue
        session_dates = sorted(date.fromisoformat(row["session_date"]) for row in rows)
        if all((session_dates[index] - session_dates[index - 1]).days == 1 for index in range(1, len(session_dates))):
            conn.executemany(
                "UPDATE study_sessions SET mode = 'sample' WHERE id = ?",
                [(row["id"],) for row in rows],
            )

    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, '1')",
        (migration_key,),
    )


def _remove_legacy_demo_content(conn: sqlite3.Connection) -> None:
    """Remove untouched sample records from older planner databases."""
    migration_key = "legacy_demo_content_removed"
    if conn.execute("SELECT 1 FROM settings WHERE key = ?", (migration_key,)).fetchone():
        return

    sample_cells = (
        (0, 0, "Morning Concept Reading"),
        (0, 2, "Quick Flashcards & Notes"),
        (0, 4, "Timed Practice Warmup"),
        (0, 6, "Weekly Full Practice Test"),
        (1, 0, "Deep Problem Solving"),
        (1, 1, "Core Chapter Study"),
        (1, 2, "Practice Set & Proofs"),
        (1, 3, "Concept Mastery Session"),
        (1, 4, "Topic Quiz + Review"),
        (1, 5, "Previous Papers Timed Set"),
        (2, 0, "Notes & Summary Writing"),
        (2, 1, "Core Theory + Examples"),
        (2, 3, "Diagrams & Key Formulas"),
        (2, 5, "Weak Area Repair"),
        (3, 0, "Daily Revision Block"),
        (3, 2, "Reading & Comprehension"),
        (3, 4, "Weekly Goal Check-in"),
    )
    sample_goals = (
        "Complete today's core chapter notes",
        "Solve 25 timed practice questions",
        "Finish full unit + review weak concepts",
        "Attempt 2 timed sectional tests",
        "Complete 4 full mock tests & mistake log",
    )
    sample_todos = (
        "Upload handwritten chapter notes into Notes Vault",
        "Customize my timetable colours & study blocks",
        "Review mistake notebook before sleep",
    )
    sample_chapters = (
        "Foundations & Core Formulas",
        "Probability & Problem Sets",
        "Key Concepts & Diagrams",
        "Comprehension & Writing Practice",
        "Full Syllabus Mock Review",
    )

    def delete_sample_titles(table: str, column: str, titles: tuple[str, ...]) -> None:
        placeholders = ",".join("?" for _ in titles)
        conn.execute(f"DELETE FROM {table} WHERE {column} IN ({placeholders})", titles)

    delete_sample_titles("goals", "title", sample_goals)
    delete_sample_titles("todos", "title", sample_todos)
    delete_sample_titles("syllabus_topics", "chapter", sample_chapters)
    delete_sample_titles("mock_tests", "title", ("Diagnostic Test #1", "Practice Mock #2"))

    note_folder = conn.execute(
        """
        SELECT folder.id, folder.created_at
        FROM note_folders AS folder
        JOIN note_folders AS parent ON parent.id = folder.parent_id
        WHERE folder.name = 'Reproduction'
            AND parent.name IN ('Science', 'English', 'System Design')
        LIMIT 1
        """
    ).fetchone()
    if note_folder:
        conn.execute(
            """
            DELETE FROM notes_items
            WHERE folder_id = ? AND title = 'Reproduction Key Concepts'
                AND content LIKE '# Reproduction — Quick Notes%'
            """,
            (note_folder["id"],),
        )
        conn.execute(
            """
            DELETE FROM note_folders
            WHERE created_at = ? AND name != 'Start Here — Guide'
                AND NOT EXISTS (
                    SELECT 1 FROM notes_items WHERE folder_id = note_folders.id
                )
                AND NOT EXISTS (
                    SELECT 1 FROM note_folders AS child WHERE child.parent_id = note_folders.id
                )
            """,
            (note_folder["created_at"],),
        )

    slot_ids = [
        row["id"]
        for row in conn.execute(
            "SELECT id FROM timetable_slots ORDER BY sort_order, id"
        ).fetchall()
    ]
    removed_cells = 0
    for slot_index, day_index, title in sample_cells:
        if slot_index >= len(slot_ids):
            continue
        removed_cells += conn.execute(
            """
            DELETE FROM timetable_cells
            WHERE slot_id = ? AND day_index = ? AND title = ? AND notes = ''
            """,
            (slot_ids[slot_index], day_index, title),
        ).rowcount
    has_timetable_entries = conn.execute(
        "SELECT 1 FROM timetable_cells LIMIT 1"
    ).fetchone()
    if removed_cells and not has_timetable_entries:
        slot = conn.execute(
            "SELECT id FROM timetable_slots ORDER BY sort_order, id LIMIT 1"
        ).fetchone()
        subject = conn.execute(
            "SELECT id, name FROM subjects ORDER BY sort_order, id LIMIT 1"
        ).fetchone()
        if slot and subject:
            conn.execute(
                """
                INSERT INTO timetable_cells (slot_id, day_index, title, subject_id, notes)
                VALUES (?, 0, ?, ?, '')
                """,
                (slot["id"], f"Example: Study {subject['name']}", subject["id"]),
            )

    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, '1')",
        (migration_key,),
    )


def _seed_initial_data(conn: sqlite3.Connection, preset: str = "general") -> None:
    """Populate clean, customizable starter data for any exam or study goal."""
    today = date.today()
    now_iso = datetime.now().isoformat(timespec="seconds")
    exam_default = (today + timedelta(days=90)).isoformat()

    preset_titles = {
        "general": "My Exam / Goal Target",
        "competitive": "Competitive Exam (CDS / UPSC / SSC)",
        "coding": "Tech & Placement Prep",
        "blank": "My Custom Study Plan",
    }

    conn.executemany(
        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
        [
            ("workspace_title", "STUDYFLOW"),
            ("exam_name", preset_titles.get(preset, "My Exam / Goal Target")),
            ("exam_date", exam_default),
            ("theme", "light"),
            ("has_seen_guide", "0"),
        ],
    )

    subject_sets = {
        "general": [
            ("Mathematics", "#2563eb", "#dbeafe", 1),
            ("Science", "#059669", "#d1fae5", 2),
            ("Languages & Writing", "#7c3aed", "#ede9fe", 3),
            ("Core Theory", "#d97706", "#fef3c7", 4),
            ("Problem Solving", "#0891b2", "#cffafe", 5),
            ("Mock & Revision", "#e11d48", "#ffe4e6", 6),
        ],
        "competitive": [
            ("Quantitative Maths", "#2563eb", "#dbeafe", 1),
            ("English", "#7c3aed", "#ede9fe", 2),
            ("General Science", "#059669", "#d1fae5", 3),
            ("Polity & History", "#d97706", "#fef3c7", 4),
            ("Geography & Eco", "#0891b2", "#cffafe", 5),
            ("Current Affairs", "#e11d48", "#ffe4e6", 6),
            ("Mock & Revision", "#4f46e5", "#e0e7ff", 7),
        ],
        "coding": [
            ("DSA & Algorithms", "#2563eb", "#dbeafe", 1),
            ("System Design", "#7c3aed", "#ede9fe", 2),
            ("Backend & DBs", "#059669", "#d1fae5", 3),
            ("CS Fundamentals", "#d97706", "#fef3c7", 4),
            ("Projects", "#0891b2", "#cffafe", 5),
            ("Mock Interviews", "#e11d48", "#ffe4e6", 6),
        ],
        "blank": [
            ("Primary Subject", "#2563eb", "#dbeafe", 1),
            ("Secondary Subject", "#059669", "#d1fae5", 2),
            ("Revision", "#e11d48", "#ffe4e6", 3),
        ],
    }

    subjects = subject_sets.get(preset, subject_sets["general"])
    conn.executemany(
        "INSERT INTO subjects (name, color, bg_tint, sort_order) VALUES (?, ?, ?, ?)",
        subjects,
    )
    sub_map = {
        row["name"]: row["id"]
        for row in conn.execute("SELECT id, name FROM subjects").fetchall()
    }
    first_sub = subjects[0][0]

    slots = [
        ("07:00 - 08:30", 1),
        ("09:30 - 11:30", 2),
        ("14:30 - 16:30", 3),
        ("18:00 - 19:30", 4),
        ("20:30 - 22:00", 5),
    ]
    conn.executemany(
        "INSERT INTO timetable_slots (label, sort_order) VALUES (?, ?)",
        slots,
    )
    slot_ids = [
        row["id"]
        for row in conn.execute("SELECT id FROM timetable_slots ORDER BY sort_order").fetchall()
    ]

    if preset != "blank":
        conn.execute(
            """
            INSERT INTO timetable_cells (slot_id, day_index, title, subject_id, notes)
            VALUES (?, 0, ?, ?, '')
            """,
            (slot_ids[0], f"Example: Study {first_sub}", sub_map[first_sub]),
        )

    # Always create a Welcome / Start Here folder + user guide note + subject folders
    folder_cursor = conn.execute(
        "INSERT INTO note_folders (name, parent_id, color, created_at) VALUES (?, NULL, ?, ?)",
        ("Start Here — Guide", "#4f46e5", now_iso),
    )
    guide_folder_id = folder_cursor.lastrowid
    conn.execute(
        """
        INSERT INTO notes_items (
            folder_id, title, item_type, content, tags, needs_revision,
            revision_stage, next_revision_date, created_at, updated_at
        ) VALUES (?, ?, 'markdown', ?, ?, 0, 0, '', ?, ?)
        """,
        (
            guide_folder_id,
            "How to Use This Study Planner",
            "# Welcome to Your Study Planner!\n\n"
            "This workspace works for **any exam, degree, or personal study goal**.\n\n"
            "## Quick Walkthrough\n"
            "- **1. Timetable**: Click **Edit Timetable Grid**, type your study blocks, pick a colour, add custom time slots, and save to view your colourful weekly schedule.\n"
            "- **2. Goals (Daily / Weekly / Monthly)**: Add goals across all three time horizons and check them off to track progress.\n"
            "- **3. To-Do List**: Capture quick tasks with High/Medium/Low priority.\n"
            "- **4. Notes Vault**: Create nested folders (like `Science / Reproduction`), write Markdown notes, or upload PDFs & handwritten photos to access anywhere.\n"
            "- **5. Custom Focus Timer**: Set **any duration** (hours, minutes, and seconds — e.g. `1h 20m`) in the sidebar timer to log deep study blocks.\n"
            "- **6. Settings & Templates**: Rename your exam/goal target, switch starter presets (General, Competitive Exams, Coding Prep, Blank), or export a backup anytime.\n",
            "guide, directions, help",
            now_iso,
            now_iso,
        ),
    )

def get_account_started_date(conn: sqlite3.Connection, initial_date: date) -> date:
    """Return the account's first planner-use date, recording it on first bootstrap."""
    conn.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('account_started_date', ?)",
        (initial_date.isoformat(),),
    )
    row = conn.execute(
        "SELECT value FROM settings WHERE key = 'account_started_date'"
    ).fetchone()
    return date.fromisoformat(row["value"])


def get_study_stats(
    conn: sqlite3.Connection,
    today: date | None = None,
    account_started: date | None = None,
) -> dict[str, Any]:
    """Return focus and timetable streaks plus a daily study-time history."""
    today = today or date.today()
    history_start = account_started or today - timedelta(days=13)
    if history_start > today:
        history_start = today
    focus_rows = conn.execute(
        """
        SELECT session_date, SUM(duration_minutes) AS duration_minutes
        FROM study_sessions
        WHERE mode = 'focus' AND session_date BETWEEN ? AND ?
        GROUP BY session_date
        ORDER BY session_date DESC
        """,
        (history_start.isoformat(), today.isoformat()),
    ).fetchall()
    focus_by_date = {row["session_date"]: int(row["duration_minutes"] or 0) for row in focus_rows}

    schedule_rows = conn.execute(
        """
        SELECT snapshot.activity_date, snapshot.required_count,
            COUNT(completion.slot_id) AS completed_count
        FROM schedule_day_snapshots AS snapshot
        LEFT JOIN timetable_completions AS completion
            ON completion.activity_date = snapshot.activity_date
        WHERE snapshot.activity_date BETWEEN ? AND ?
        GROUP BY snapshot.activity_date, snapshot.required_count
        ORDER BY snapshot.activity_date DESC
        """,
        (history_start.isoformat(), today.isoformat()),
    ).fetchall()
    completed_schedule_dates = {
        row["activity_date"]
        for row in schedule_rows
        if row["required_count"] > 0 and row["completed_count"] >= row["required_count"]
    }

    def streak_for(active_dates: set[str]) -> int:
        cursor = today if today.isoformat() in active_dates else today - timedelta(days=1)
        streak = 0
        while cursor.isoformat() in active_dates:
            streak += 1
            cursor -= timedelta(days=1)
        return streak

    history = [
        {
            "date": (today - timedelta(days=offset)).isoformat(),
            "duration_minutes": focus_by_date.get((today - timedelta(days=offset)).isoformat(), 0),
        }
        for offset in range((today - history_start).days, -1, -1)
    ]

    return {
        "focus_streak_days": streak_for({day for day, minutes in focus_by_date.items() if minutes > 0}),
        "schedule_streak_days": streak_for(completed_schedule_dates),
        "study_history": history,
    }


def apply_preset(preset: str, db_path: Path = DEFAULT_DB_PATH) -> None:
    """Reset workspace tables and apply a clean template preset."""
    with get_connection(db_path) as conn:
        for tbl in (
            "timetable_cells",
            "timetable_slots",
            "goals",
            "todos",
            "notes_items",
            "note_folders",
            "syllabus_topics",
            "study_sessions",
            "mock_tests",
            "subjects",
        ):
            conn.execute(f"DELETE FROM {tbl}")
        conn.execute("DELETE FROM settings WHERE key IN ('exam_name', 'exam_date')")
        _seed_initial_data(conn, preset=preset)


def rows_to_dicts(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    """Convert sqlite3.Row list to plain dicts."""
    return [dict(r) for r in rows]


def export_all_data(db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """Export all planner tables as a JSON-serializable snapshot."""
    tables = [
        "settings",
        "subjects",
        "timetable_slots",
        "timetable_cells",
        "goals",
        "todos",
        "note_folders",
        "notes_items",
        "syllabus_topics",
        "study_sessions",
        "mock_tests",
        "study_activity",
        "quiz_attempts",
    ]
    snapshot: dict[str, Any] = {"exported_at": datetime.now().isoformat(timespec="seconds")}
    with get_connection(db_path) as conn:
        for t in tables:
            snapshot[t] = rows_to_dicts(conn.execute(f"SELECT * FROM {t}").fetchall())
    return snapshot
