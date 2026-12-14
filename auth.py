"""Email credentials, verified Google identity linking, and opaque sessions."""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import database
from storage import get_data_dir

DEFAULT_AUTH_DB_PATH = get_data_dir() / "auth.db"
PASSWORD_ITERATIONS = 600_000
SESSION_TTL_SECONDS = 7 * 24 * 60 * 60
EMAIL_TOKEN_TTL_SECONDS = 24 * 60 * 60
RESET_TOKEN_TTL_SECONDS = 60 * 60
_DUMMY_SALT = bytes.fromhex("9d41c2f8670a53c81e4b760fa2d385bc")
_DUMMY_HASH = hashlib.pbkdf2_hmac(
    "sha256", b"not-a-real-password", _DUMMY_SALT, PASSWORD_ITERATIONS, dklen=32
)
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,189}$")
_auth_db_init_lock = threading.Lock()
_initialized_auth_dbs: set[Path] = set()


class EmailNotVerifiedError(Exception):
    """Raised when valid credentials belong to an unverified email."""


class EmailAccountExistsError(Exception):
    """Raised when a password account already exists for an email."""


class GoogleAccountExistsError(Exception):
    """Raised when an email belongs to an existing Google planner."""


class GoogleEmailLinkRequired(Exception):
    """Raised when Google and password credentials must be linked explicitly."""


class GoogleAccountNotFoundError(ValueError):
    """Raised when Google sign-in is attempted before an account is created."""


def _connect(path: Path) -> sqlite3.Connection | database.PostgresConnection:
    return database.connect(path)


@contextmanager
def _connection(path: Path) -> Iterator[sqlite3.Connection]:
    conn = _connect(path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_auth_db(path: Path = DEFAULT_AUTH_DB_PATH) -> None:
    resolved_path = path.resolve()
    with _auth_db_init_lock:
        if resolved_path in _initialized_auth_dbs and (
            database.postgres_enabled() or resolved_path.is_file()
        ):
            return
        with _connection(resolved_path) as conn:
            if database.postgres_enabled():
                conn.execute(
                    "SELECT pg_advisory_xact_lock(hashtext(current_schema())::bigint)"
                ).fetchone()
            conn.executescript(
                """
            CREATE TABLE IF NOT EXISTS email_accounts (
                email TEXT PRIMARY KEY COLLATE NOCASE,
                subject TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                password_salt TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                email_verified INTEGER NOT NULL DEFAULT 0,
                verification_hash TEXT NOT NULL DEFAULT '',
                verification_expires_at INTEGER NOT NULL DEFAULT 0,
                reset_hash TEXT NOT NULL DEFAULT '',
                reset_expires_at INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS google_identities (
                google_sub TEXT PRIMARY KEY,
                email TEXT NOT NULL COLLATE NOCASE,
                subject TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_google_identity_email ON google_identities(email);

            CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash TEXT PRIMARY KEY,
                subject TEXT NOT NULL,
                email TEXT NOT NULL,
                name TEXT NOT NULL,
                expires_at INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_auth_sessions_expiry ON auth_sessions(expires_at);
            """
            )
            legacy_accounts = conn.execute(
                """
                SELECT email FROM email_accounts AS account
                WHERE email_verified = 0
                  AND EXISTS (
                    SELECT 1 FROM google_identities AS identity
                    WHERE identity.subject = account.subject
                  )
                """
            ).fetchall()
            for account in legacy_accounts:
                conn.execute(
                    "UPDATE email_accounts SET subject = ? WHERE email = ?",
                    (f"email:{uuid.uuid4()}", account["email"]),
                )
        _initialized_auth_dbs.add(resolved_path)


def normalize_email(email: str) -> str:
    normalized = email.strip().casefold()
    if len(normalized) > 254 or not _EMAIL_RE.fullmatch(normalized):
        raise ValueError("Enter a valid email address.")
    return normalized


def validate_password(password: str) -> None:
    if len(password) < 12:
        raise ValueError("Use a password with at least 12 characters.")
    if len(password) > 128:
        raise ValueError("Password must be 128 characters or fewer.")


def _password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS, dklen=32
    )


