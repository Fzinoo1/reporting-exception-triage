"""Acceptance criteria 14-22: classification, validation, impact, queue, action."""

import json
from datetime import datetime

import numpy as np

from exception_triage.classifier import (
    FEATURES,
    balanced_accuracy_by_threshold,
    choose_threshold,
    expected_calibration_error,
)
from exception_triage.config import Settings
from exception_triage.db import connect, read_sql
from exception_triage.impact import issue_impact
from exception_triage.issues import ISSUES_BY_ID, KNOWN_ISSUES
from exception_triage.models import ExceptionIn
from exception_triage.pipeline import Triage, investigation_queue
from exception_triage.populations import load_issues, prior_populations
from exception_triage.text import normalise
from exception_triage.validation import Decision, find_lookalike, validate


def test_ac14_no_auto_link_outside_scope_in_batch(triaged):
    for r in triaged["results"]:
        if r.status == "auto_linked":
            system = r.evidence["exception"]["source_system"]
            assert system in ISSUES_BY_ID[r.predicted_issue_id]["scope_systems"]


def test_ac14_validation_blocks_high_confidence_out_of_scope():
    exc = {"txn_id": "T0000001", "source_system": "CR-FJORD", "rejection_code": "RX-110"}
    proposal = Decision("auto_linked", "KI-001", 0.99, reasons=["model"])
    d = validate(exc, proposal, ISSUES_BY_ID, True, {"KI-001": 0.9}, 0.5)
    assert d.status == "needs_review"
    assert d.predicted_issue_id is None
    assert d.lookalike_issue_id == "KI-001"
    assert "new system (CR-FJORD)" in d.reasons[-1]


def test_ac15_ki001_code_from_new_system_is_flagged(scratch_db):
    conn = connect(scratch_db)
    txn = conn.execute(
        "SELECT txn_id FROM transactions WHERE source_system = 'CR-FJORD' LIMIT 1"
    ).fetchone()[0]
    triage = Triage(conn, Settings())
    r = triage.submit(
        ExceptionIn(
            txn_id=txn,
            source_system="CR-FJORD",
            rejection_code="RX-110",
            message="Counterparty LEI 'ABC' has invalid length",
            raised_ts=datetime(2026, 3, 27, 9),
        )
    )
    assert r.status == "needs_review"
    assert r.lookalike_issue_id == "KI-001"
    assert any("KI-001 in a new system (CR-FJORD)" in x for x in r.reasons)
    queued = conn.execute(
        "SELECT * FROM investigation_items WHERE exception_id = ?", (r.exception_id,)
    ).fetchone()
    assert queued is not None


def test_ac16_missing_transaction_never_auto_linked(triaged):
    conn = triaged["conn"]
    existing = {r[0] for r in conn.execute("SELECT txn_id FROM transactions")}
    orphans = [r for r in triaged["results"] if r.evidence["exception"]["txn_id"] not in existing]
    assert orphans
    assert all(r.status != "auto_linked" for r in orphans)


def test_ac16_validation_unit_missing_txn():
    exc = {"txn_id": "T9000001", "source_system": "CR-EMBER", "rejection_code": "RX-110"}
    d = validate(exc, Decision("auto_linked", "KI-001", 0.97), ISSUES_BY_ID, False, {}, 0.5)
    assert d.status == "needs_review" and d.predicted_issue_id == "KI-001"


def test_ac17_confidence_bounded_and_monotonic(triaged):
    model = triaged["triage"].model
    assert all(0.0 <= r.confidence <= 1.0 for r in triaged["results"])
    coefs = model.coefficients()
    assert coefs["in_population"] > 0
    j = FEATURES.index("in_population")
    rng = np.random.default_rng(0)
    x = rng.random((50, len(FEATURES)))
    x[:, j] = 0
    x_on = x.copy()
    x_on[:, j] = 1
    p_off = model.lr.predict_proba(x)[:, 1]
    p_on = model.lr.predict_proba(x_on)[:, 1]
    assert (p_on >= p_off).all()


