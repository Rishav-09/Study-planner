"""SQLite database layer for the CDS Study Planner web application."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
DEFAULT_DB_PATH = DATA_DIR / "planner.db"


@contextmanager
def get_connection(db_path: Path = DEFAULT_DB_PATH) -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection, commit/rollback on exit, and close it."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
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
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection(db_path) as conn:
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

        # Seed default settings & starter data only on a fresh database
        existing_subjects = conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0]
        if existing_subjects == 0:
            _seed_initial_data(conn)
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('has_seen_guide', '0')"
        )
        conn.execute(
            "INSERT OR IGNORE INTO settings (key, value) VALUES ('workspace_title', 'STUDYFLOW')"
        )
        # Ensure today's visit is recorded so streak starts automatically on first open
        today_str = date.today().isoformat()
        conn.execute(
            "INSERT OR IGNORE INTO study_activity (activity_date, actions_count, last_action) VALUES (?, 1, 'visit')",
            (today_str,),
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
            ("streak_days", "3"),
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
    second_sub = subjects[1][0] if len(subjects) > 1 else first_sub
    third_sub = subjects[2][0] if len(subjects) > 2 else first_sub
    rev_sub = subjects[-1][0]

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
        sample_cells = [
            (slot_ids[0], 0, "Morning Concept Reading", third_sub),
            (slot_ids[0], 2, "Quick Flashcards & Notes", rev_sub),
            (slot_ids[0], 4, "Timed Practice Warmup", first_sub),
            (slot_ids[0], 6, "Weekly Full Practice Test", rev_sub),
            (slot_ids[1], 0, "Deep Problem Solving", first_sub),
            (slot_ids[1], 1, "Core Chapter Study", second_sub),
            (slot_ids[1], 2, "Practice Set & Proofs", first_sub),
            (slot_ids[1], 3, "Concept Mastery Session", second_sub),
            (slot_ids[1], 4, "Topic Quiz + Review", first_sub),
            (slot_ids[1], 5, "Previous Papers Timed Set", rev_sub),
            (slot_ids[2], 0, "Notes & Summary Writing", second_sub),
            (slot_ids[2], 1, "Core Theory + Examples", third_sub),
            (slot_ids[2], 3, "Diagrams & Key Formulas", second_sub),
            (slot_ids[2], 5, "Weak Area Repair", first_sub),
            (slot_ids[3], 0, "Daily Revision Block", rev_sub),
            (slot_ids[3], 2, "Reading & Comprehension", third_sub),
            (slot_ids[3], 4, "Weekly Goal Check-in", rev_sub),
        ]
        for slot_id, day_idx, title, subj_name in sample_cells:
            conn.execute(
                "INSERT INTO timetable_cells (slot_id, day_index, title, subject_id, notes) VALUES (?, ?, ?, ?, '')",
                (slot_id, day_idx, title, sub_map.get(subj_name)),
            )

        week_end = (today + timedelta(days=(6 - today.weekday()))).isoformat()
        month_end = (today.replace(day=28)).isoformat()
        sample_goals = [
            ("daily", "Complete today's core chapter notes", sub_map[second_sub], today.isoformat(), 0),
            ("daily", "Solve 25 timed practice questions", sub_map[first_sub], today.isoformat(), 1),
            ("weekly", "Finish full unit + review weak concepts", sub_map[first_sub], week_end, 0),
            ("weekly", "Attempt 2 timed sectional tests", sub_map[rev_sub], week_end, 0),
            ("monthly", "Complete 4 full mock tests & mistake log", sub_map[rev_sub], month_end, 0),
        ]
        for scope, title, subj_id, t_date, done in sample_goals:
            conn.execute(
                """
                INSERT INTO goals (scope, title, subject_id, target_date, notes, completed, created_at, completed_at)
                VALUES (?, ?, ?, ?, '', ?, ?, ?)
                """,
                (scope, title, subj_id, t_date, done, now_iso, now_iso if done else ""),
            )

        sample_todos = [
            ("Upload handwritten chapter notes into Notes Vault", "high", sub_map[second_sub], today.isoformat(), 0),
            ("Customize my timetable colours & study blocks", "medium", sub_map[first_sub], today.isoformat(), 0),
            ("Review mistake notebook before sleep", "low", sub_map[rev_sub], "", 1),
        ]
        for title, prio, subj_id, due, done in sample_todos:
            conn.execute(
                """
                INSERT INTO todos (title, priority, subject_id, due_date, completed, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (title, prio, subj_id, due, done, now_iso),
            )

        for subj_id, chapter, status, rev, rev_date in [
            (sub_map[first_sub], "Foundations & Core Formulas", "mastered", 0, ""),
            (sub_map[first_sub], "Probability & Problem Sets", "studying", 1, today.isoformat()),
            (sub_map[second_sub], "Key Concepts & Diagrams", "studying", 1, today.isoformat()),
            (sub_map[third_sub], "Comprehension & Writing Practice", "revised", 0, ""),
            (sub_map[rev_sub], "Full Syllabus Mock Review", "not_started", 0, ""),
        ]:
            conn.execute(
                """
                INSERT INTO syllabus_topics (subject_id, chapter, status, needs_revision, revision_stage, next_revision_date)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (subj_id, chapter, status, rev, rev_date),
            )

        for offset, mins, subj in [(4, 80, first_sub), (3, 105, second_sub), (2, 60, third_sub), (1, 120, first_sub), (0, 50, rev_sub)]:
            d = (today - timedelta(days=offset)).isoformat()
            conn.execute(
                "INSERT INTO study_sessions (subject_id, duration_minutes, mode, session_date, created_at) VALUES (?, ?, 'focus', ?, ?)",
                (sub_map[subj], mins, d, now_iso),
            )

        for title, paper, score, max_m, acc, t_date, weak in [
            ("Diagnostic Test #1", "Full Test", 64.0, 100, 70.0, (today - timedelta(days=10)).isoformat(), "Probability, Time Management"),
            ("Practice Mock #2", "Full Test", 78.0, 100, 81.5, (today - timedelta(days=3)).isoformat(), "Formula Recall"),
        ]:
            conn.execute(
                """
                INSERT INTO mock_tests (title, paper, score, max_marks, accuracy, test_date, weak_topics, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '', ?)
                """,
                (title, paper, score, max_m, acc, t_date, weak, now_iso),
            )

    # Always create a Welcome / Start Here folder + user guide note + subject folders
    conn.execute(
        "INSERT INTO note_folders (name, parent_id, color, created_at) VALUES (?, NULL, ?, ?)",
        ("Start Here — Guide", "#4f46e5", now_iso),
    )
    guide_folder_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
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

    if preset != "blank":
        conn.execute(
            "INSERT INTO note_folders (name, parent_id, color, created_at) VALUES (?, NULL, ?, ?)",
            (second_sub, "#059669", now_iso),
        )
        s2_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            "INSERT INTO note_folders (name, parent_id, color, created_at) VALUES (?, ?, ?, ?)",
            ("Reproduction", s2_id, "#10b981", now_iso),
        )
        repro_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute(
            """
            INSERT INTO notes_items (
                folder_id, title, item_type, content, tags, needs_revision,
                revision_stage, next_revision_date, created_at, updated_at
            ) VALUES (?, ?, 'markdown', ?, ?, 1, 0, ?, ?, ?)
            """,
            (
                repro_id,
                "Reproduction Key Concepts",
                "# Reproduction — Quick Notes\n\n"
                "- **Binary Fission**: Asexual reproduction where a single cell splits into two identical daughter cells (seen in *Amoeba*).\n"
                "- **Multiple Fission**: Nucleus divides repeatedly to form many daughter cells inside a cyst (seen in *Plasmodium*).\n"
                "- **Budding**: New organism develops from an outgrowth/bud on the parent body (seen in *Hydra* and *Yeast*).\n"
                "- **Stamen**: Male reproductive organ of a flower consisting of **anther** (produces pollen) and **filament**.\n"
                "- **Pistil / Carpel**: Female reproductive part of a flower made of **stigma**, **style**, and **ovary**.\n"
                "- **Double Fertilization**: Unique to angiosperms; one sperm fuses with the egg (zygote) and the other fuses with polar nuclei (endosperm).\n"
                "- **Fallopian Tube (Ampulla)**: Exact site of fertilization in humans before the zygote implants in the uterus.\n"
                "- **Placenta**: Specialized tissue connecting fetus to uterine wall for nutrition, oxygen supply, and waste removal.\n",
                "biology, reproduction, revision",
                today.isoformat(),
                now_iso,
                now_iso,
            ),
        )
        conn.execute(
            "INSERT INTO note_folders (name, parent_id, color, created_at) VALUES (?, NULL, ?, ?)",
            ("Mistake Vault", "#e11d48", now_iso),
        )

    # Seed today's activity so the streak starts live at 1+ days and tracks daily from here
    conn.execute(
        "INSERT OR IGNORE INTO study_activity (activity_date, actions_count, last_action) VALUES (?, 1, 'visit')",
        (today.isoformat(),),
    )


def record_daily_activity(db_path: Path = DEFAULT_DB_PATH, action: str = "study") -> dict[str, Any]:
    """Log today's study activity and return updated streak summary."""
    today_str = date.today().isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            """
            INSERT INTO study_activity (activity_date, actions_count, last_action)
            VALUES (?, 1, ?)
            ON CONFLICT(activity_date) DO UPDATE SET
                actions_count = actions_count + 1,
                last_action = excluded.last_action
            """,
            (today_str, action),
        )
        return compute_streak(conn)


