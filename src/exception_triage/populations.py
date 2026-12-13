"""Run each known issue's population query."""

from __future__ import annotations

import json
import sqlite3

from .db import read_sql, strip_sql

VERSION_COLS = (
    "txn_id, uti, action_type, reporting_lei, counterparty_lei, source_system, asset_class, "
    "venue, notional, currency, price, trade_date, maturity_date, report_ts, version, "
    "corrected_ts"
)


def load_issues(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM known_issues ORDER BY issue_id").fetchall()
    issues = []
    for r in rows:
        d = dict(r)
        d["scope_systems"] = json.loads(d["scope_systems"])
        issues.append(d)
    return issues


def population_query(issue: dict) -> str:
    return strip_sql(read_sql(issue["population_sql"]))


def issue_population(conn: sqlite3.Connection, issue: dict) -> set[str]:
    return {r[0] for r in conn.execute(population_query(issue))}


def all_populations(conn: sqlite3.Connection, issues: list[dict]) -> dict[str, set[str]]:
    return {i["issue_id"]: issue_population(conn, i) for i in issues}


def prior_populations(conn: sqlite3.Connection, issues: list[dict]) -> dict[str, set[str]]:
    """Which prior (pre-correction) versions would each issue's query have matched?

    A TEMP view named ``transactions`` shadows the main table for this connection,
    so the same .sql files run unchanged against ``transaction_versions``.
    """
    conn.execute(
        f"CREATE TEMP VIEW transactions AS SELECT {VERSION_COLS} FROM main.transaction_versions"
    )
    try:
        return {i["issue_id"]: issue_population(conn, i) for i in issues}
    finally:
        conn.execute("DROP VIEW temp.transactions")
