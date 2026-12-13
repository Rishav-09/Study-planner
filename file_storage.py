"""Local uploads for development and private Supabase Storage for Vercel."""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

import database


def _supabase_settings() -> tuple[str, str, str]:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    bucket = os.environ.get("SUPABASE_STORAGE_BUCKET", "studyflow-notes").strip()
    if not url or not key or not bucket:
        raise RuntimeError(
            "SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY, and a storage bucket are required for hosted file uploads."
        )
    return url, key, bucket


def _object_path(db_path: Path, stored_name: str) -> str:
    if not stored_name or Path(stored_name).name != stored_name:
        raise ValueError("Invalid stored file name.")
    return f"{database.schema_for_path(db_path)}/{stored_name}"


def _request(method: str, db_path: Path, stored_name: str, data: bytes | None = None, content_type: str = "") -> bytes:
    url, key, bucket = _supabase_settings()
    object_path = quote(_object_path(db_path, stored_name), safe="/")
    headers = {
        "Authorization": f"Bearer {key}",
        "apikey": key,
        "Content-Type": content_type or "application/octet-stream",
    }
    if method == "POST":
        headers["x-upsert"] = "true"
    request = Request(
        f"{url}/storage/v1/object/{quote(bucket, safe='')}/{object_path}",
        data=data,
        method=method,
        headers=headers,
    )
    try:
        with urlopen(request, timeout=30) as response:
            return response.read()
    except HTTPError as exc:
        if exc.code == 404 and method == "GET":
            raise FileNotFoundError("Uploaded note file was not found in storage.") from exc
        raise RuntimeError(f"Supabase Storage request failed with HTTP {exc.code}.") from exc
    except URLError as exc:
        raise RuntimeError("Could not reach Supabase Storage.") from exc


def save_upload(data: bytes, stored_name: str, uploads_dir: Path, db_path: Path) -> None:
    if database.postgres_enabled():
        _request("POST", db_path, stored_name, data, "application/octet-stream")
        return
    uploads_dir.mkdir(parents=True, exist_ok=True)
    (uploads_dir / stored_name).write_bytes(data)


def read_upload(stored_name: str, uploads_dir: Path, db_path: Path) -> bytes:
    if database.postgres_enabled():
        return _request("GET", db_path, stored_name)
    target = (uploads_dir / stored_name).resolve()
    if not str(target).startswith(str(uploads_dir.resolve())) or not target.is_file():
        raise FileNotFoundError("Stored file is missing.")
    return target.read_bytes()


def delete_upload(stored_name: str, uploads_dir: Path, db_path: Path) -> None:
    if database.postgres_enabled():
        url, key, bucket = _supabase_settings()
        request = Request(
            f"{url}/storage/v1/object/{quote(bucket, safe='')}",
            data=json.dumps(
                {"prefixes": [_object_path(db_path, stored_name)]}
            ).encode("utf-8"),
            method="DELETE",
            headers={
                "Authorization": f"Bearer {key}",
                "apikey": key,
                "Content-Type": "application/json",
            },
        )
        try:
            with urlopen(request, timeout=30):
                return
        except HTTPError as exc:
            if exc.code != 404:
                raise RuntimeError(
                    f"Supabase Storage delete failed with HTTP {exc.code}."
                ) from exc
        except URLError as exc:
            raise RuntimeError("Could not reach Supabase Storage.") from exc
        return
    target = (uploads_dir / stored_name).resolve()
    if target.parent == uploads_dir.resolve() and target.is_file():
        target.unlink(missing_ok=True)