def _token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_email_account(
    email: str,
    name: str,
    password: str,
    path: Path = DEFAULT_AUTH_DB_PATH,
) -> dict[str, str]:
    init_auth_db(path)
    normalized_email = normalize_email(email)
    validate_password(password)
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 100:
        raise ValueError("Enter a name between 1 and 100 characters.")

    salt = secrets.token_bytes(16)
    password_hash = _password_digest(password, salt).hex()
    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT email_verified, subject FROM email_accounts WHERE email = ?",
            (normalized_email,),
        ).fetchone()
        if existing:
            raise EmailAccountExistsError("An account already exists for this email. Please log in.")

        google_identity = conn.execute(
            "SELECT subject FROM google_identities WHERE email = ? LIMIT 1",
            (normalized_email,),
        ).fetchone()
        if google_identity:
            raise GoogleAccountExistsError(
                "This email already has a Google StudyFlow account. Continue with Google to add password sign-in."
            )

        subject = f"email:{uuid.uuid4()}"
        subject_owner = conn.execute(
            "SELECT email FROM email_accounts WHERE subject = ?", (subject,)
        ).fetchone()
        if subject_owner and subject_owner["email"] != normalized_email:
            raise ValueError("This planner identity is already connected to another email address.")
        conn.execute(
            """
            INSERT INTO email_accounts (
                email, subject, name, password_salt, password_hash,
                email_verified, verification_hash, verification_expires_at, created_at
            ) VALUES (?, ?, ?, ?, ?, 0, '', 0, datetime('now'))
            """,
            (
                normalized_email,
                subject,
                clean_name,
                salt.hex(),
                password_hash,
            ),
        )
    return {
        "sub": subject,
        "email": normalized_email,
        "name": clean_name,
        "picture": "",
    }


