"""Impact assessment. All logic is in .sql files; this module only composes them."""

from __future__ import annotations

import sqlite3

from .db import read_sql, strip_sql
from .populations import population_query


def _compose(name: str, issue: dict) -> str:
    base = strip_sql(read_sql("impact_base.sql")).replace("{population}", population_query(issue))
    return strip_sql(read_sql(name)).replace("{base}", base)


def issue_impact(conn: sqlite3.Connection, issue: dict) -> dict:
    summary = dict(conn.execute(_compose("impact_summary.sql", issue)).fetchone())
    by_system = [dict(r) for r in conn.execute(_compose("impact_by_system.sql", issue))]
    by_day = [dict(r) for r in conn.execute(_compose("impact_by_day.sql", issue))]
    summary["impacted_notional_usd"] = round(summary["impacted_notional_usd"], 2)
    for r in by_system + by_day:
        r["impacted_notional_usd"] = round(r["impacted_notional_usd"], 2)
    return {"issue_id": issue["issue_id"], **summary, "by_system": by_system, "by_day": by_day}
