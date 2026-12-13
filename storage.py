"""Shared persistent data directory configuration."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def get_data_dir() -> Path:
    configured = os.environ.get("STUDYFLOW_DATA_DIR", "").strip()
    if not configured:
        return BASE_DIR / "data"
    path = Path(configured).expanduser()
    return path if path.is_absolute() else BASE_DIR / path