def verify_email_token(token: str, path: Path = DEFAULT_AUTH_DB_PATH) -> bool:
    if not token or len(token) > 256:
        return False
    init_auth_db(path)
    now = int(time.time())
    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT email FROM email_accounts
            WHERE verification_hash = ? AND verification_expires_at >= ?
            """,
            (_token_digest(token), now),
        ).fetchone()
        if not row:
            return False
        conn.execute(
            """
            UPDATE email_accounts
            SET email_verified = 1, verification_hash = '', verification_expires_at = 0
            WHERE email = ?
            """,
            (row["email"],),
        )
    return True


def authenticate_password(
    email: str, password: str, path: Path = DEFAULT_AUTH_DB_PATH
) -> dict[str, str] | None:
    init_auth_db(path)
    normalized_email = normalize_email(email)
    with _connection(path) as conn:
        row = conn.execute(
            """
            SELECT email, subject, name, password_salt, password_hash
            FROM email_accounts WHERE email = ?
            """,
            (normalized_email,),
        ).fetchone()
    salt = bytes.fromhex(row["password_salt"]) if row else _DUMMY_SALT
    expected_hash = bytes.fromhex(row["password_hash"]) if row else _DUMMY_HASH
    password_hash = _password_digest(password, salt)
    if not hmac.compare_digest(password_hash, expected_hash) or not row:
        return None
    return {
        "sub": row["subject"],
        "email": row["email"],
        "name": row["name"],
        "picture": "",
    }


def issue_session(profile: dict[str, str], path: Path = DEFAULT_AUTH_DB_PATH) -> str:
    token = f"sf1_{secrets.token_urlsafe(32)}"
    now = int(time.time())
    init_auth_db(path)
    with _connection(path) as conn:
        conn.execute(
            """
            INSERT INTO auth_sessions (token_hash, subject, email, name, expires_at, created_at)
            VALUES (?, ?, ?, ?, ?, datetime('now'))
            """,
            (
                _token_digest(token),
                profile["sub"],
                profile["email"],
                profile.get("name", ""),
                now + SESSION_TTL_SECONDS,
            ),
        )
        conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (now,))
    return token


def authenticate_session(token: str, path: Path = DEFAULT_AUTH_DB_PATH) -> dict[str, str] | None:
    if not token.startswith("sf1_") or len(token) > 128:
        return None
    init_auth_db(path)
    with _connection(path) as conn:
        row = conn.execute(
            """
            SELECT subject, email, name FROM auth_sessions
            WHERE token_hash = ? AND expires_at >= ?
            """,
            (_token_digest(token), int(time.time())),
        ).fetchone()
    if not row:
        return None
    return {
        "sub": row["subject"],
        "email": row["email"],
        "name": row["name"],
        "picture": "",
    }


def revoke_session(token: str, path: Path = DEFAULT_AUTH_DB_PATH) -> None:
    if not token.startswith("sf1_") or len(token) > 128:
        return
    init_auth_db(path)
    with _connection(path) as conn:
        conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_digest(token),))


def resolve_google_identity(
    profile: dict[str, Any],
    path: Path = DEFAULT_AUTH_DB_PATH,
) -> str:
    email = normalize_email(str(profile.get("email", "")))
    if profile.get("email_verified") is not True:
        raise ValueError("Google must confirm this email address before linking accounts.")
    google_sub = str(profile.get("sub", "")).strip()
    if not google_sub:
        raise ValueError("Google token is missing its subject.")

    init_auth_db(path)
    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        by_sub = conn.execute(
            "SELECT subject FROM google_identities WHERE google_sub = ?", (google_sub,)
        ).fetchone()
        if by_sub:
            subject = by_sub["subject"]
            return subject

        email_account = conn.execute(
            "SELECT subject, email_verified FROM email_accounts WHERE email = ?", (email,)
        ).fetchone()
        if email_account and not email_account["email_verified"]:
            raise GoogleEmailLinkRequired(
                "A StudyFlow password account already uses this email. Enter its password once to link Google."
            )

        google_email_identity = conn.execute(
            "SELECT subject FROM google_identities WHERE email = ? LIMIT 1", (email,)
        ).fetchone()
        if not email_account and not google_email_identity:
            raise GoogleAccountNotFoundError(
                "No StudyFlow account is linked to this Google account. "
                "Create an account with your email and a password first."
            )
        if email_account and google_email_identity and email_account["subject"] != google_email_identity["subject"]:
            raise ValueError("This Google account is already connected to a different study space.")
        subject = (
            email_account["subject"]
            if email_account
            else google_email_identity["subject"]
            if google_email_identity
            else google_sub
        )

        conn.execute(
            """
            INSERT INTO google_identities (google_sub, email, subject, created_at)
            VALUES (?, ?, ?, datetime('now'))
            """,
            (google_sub, email, subject),
        )
    return subject


def link_google_to_email_account(
    profile: dict[str, Any],
    password: str,
    path: Path = DEFAULT_AUTH_DB_PATH,
) -> dict[str, str] | None:
    email = normalize_email(str(profile.get("email", "")))
    if profile.get("email_verified") is not True:
        raise ValueError("Google must confirm this email address before linking accounts.")
    google_sub = str(profile.get("sub", "")).strip()
    if not google_sub:
        raise ValueError("Google token is missing its subject.")

    account = authenticate_password(email, password, path)
    if not account:
        return None

    init_auth_db(path)
    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        account_row = conn.execute(
            "SELECT subject FROM email_accounts WHERE email = ?", (email,)
        ).fetchone()
        if not account_row:
            return None

        google_row = conn.execute(
            "SELECT subject FROM google_identities WHERE google_sub = ?", (google_sub,)
        ).fetchone()
        linked_by_email = conn.execute(
            "SELECT subject FROM google_identities WHERE email = ? LIMIT 1", (email,)
        ).fetchone()
        if google_row and google_row["subject"] != account_row["subject"]:
            if not linked_by_email or google_row["subject"] != linked_by_email["subject"]:
                raise ValueError("This Google account is already connected to a different study space.")
        subject = linked_by_email["subject"] if linked_by_email else account_row["subject"]
        owner = conn.execute(
            "SELECT email FROM email_accounts WHERE subject = ? AND email != ?",
            (subject, email),
        ).fetchone()
        if owner:
            raise ValueError("This Google identity is already connected to another email account.")

        conn.execute(
            """
            INSERT INTO google_identities (google_sub, email, subject, created_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT(google_sub) DO UPDATE SET email = excluded.email, subject = excluded.subject
            """,
            (google_sub, email, subject),
        )
        conn.execute(
            """
            UPDATE email_accounts
            SET subject = ?, email_verified = 1, verification_hash = '',
                verification_expires_at = 0
            WHERE email = ?
            """,
            (subject, email),
        )
        account["sub"] = subject
    return account


def link_email_password_to_google(
    profile: dict[str, Any],
    name: str,
    password: str,
    path: Path = DEFAULT_AUTH_DB_PATH,
    expected_email: str = "",
) -> dict[str, str]:
    email = normalize_email(str(profile.get("email", "")))
    if profile.get("email_verified") is not True:
        raise ValueError("Google must confirm this email address before linking accounts.")
    if expected_email and normalize_email(expected_email) != email:
        raise ValueError("The Google account email must match the email entered for this account.")
    google_sub = str(profile.get("sub", "")).strip()
    if not google_sub:
        raise ValueError("Google token is missing its subject.")
    validate_password(password)
    clean_name = name.strip()
    if not clean_name or len(clean_name) > 100:
        raise ValueError("Enter a name between 1 and 100 characters.")

    salt = secrets.token_bytes(16)
    password_hash = _password_digest(password, salt).hex()
    init_auth_db(path)
    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing_account = conn.execute(
            "SELECT subject FROM email_accounts WHERE email = ?", (email,)
        ).fetchone()
        if existing_account:
            raise EmailAccountExistsError(
                "A StudyFlow password account already exists for this email. Sign in with email to link Google."
            )

        google_identity = conn.execute(
            "SELECT subject FROM google_identities WHERE google_sub = ?", (google_sub,)
        ).fetchone()
        email_identity = conn.execute(
            "SELECT subject FROM google_identities WHERE email = ? LIMIT 1", (email,)
        ).fetchone()
        if google_identity and email_identity and google_identity["subject"] != email_identity["subject"]:
            raise ValueError("This Google account is already connected to a different study space.")
        subject = (
            google_identity["subject"]
            if google_identity
            else email_identity["subject"]
            if email_identity
            else google_sub
        )
        password_account = conn.execute(
            "SELECT email FROM email_accounts WHERE subject = ?", (subject,)
        ).fetchone()
        if password_account and password_account["email"] != email:
            raise EmailAccountExistsError(
                "This Google planner already has password sign-in with another email address."
            )
        conn.execute(
            """
            INSERT INTO google_identities (google_sub, email, subject, created_at)
            VALUES (?, ?, ?, datetime('now'))
            ON CONFLICT(google_sub) DO UPDATE SET email = excluded.email
            """,
            (google_sub, email, subject),
        )
        conn.execute(
            """
            INSERT INTO email_accounts (
                email, subject, name, password_salt, password_hash,
                email_verified, created_at
            ) VALUES (?, ?, ?, ?, ?, 1, datetime('now'))
            """,
            (email, subject, clean_name, salt.hex(), password_hash),
        )
    return {"sub": subject, "email": email, "name": clean_name, "picture": ""}


def create_password_reset_token(
    email: str, path: Path = DEFAULT_AUTH_DB_PATH
) -> str | None:
    normalized_email = normalize_email(email)
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    init_auth_db(path)
    with _connection(path) as conn:
        cur = conn.execute(
            """
            UPDATE email_accounts
            SET reset_hash = ?, reset_expires_at = ?
            WHERE email = ?
            """,
            (_token_digest(token), now + RESET_TOKEN_TTL_SECONDS, normalized_email),
        )
    return token if cur.rowcount else None


def reset_password(
    token: str, new_password: str, path: Path = DEFAULT_AUTH_DB_PATH
) -> bool:
    validate_password(new_password)
    if not token or len(token) > 256:
        return False
    init_auth_db(path)
    salt = secrets.token_bytes(16)
    password_hash = _password_digest(new_password, salt).hex()
    now = int(time.time())
    with _connection(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT email, subject FROM email_accounts
            WHERE reset_hash = ? AND reset_expires_at >= ?
            """,
            (_token_digest(token), now),
        ).fetchone()
        if not row:
            return False
        conn.execute(
            """
            UPDATE email_accounts
            SET password_salt = ?, password_hash = ?, reset_hash = '', reset_expires_at = 0,
                email_verified = 1
            WHERE email = ?
            """,
            (salt.hex(), password_hash, row["email"]),
        )
        conn.execute("DELETE FROM auth_sessions WHERE subject = ?", (row["subject"],))
    return True

