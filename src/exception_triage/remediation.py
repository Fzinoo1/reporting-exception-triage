"""Remediation requests and approvals."""

from __future__ import annotations

import sqlite3

from . import audit
from .config import Settings


class NotFoundError(Exception):
    pass


class ForbiddenError(Exception):
    pass


class ConflictError(Exception):
    pass


def _next_id(conn: sqlite3.Connection) -> str:
    n = conn.execute("SELECT count(*) FROM remediation_requests").fetchone()[0]
    return f"R{n + 1:04d}"


def ensure_request(conn: sqlite3.Connection, issue: dict, impact: dict, settings: Settings) -> dict:
    """Return the open request for an issue, creating one if needed."""
    row = conn.execute(
        "SELECT * FROM remediation_requests WHERE issue_id = ? AND status != 'rejected' "
        "ORDER BY request_id DESC LIMIT 1",
        (issue["issue_id"],),
    ).fetchone()
    if row is not None:
        return dict(row)
    needs = (
        impact["impacted_count"] > settings.approval_count_limit
        or impact["impacted_notional_usd"] > settings.approval_usd_limit
    )
    req = {
        "request_id": _next_id(conn),
        "issue_id": issue["issue_id"],
        "impacted_count": impact["impacted_count"],
        "impacted_notional_usd": impact["impacted_notional_usd"],
        "requires_approval": int(needs),
        "required_approver": issue["approver"] if needs else None,
        "status": "pending" if needs else "not_required",
        "decided_by": None,
        "decided_ts": None,
        "comment": None,
        "created_ts": audit.now(),
    }
    conn.execute(
        f"INSERT INTO remediation_requests ({', '.join(req)}) VALUES ({', '.join('?' * len(req))})",
        tuple(req.values()),
    )
    audit.record(
        conn,
        "action",
        {
            "event": "remediation_request_created",
            "request_id": req["request_id"],
            "requires_approval": needs,
            "required_approver": req["required_approver"],
            "impacted_count": impact["impacted_count"],
            "impacted_notional_usd": impact["impacted_notional_usd"],
        },
        issue_id=issue["issue_id"],
    )
    return req


def get_request(conn: sqlite3.Connection, request_id: str) -> dict:
    row = conn.execute(
        "SELECT * FROM remediation_requests WHERE request_id = ?", (request_id,)
    ).fetchone()
    if row is None:
        raise NotFoundError(request_id)
    return dict(row)


def decide(
    conn: sqlite3.Connection,
    request_id: str,
    approver: str,
    decision: str,
    comment: str | None = None,
) -> dict:
    req = get_request(conn, request_id)
    if req["status"] != "pending":
        raise ConflictError(f"{request_id} is {req['status']}, not pending")
    if approver != req["required_approver"]:
        audit.record(
            conn,
            "approval",
            {"event": "approval_refused", "request_id": request_id, "attempted_by": approver},
            issue_id=req["issue_id"],
            actor=approver,
        )
        conn.commit()
        raise ForbiddenError(f"{request_id} needs approval from {req['required_approver']}")
    ts = audit.now()
    conn.execute(
        "UPDATE remediation_requests SET status = ?, decided_by = ?, decided_ts = ?, comment = ? "
        "WHERE request_id = ?",
        (decision, approver, ts, comment, request_id),
    )
    audit.record(
        conn,
        "approval",
        {"event": f"remediation_{decision}", "request_id": request_id, "comment": comment},
        issue_id=req["issue_id"],
        actor=approver,
    )
    conn.commit()
    return get_request(conn, request_id)
