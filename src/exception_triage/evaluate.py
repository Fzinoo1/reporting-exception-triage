"""Evaluation against planted ground truth.

This is the only pipeline module allowed to read gt_ tables.
"""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

from .config import Settings
from .pipeline import Triage, investigation_queue
from .populations import issue_population, load_issues

UNKNOWN_FAMILIES = ["UNK-1", "UNK-2", "UNK-3", "UNK-4"]
# The only planted family that really is a known issue appearing in a new system.
TRUE_LOOKALIKES = {"UNK-1": "KI-001"}


def _r(x: float, nd: int = 4) -> float:
    return round(float(x), nd)


def _ratio(a: int, b: int) -> float | None:
    return _r(a / b) if b else None


def compute_metrics(conn: sqlite3.Connection, model_report: dict, settings: Settings) -> dict:
    truth = dict(conn.execute("SELECT exception_id, family FROM gt_exception_family"))
    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT t.exception_id, t.status, t.predicted_issue_id, t.lookalike_issue_id "
            "FROM triage_results AS t JOIN exceptions AS e USING (exception_id) "
            "WHERE e.batch = 'new' ORDER BY t.exception_id"
        )
    ]

    n = len(rows)
    is_known = [not truth[r["exception_id"]].startswith("UNK") for r in rows]
    pred_known = [r["predicted_issue_id"] is not None for r in rows]
    kvu_correct = sum(a == b for a, b in zip(is_known, pred_known, strict=True))
    known_rows = [r for r, k in zip(rows, is_known, strict=True) if k]
    linked_right = sum(r["predicted_issue_id"] == truth[r["exception_id"]] for r in known_rows)
    auto = [r for r in rows if r["status"] == "auto_linked"]
    auto_right = sum(r["predicted_issue_id"] == truth[r["exception_id"]] for r in auto)
    unknown_auto = sum(truth[r["exception_id"]].startswith("UNK") for r in auto)

    flagged = [r for r in rows if r["lookalike_issue_id"]]
    flag_right = sum(
        TRUE_LOOKALIKES.get(truth[r["exception_id"]]) == r["lookalike_issue_id"] for r in flagged
    )
    unk1 = [r for r in rows if truth[r["exception_id"]] == "UNK-1"]
    unk1_flagged = sum(r["lookalike_issue_id"] == "KI-001" for r in unk1)

    by_family: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        fam = truth[r["exception_id"]]
        by_family[fam][r["status"]] += 1
        if r["lookalike_issue_id"]:
            by_family[fam][f"lookalike_{r['lookalike_issue_id']}"] += 1
        if r["predicted_issue_id"] and r["predicted_issue_id"] != fam:
            by_family[fam][f"wrong_link_{r['predicted_issue_id']}"] += 1

    # impact precision / recall per issue: population vs uncorrected planted defects
    impact = {}
    for issue in load_issues(conn):
        iid = issue["issue_id"]
        pop = issue_population(conn, issue)
        gt = {
            r[0]
            for r in conn.execute(
                "SELECT txn_id FROM gt_transaction_defect WHERE family = ? AND corrected = 0",
                (iid,),
            )
        }
        tp = len(pop & gt)
        impact[iid] = {
            "population": len(pop),
            "truth": len(gt),
            "precision": _ratio(tp, len(pop)),
            "recall": _ratio(tp, len(gt)),
        }

    # queue: which unknown families surface as a candidate group
    members: dict[tuple, list[str]] = defaultdict(list)
    for r in conn.execute("SELECT * FROM investigation_items"):
        key = (r["source_system"], r["inferred_code"], r["lookalike_issue_id"])
        members[key].append(truth[r["exception_id"]])
    groups = []
    surfaced: set[str] = set()
    for g in investigation_queue(conn):
        fams = Counter(members[(g["source_system"], g["inferred_code"], g["lookalike_issue_id"])])
        fam, cnt = fams.most_common(1)[0]
        share = cnt / g["exception_count"]
        groups.append(
            {
                "candidate_id": g["candidate_id"],
                "source_system": g["source_system"],
                "inferred_code": g["inferred_code"],
                "lookalike_issue_id": g["lookalike_issue_id"],
                "exception_count": g["exception_count"],
                "majority_family": fam,
                "majority_share": _r(share),
                "families": dict(sorted(fams.items())),
            }
        )
        if (
            fam in UNKNOWN_FAMILIES
            and g["exception_count"] >= settings.min_group_size
            and share > 0.5
        ):
            surfaced.add(fam)

    return {
        "new_batch": {
            "exceptions": n,
            "truly_known": sum(is_known),
            "truly_unknown": n - sum(is_known),
        },
        "model": {k: (_r(v, 3) if isinstance(v, float) else v) for k, v in model_report.items()},
        "known_vs_unknown_accuracy": _ratio(kvu_correct, n),
        "known_linked_to_right_issue": _ratio(linked_right, len(known_rows)),
        "auto_links": len(auto),
        "auto_link_precision": _ratio(auto_right, len(auto)),
        "unknown_wrongly_auto_linked": unknown_auto,
        "lookalike_flags": len(flagged),
        "lookalike_flag_precision": _ratio(flag_right, len(flagged)),
        "unk1_flagged_as_ki001_share": _ratio(unk1_flagged, len(unk1)),
        "status_counts": dict(sorted(Counter(r["status"] for r in rows).items())),
        "status_by_family": {f: dict(sorted(c.items())) for f, c in sorted(by_family.items())},
        "impact_by_issue": impact,
        "queue": {
            "groups": groups,
            "unknown_families_surfaced": len(surfaced),
            "surfaced_families": sorted(surfaced),
            "min_group_size": settings.min_group_size,
        },
    }


def run_evaluation(conn: sqlite3.Connection, settings: Settings, out: Path | None) -> dict:
    triage = Triage(conn, settings)
    triage.triage_new_batch()
    metrics = compute_metrics(conn, triage.model.report, settings)
    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(metrics, indent=2, sort_keys=True) + "\n")
    return metrics
