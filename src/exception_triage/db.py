"""SQLite helpers and SQL file loading."""

from __future__ import annotations

import sqlite3
from importlib import resources
from pathlib import Path


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def read_sql(name: str) -> str:
    """Read a .sql file shipped in the package, e.g. 'issues/ki_001.sql'."""
    return resources.files("exception_triage").joinpath("sql", name).read_text()


def strip_sql(text: str) -> str:
    """Drop comment lines and a trailing semicolon so a query can be embedded in a CTE."""
    lines = [ln for ln in text.splitlines() if not ln.strip().startswith("--")]
    return "\n".join(lines).strip().rstrip(";")


def apply_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(read_sql("schema.sql"))
