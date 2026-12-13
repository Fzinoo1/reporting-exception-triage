"""FastAPI service."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException

from .config import DEFAULT_DB, Settings, load_settings
from .db import connect
from .impact import issue_impact
from .models import (
    ApprovalIn,
    ExceptionIn,
    ImpactOut,
    QueueGroup,
    RemediationOut,
    TriageResult,
)
from .pipeline import Triage, investigation_queue
from .populations import load_issues
from .remediation import ConflictError, ForbiddenError, NotFoundError, decide


def create_app(db_path: str | Path = DEFAULT_DB, settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    conn = connect(db_path)
    lock = threading.Lock()
    state: dict[str, Triage] = {}

    def triage() -> Triage:
        if "t" not in state:
            state["t"] = Triage(conn, settings)
        return state["t"]

    app = FastAPI(
        title="reporting-exception-triage",
        description="Triage of synthetic reporting exceptions. All data is invented.",
    )

    @app.post("/exceptions", response_model=TriageResult, status_code=201)
    def submit_exception(payload: ExceptionIn) -> TriageResult:
        with lock:
            return triage().submit(payload)

    @app.get("/exceptions/{exception_id}", response_model=TriageResult)
    def get_exception(exception_id: str) -> TriageResult:
        with lock:
            row = conn.execute(
                "SELECT * FROM triage_results WHERE exception_id = ?", (exception_id,)
            ).fetchone()
        if row is None:
            raise HTTPException(404, f"no triage result for {exception_id}")
        return TriageResult(
            exception_id=row["exception_id"],
            status=row["status"],
            predicted_issue_id=row["predicted_issue_id"],
            confidence=row["confidence"],
            lookalike_issue_id=row["lookalike_issue_id"],
            reasons=json.loads(row["reasons"]),
            evidence=json.loads(row["evidence"]),
            narrative=row["narrative"],
        )

    @app.get("/issues/{issue_id}/impact", response_model=ImpactOut)
    def get_impact(issue_id: str) -> ImpactOut:
        with lock:
            issues = {i["issue_id"]: i for i in load_issues(conn)}
            if issue_id not in issues:
                raise HTTPException(404, f"unknown issue {issue_id}")
            return ImpactOut(**issue_impact(conn, issues[issue_id]))

    @app.post("/approvals", response_model=RemediationOut)
    def record_approval(body: ApprovalIn) -> RemediationOut:
        with lock:
            try:
                req = decide(conn, body.request_id, body.approver, body.decision, body.comment)
            except NotFoundError as e:
                raise HTTPException(404, f"unknown request {e}") from e
            except ForbiddenError as e:
                raise HTTPException(403, str(e)) from e
            except ConflictError as e:
                raise HTTPException(409, str(e)) from e
        req["requires_approval"] = bool(req["requires_approval"])
        return RemediationOut(**{k: req[k] for k in RemediationOut.model_fields})

    @app.get("/investigation-queue", response_model=list[QueueGroup])
    def get_queue() -> list[QueueGroup]:
        with lock:
            return [QueueGroup(**g) for g in investigation_queue(conn)]

    return app


def app_from_env() -> FastAPI:  # for `uvicorn exception_triage.api:app_from_env --factory`
    return create_app()
