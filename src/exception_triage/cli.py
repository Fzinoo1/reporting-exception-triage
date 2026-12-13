"""Command line interface: ret build-data | triage | evaluate | impact."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from .config import DEFAULT_DB, load_settings
from .db import connect
from .evaluate import run_evaluation
from .generate import build
from .impact import issue_impact
from .pipeline import Triage, investigation_queue
from .populations import load_issues


def _fmt_usd(v: float) -> str:
    return f"USD {v:,.0f}"


def cmd_build(args) -> None:
    summary = build(args.db, seed=args.seed)
    print(f"Built {args.db} (seed {args.seed}). All data is synthetic.")
    for k, v in summary.items():
        print(f"  {k}: {v}")


def cmd_triage(args) -> None:
    conn = connect(args.db)
    results = Triage(conn, load_settings()).triage_new_batch()
    counts = Counter(r.status for r in results)
    print(
        f"Triaged {len(results)} new exceptions: "
        + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
    )
    reqs = conn.execute("SELECT * FROM remediation_requests ORDER BY request_id").fetchall()
    print("\nRemediation requests:")
    for r in reqs:
        who = f" (approver {r['required_approver']})" if r["required_approver"] else ""
        print(
            f"  {r['request_id']} {r['issue_id']} {r['impacted_count']} txns "
            f"{_fmt_usd(r['impacted_notional_usd'])} -> {r['status']}{who}"
        )
    print("\nInvestigation queue:")
    for g in investigation_queue(conn):
        look = f" looks like {g['lookalike_issue_id']}" if g["lookalike_issue_id"] else ""
        print(
            f"  {g['candidate_id']} {g['source_system']} {g['inferred_code']}{look}: "
            f"{g['exception_count']} exceptions, first seen {g['first_seen']}"
        )


def cmd_evaluate(args) -> None:
    conn = connect(args.db)
    metrics = run_evaluation(conn, load_settings(), Path(args.out))
    keys = [
        "known_vs_unknown_accuracy",
        "known_linked_to_right_issue",
        "auto_links",
        "auto_link_precision",
        "unknown_wrongly_auto_linked",
        "lookalike_flag_precision",
    ]
    for k in keys:
        print(f"{k}: {metrics[k]}")
    print(f"unknown_families_surfaced: {metrics['queue']['unknown_families_surfaced']} of 4")
    print(f"Wrote {args.out}")


def cmd_impact(args) -> None:
    conn = connect(args.db)
    issues = {i["issue_id"]: i for i in load_issues(conn)}
    if args.issue_id not in issues:
        raise SystemExit(f"unknown issue {args.issue_id}; choose from {', '.join(issues)}")
    imp = issue_impact(conn, issues[args.issue_id])
    if args.json:
        print(json.dumps(imp, indent=2))
        return
    i = issues[args.issue_id]
    print(f"{i['issue_id']} {i['title']} (scope {', '.join(i['scope_systems'])})")
    print(f"  impacted: {imp['impacted_count']} txns, {_fmt_usd(imp['impacted_notional_usd'])}")
    print(f"  not yet flagged by any exception: {imp['not_flagged_count']}")
    print(f"  trade dates: {imp['first_trade_date']} to {imp['last_trade_date']}")
    for r in imp["by_system"]:
        print(f"  {r['source_system']}: {r['impacted_count']} ({r['share_of_impacted']:.0%})")
    print("  last 5 days:")
    for r in imp["by_day"][-5:]:
        print(
            f"    {r['trade_date']}: {r['impacted_count']} "
            f"(cumulative {r['cumulative_count']}, not flagged {r['not_flagged_count']})"
        )


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="ret", description=__doc__)
    p.add_argument("--db", default=str(DEFAULT_DB), help="SQLite path (default data/triage.db)")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-data", help="generate the synthetic database")
    b.add_argument("--seed", type=int, default=7)
    b.set_defaults(func=cmd_build)
    sub.add_parser("triage", help="triage the new batch").set_defaults(func=cmd_triage)
    e = sub.add_parser("evaluate", help="triage and score against ground truth")
    e.add_argument("--out", default="results/evaluation.json")
    e.set_defaults(func=cmd_evaluate)
    i = sub.add_parser("impact", help="show one issue's impact")
    i.add_argument("issue_id")
    i.add_argument("--json", action="store_true")
    i.set_defaults(func=cmd_impact)
    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
