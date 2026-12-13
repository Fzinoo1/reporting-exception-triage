"""Audit trail: every pipeline step writes a row."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime


def now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def record(
    conn: sqlite3.Connection,
    stage: str,
    detail: dict,
    *,
    exception_id: str | None = None,
    issue_id: str | None = None,
    actor: str = "pipeline",
) -> None:
    conn.execute(
        "INSERT INTO audit_log (ts, exception_id, issue_id, stage, actor, detail) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (now(), exception_id, issue_id, stage, actor, json.dumps(detail, sort_keys=True)),
    )
