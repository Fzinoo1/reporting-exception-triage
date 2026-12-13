"""Acceptance criterion 25: API endpoints."""

import pytest
from fastapi.testclient import TestClient

from exception_triage.api import create_app
from exception_triage.config import Settings
from exception_triage.db import connect


@pytest.fixture
def client(scratch_db):
    return TestClient(create_app(scratch_db, Settings()))


def test_submit_and_fetch(client, scratch_db):
    txn = (
        connect(scratch_db)
        .execute(
            "SELECT txn_id FROM transactions WHERE source_system = 'EQ-BRAVO' "
            "AND (venue IS NULL OR venue = '') LIMIT 1"
        )
        .fetchone()[0]
    )
    r = client.post(
        "/exceptions",
        json={
            "txn_id": txn,
            "source_system": "EQ-BRAVO",
            "rejection_code": "RX-170",
            "message": "Execution venue field blank",
            "raised_ts": "2026-03-27T10:00:00",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "auto_linked" and body["predicted_issue_id"] == "KI-007"
    got = client.get(f"/exceptions/{body['exception_id']}")
    assert got.status_code == 200 and got.json()["evidence"]["issue"]["issue_id"] == "KI-007"


def test_submit_rejects_bad_payload(client):
    r = client.post(
        "/exceptions",
        json={
            "txn_id": "nope",
            "source_system": "EQ-BRAVO",
            "rejection_code": "170",
            "message": "",
            "raised_ts": "yesterday",
        },
    )
    assert r.status_code == 422


def test_unknown_ids_404(client):
    assert client.get("/exceptions/E999999").status_code == 404
    assert client.get("/issues/KI-999/impact").status_code == 404
    r = client.post(
        "/approvals", json={"request_id": "R9999", "approver": "x", "decision": "approved"}
    )
    assert r.status_code == 404


def test_issue_impact(client):
    r = client.get("/issues/KI-002/impact")
    assert r.status_code == 200
    body = r.json()
    assert body["impacted_count"] > 0 and body["by_system"][0]["source_system"] == "EQ-ALPHA"


def test_approval_flow(client, scratch_db):
    req = (
        connect(scratch_db)
        .execute(
            "SELECT request_id, required_approver FROM remediation_requests "
            "WHERE status = 'pending' LIMIT 1"
        )
        .fetchone()
    )
    rid, approver = req["request_id"], req["required_approver"]
    wrong = client.post(
        "/approvals", json={"request_id": rid, "approver": "Someone Else", "decision": "approved"}
    )
    assert wrong.status_code == 403
    ok = client.post(
        "/approvals",
        json={"request_id": rid, "approver": approver, "decision": "approved", "comment": "fine"},
    )
    assert ok.status_code == 200 and ok.json()["status"] == "approved"
    again = client.post(
        "/approvals", json={"request_id": rid, "approver": approver, "decision": "rejected"}
    )
    assert again.status_code == 409
    audit = (
        connect(scratch_db)
        .execute("SELECT count(*) FROM audit_log WHERE stage = 'approval'")
        .fetchone()[0]
    )
    assert audit == 2


def test_investigation_queue(client):
    r = client.get("/investigation-queue")
    assert r.status_code == 200
    assert r.json()[0]["candidate_id"] == "CAND-01"