def compute_streak(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute consecutive active study days up to today, plus last 14 days history."""
    rows = conn.execute(
        "SELECT activity_date, actions_count FROM study_activity ORDER BY activity_date DESC"
    ).fetchall()
    date_counts = {r["activity_date"]: r["actions_count"] for r in rows}

    today = date.today()
    today_iso = today.isoformat()
    yesterday_iso = (today - timedelta(days=1)).isoformat()

    streak = 0
    start_date = today_iso
    cursor = today if today_iso in date_counts else (today - timedelta(days=1) if yesterday_iso in date_counts else None)
    if cursor is not None:
        while cursor.isoformat() in date_counts:
            streak += 1
            start_date = cursor.isoformat()
            cursor -= timedelta(days=1)

    last_14 = []
    for offset in range(13, -1, -1):
        d_iso = (today - timedelta(days=offset)).isoformat()
        last_14.append({"date": d_iso, "active": d_iso in date_counts, "actions": date_counts.get(d_iso, 0)})

    # Keep settings.streak_days synced with real calculated streak
    conn.execute(
        "INSERT INTO settings (key, value) VALUES ('streak_days', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(streak),),
    )
    return {
        "streak_days": streak,
        "streak_start_date": start_date if streak > 0 else "",
        "today_actions": date_counts.get(today_iso, 0),
        "history": last_14,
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
