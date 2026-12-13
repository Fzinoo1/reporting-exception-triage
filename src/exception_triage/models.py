"""Pydantic models used at the API and pipeline boundaries."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

Status = Literal["auto_linked", "needs_review", "unknown"]


class ExceptionIn(BaseModel):
    txn_id: str = Field(pattern=r"^T\d{7}$")
    source_system: str = Field(pattern=r"^[A-Z]{2}-[A-Z]+$")
    rejection_code: str = Field(pattern=r"^RX-\d{3}$")
    message: str = Field(min_length=1, max_length=1000)
    raised_ts: datetime


class TriageResult(BaseModel):
    exception_id: str
    status: Status
    predicted_issue_id: str | None
    confidence: float = Field(ge=0.0, le=1.0)
    lookalike_issue_id: str | None
    reasons: list[str]
    evidence: dict[str, Any]
    narrative: str


class ImpactOut(BaseModel):
    issue_id: str
    impacted_count: int
    impacted_notional_usd: float
    not_flagged_count: int
    first_trade_date: str | None
    last_trade_date: str | None
    by_system: list[dict[str, Any]]
    by_day: list[dict[str, Any]]


class ApprovalIn(BaseModel):
    request_id: str = Field(pattern=r"^R\d{4}$")
    approver: str = Field(min_length=1, max_length=100)
    decision: Literal["approved", "rejected"]
    comment: str | None = Field(default=None, max_length=1000)


class RemediationOut(BaseModel):
    request_id: str
    issue_id: str
    impacted_count: int
    impacted_notional_usd: float
    requires_approval: bool
    required_approver: str | None
    status: Literal["not_required", "pending", "approved", "rejected"]
    decided_by: str | None
    decided_ts: str | None
    comment: str | None


class QueueGroup(BaseModel):
    candidate_id: str
    source_system: str
    inferred_code: str
    lookalike_issue_id: str | None
    exception_count: int
    distinct_txns: int
    first_seen: str
    last_seen: str
