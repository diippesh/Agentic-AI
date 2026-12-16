"""Job application tracker, exposed as an MCP server over stdio.

Run with: python -m src.mcp_servers.job_tracker
The owner of the data comes from the JOB_TRACKER_USER environment variable,
so it is set by the host app and can never be chosen by the LLM.
"""

import os
import sqlite3
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("job-tracker", log_level="WARNING")

Status = Literal["Saved", "Applied", "Interviewing", "Offer", "Rejected"]
COLUMNS = ["id", "company", "role", "status", "location", "link", "notes", "applied_on"]


def _user() -> str:
    return os.getenv("JOB_TRACKER_USER") or "local"


@contextmanager
def _connect():
    data_dir = Path(os.getenv("DATA_DIR") or "data")
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(data_dir / "jobs.db", timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS applications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL, company TEXT NOT NULL, role TEXT NOT NULL,
                    status TEXT NOT NULL, location TEXT NOT NULL, link TEXT NOT NULL,
                    notes TEXT NOT NULL, applied_on TEXT NOT NULL)"""
            )
            yield conn
    finally:
        conn.close()


def fetch_applications(username: str, status: str = "") -> list[dict]:
    query = f"SELECT {', '.join(COLUMNS)} FROM applications WHERE username = ?"
    params = [username]
    if status:
        query += " AND status = ?"
        params.append(status)
    with _connect() as conn:
        return [dict(r) for r in conn.execute(query + " ORDER BY id DESC", params)]


@mcp.tool()
def add_application(
    company: str,
    role: str,
    status: Status = "Applied",
    location: str = "",
    link: str = "",
    notes: str = "",
    applied_on: str = "",
) -> str:
    """Save a new job application. applied_on is YYYY-MM-DD and defaults to today."""
    if not company.strip() or not role.strip():
        return "Company and role are both required."
    try:
        day = date.fromisoformat(applied_on) if applied_on else date.today()
    except ValueError:
        return "applied_on must be a date in YYYY-MM-DD format."
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO applications (username, company, role, status, location, link, notes, applied_on) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (_user(), company.strip(), role.strip(), status, location, link, notes, day.isoformat()),
        )
    return f"Saved application #{cursor.lastrowid}: {role} at {company} ({status})."


@mcp.tool()
def list_applications(status: Status | None = None) -> str:
    """List the user's saved job applications with their ids, optionally filtered by status."""
    rows = fetch_applications(_user(), status or "")
    if not rows:
        return "No job applications found."
    lines = []
    for r in rows:
        line = f"#{r['id']} | {r['company']} | {r['role']} | {r['status']} | {r['applied_on']}"
        extras = [r[k] for k in ("location", "link", "notes") if r[k]]
        lines.append(" | ".join([line, *extras]))
    return "\n".join(lines)


@mcp.tool()
def update_application(
    application_id: int,
    status: Status | None = None,
    company: str = "",
    role: str = "",
    location: str = "",
    link: str = "",
    notes: str = "",
) -> str:
    """Update a saved application. Only the fields that are provided are changed."""
    values = {
        "status": status, "company": company, "role": role,
        "location": location, "link": link, "notes": notes,
    }
    changes = {k: v for k, v in values.items() if v}
    if not changes:
        return "Nothing to update."
    assignments = ", ".join(f"{k} = ?" for k in changes)
    with _connect() as conn:
        cursor = conn.execute(
            f"UPDATE applications SET {assignments} WHERE id = ? AND username = ?",
            [*changes.values(), application_id, _user()],
        )
    if not cursor.rowcount:
        return f"Application #{application_id} was not found."
    return f"Updated application #{application_id}."


@mcp.tool()
def delete_application(application_id: int) -> str:
    """Permanently delete a saved job application by id."""
    with _connect() as conn:
        cursor = conn.execute(
            "DELETE FROM applications WHERE id = ? AND username = ?", (application_id, _user())
        )
    if not cursor.rowcount:
        return f"Application #{application_id} was not found."
    return f"Deleted application #{application_id}."


if __name__ == "__main__":
    mcp.run()