def test_ac18_impact_reconciles(conn):
    for issue in load_issues(conn):
        imp = issue_impact(conn, issue)
        assert imp["impacted_count"] == sum(r["impacted_count"] for r in imp["by_system"])
        assert imp["impacted_count"] == sum(r["impacted_count"] for r in imp["by_day"])
        assert imp["not_flagged_count"] == sum(r["not_flagged_count"] for r in imp["by_day"])
        assert 0 < imp["not_flagged_count"] < imp["impacted_count"]
        assert imp["by_day"][-1]["cumulative_count"] == imp["impacted_count"]
        assert (
            abs(
                imp["impacted_notional_usd"]
                - sum(r["impacted_notional_usd"] for r in imp["by_system"])
            )
            < 1.0
        )


def test_ac19_impact_sql_in_files_with_ctes():
    for name in ["impact_base.sql", "queue_groups.sql", "issues/ki_002.sql", "issues/ki_003.sql"]:
        assert "WITH" in read_sql(name)
    for name in ["impact_by_system.sql", "impact_by_day.sql", "queue_groups.sql"]:
        assert "OVER" in read_sql(name)
    for issue in KNOWN_ISSUES:
        assert read_sql(issue["population_sql"]).strip()


def test_ac20_queue_groups_have_counts_and_first_seen(triaged):
    groups = investigation_queue(triaged["conn"])
    assert groups
    for g in groups:
        assert g["exception_count"] >= 1 and g["first_seen"] <= g["last_seen"]
    assert [g["exception_count"] for g in groups] == sorted(
        (g["exception_count"] for g in groups), reverse=True
    )


def test_ac21_large_impact_needs_named_approver(triaged):
    conn = triaged["conn"]
    s = Settings()
    for r in conn.execute("SELECT * FROM remediation_requests"):
        big = (
            r["impacted_count"] > s.approval_count_limit
            or r["impacted_notional_usd"] > s.approval_usd_limit
        )
        assert bool(r["requires_approval"]) == big
        if big:
            assert r["status"] == "pending"
            assert r["required_approver"] == ISSUES_BY_ID[r["issue_id"]]["approver"]
        else:
            assert r["status"] == "not_required" and r["required_approver"] is None


def test_ac22_audit_rows_for_each_exception(triaged):
    conn = triaged["conn"]
    for r in triaged["results"][:50]:
        stages = {
            s
            for (s,) in conn.execute(
                "SELECT DISTINCT stage FROM audit_log WHERE exception_id = ?", (r.exception_id,)
            )
        }
        assert {
            "input",
            "classification",
            "retrieval",
            "reasoning",
            "validation",
            "action",
            "narrative",
        } <= stages


def test_prior_population_finds_corrected_rows(conn):
    issues = load_issues(conn)
    prior = prior_populations(conn, issues)
    corrected = {r[0] for r in conn.execute("SELECT txn_id FROM transaction_versions")}
    found = set().union(*prior.values())
    assert found and found <= corrected
    # the temporary view is gone afterwards
    n = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    assert n > 50_000


def test_lookalike_ignores_in_scope_issues():
    exc = {"source_system": "CR-EMBER", "rejection_code": "RX-110"}
    assert find_lookalike(exc, KNOWN_ISSUES, {"KI-001": 0.9}, 0.5) is None
    exc = {"source_system": "CO-JUNO", "rejection_code": "RX-000"}
    assert find_lookalike(exc, KNOWN_ISSUES, {"KI-006": 0.7}, 0.5) == "KI-006"


def test_normalise_strips_values():
    assert (
        normalise("Counterparty LEI 'ABC123' has invalid length (19 chars)")
        == "counterparty lei val has invalid length num chars"
    )


def test_threshold_simulation_and_plateau():
    probs = np.array([[0.9, 0.1], [0.2, 0.8], [0.6, 0.3]])
    truth = np.array([0, 1, 0])
    scope = np.ones_like(probs, dtype=bool)
    scores = balanced_accuracy_by_threshold(probs, truth, scope)
    tau = choose_threshold(scores)
    assert 0.05 <= tau <= 0.95
    assert scores.max() == scores[list(np.round(np.arange(0.05, 0.96, 0.01), 2)).index(tau)]


def test_ece_zero_when_perfectly_calibrated():
    conf = np.array([1.0, 1.0, 0.5, 0.5])
    correct = np.array([True, True, True, False])
    assert expected_calibration_error(conf, correct) == 0.0


def test_results_are_json_serialisable(triaged):
    row = triaged["conn"].execute("SELECT evidence FROM triage_results LIMIT 1").fetchone()
    assert "decision" in json.loads(row[0])
