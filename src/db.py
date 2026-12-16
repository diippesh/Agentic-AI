"""Users and conversation ownership, stored in SQLite."""

import hashlib
import hmac
import secrets
import sqlite3
import uuid
from contextlib import contextmanager

from src import config


@contextmanager
def _connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=10)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db():
    with _connect() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS users "
            "(username TEXT PRIMARY KEY, salt BLOB NOT NULL, password_hash BLOB NOT NULL)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS threads "
            "(id TEXT PRIMARY KEY, username TEXT NOT NULL, title TEXT NOT NULL, "
            "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
        )


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)


def create_user(username: str, password: str) -> None:
    username = username.strip().lower()
    if len(username) < 3:
        raise ValueError("Username must be at least 3 characters.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")
    salt = secrets.token_bytes(16)
    try:
        with _connect() as c:
            c.execute(
                "INSERT INTO users VALUES (?, ?, ?)", (username, salt, _hash(password, salt))
            )
    except sqlite3.IntegrityError:
        raise ValueError("That username is already taken.") from None


def verify_user(username: str, password: str) -> str | None:
    """Return the normalized username if the credentials are valid."""
    username = username.strip().lower()
    with _connect() as c:
        row = c.execute(
            "SELECT salt, password_hash FROM users WHERE username = ?", (username,)
        ).fetchone()
    if row and hmac.compare_digest(_hash(password, row[0]), row[1]):
        return username
    return None


def create_thread(username: str) -> str:
    thread_id = str(uuid.uuid4())
    with _connect() as c:
        c.execute(
            "INSERT INTO threads (id, username, title) VALUES (?, ?, 'New chat')",
            (thread_id, username),
        )
    return thread_id


def list_threads(username: str) -> list[tuple[str, str]]:
    with _connect() as c:
        return c.execute(
            "SELECT id, title FROM threads WHERE username = ? ORDER BY rowid DESC", (username,)
        ).fetchall()


def set_title_if_new(thread_id: str, text: str) -> None:
    title = " ".join(text.split())[:40] or "New chat"
    with _connect() as c:
        c.execute(
            "UPDATE threads SET title = ? WHERE id = ? AND title = 'New chat'", (title, thread_id)
        )


def rename_thread(thread_id: str, username: str, title: str) -> bool:
    """Rename a thread. Scoped to username so one user can't rename another's chat."""
    title = " ".join(title.split())[:40] or "New chat"
    with _connect() as c:
        cursor = c.execute(
            "UPDATE threads SET title = ? WHERE id = ? AND username = ?",
            (title, thread_id, username),
        )
    return cursor.rowcount > 0


def delete_thread(thread_id: str, username: str) -> bool:
    """Delete a thread's ownership row. Returns True if it existed and belonged to username.

    Caller is responsible for also clearing the checkpointer state and any
    per-thread PDF index for this thread_id.
    """
    with _connect() as c:
        cursor = c.execute(
            "DELETE FROM threads WHERE id = ? AND username = ?", (thread_id, username)
        )
    return cursor.rowcount > 0
