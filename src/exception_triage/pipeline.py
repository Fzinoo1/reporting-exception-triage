"""The triage pipeline:
input -> classification -> data retrieval -> investigation -> reasoning -> validation -> action.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

import numpy as np

from . import audit
from .classifier import FEATURES, TriageModel, fit
from .config import Settings
from .db import read_sql
from .impact import issue_impact
from .issues import GENERIC_CODE
from .models import ExceptionIn, TriageResult
from .narrative import summarise
from .remediation import ensure_request
from .validation import propose, validate

OUTPUT_TABLES = ["triage_results", "investigation_items", "remediation_requests", "audit_log"]


def reset_outputs(conn: sqlite3.Connection) -> None:
    for t in OUTPUT_TABLES:
        conn.execute(f"DELETE FROM {t}")
    conn.commit()


class Triage:
    def __init__(
        self,
        conn: sqlite3.Connection,
        settings: Settings,
        model: TriageModel | None = None,
        llm_client: Any = None,
    ):
        self.conn = conn
        self.settings = settings
        self.model = model or fit(conn, settings)
        self.issues = self.model.ctx.issues
        self.issues_by_id = {i["issue_id"]: i for i in self.issues}
        self.llm_client = llm_client
        self._impact_cache: dict[str, dict] = {}

    # ---- stages -------------------------------------------------------

    def _retrieve(self, exc: dict) -> dict:
        txn = self.conn.execute(
            "SELECT * FROM transactions WHERE txn_id = ?", (exc["txn_id"],)
        ).fetchone()
        versions = self.conn.execute(
            "SELECT * FROM transaction_versions WHERE txn_id = ? ORDER BY version",
            (exc["txn_id"],),
        ).fetchall()
        others = self.conn.execute(
            "SELECT exception_id FROM exceptions WHERE txn_id = ? AND exception_id != ? "
            "ORDER BY exception_id",
            (exc["txn_id"], exc["exception_id"]),
        ).fetchall()
        return {
            "transaction": dict(txn) if txn else None,
            "prior_versions": [dict(v) for v in versions],
            "other_exceptions": [r[0] for r in others],
        }

    def _impact(self, issue_id: str) -> dict:
        if issue_id not in self._impact_cache:
            imp = issue_impact(self.conn, self.issues_by_id[issue_id])
            self._impact_cache[issue_id] = imp
            audit.record(
                self.conn,
                "investigation",
                {
                    "event": "impact_assessed",
                    "impacted_count": imp["impacted_count"],
                    "impacted_notional_usd": imp["impacted_notional_usd"],
                    "not_flagged_count": imp["not_flagged_count"],
                },
                issue_id=issue_id,
            )
        return self._impact_cache[issue_id]

    # ---- main entry points --------------------------------------------

    def run(self, excs: list[dict]) -> list[TriageResult]:
        if not excs:
            return []
        probs, feats = self.model.score(excs)
        text_idx = FEATURES.index("text_max")
        results: list[TriageResult] = []
        queue: list[dict] = []
        for i, exc in enumerate(excs):
            eid = exc["exception_id"]
            audit.record(
                self.conn,
                "input",
                {k: exc[k] for k in ("txn_id", "source_system", "rejection_code", "raised_ts")},
                exception_id=eid,
            )

            # classification
            candidates = sorted(
                (
                    {
                        "issue_id": iss["issue_id"],
                        "probability": round(float(probs[i, k]), 4),
                        **{f: round(float(feats[i, k, j]), 4) for j, f in enumerate(FEATURES)},
                    }
                    for k, iss in enumerate(self.issues)
                ),
                key=lambda c: -c["probability"],
            )
            audit.record(
                self.conn, "classification", {"top_candidates": candidates[:3]}, exception_id=eid
            )

            # data retrieval
            retrieved = self._retrieve(exc)
            audit.record(
                self.conn,
                "retrieval",
                {
                    "transaction_found": retrieved["transaction"] is not None,
                    "prior_versions": len(retrieved["prior_versions"]),
                    "other_exceptions": retrieved["other_exceptions"],
                },
                exception_id=eid,
            )

            # reasoning
            proposal = propose(list(probs[i]), self.issues, self.model.threshold)
            audit.record(
                self.conn,
                "reasoning",
                {
                    "proposed_status": proposal.status,
                    "proposed_issue": proposal.predicted_issue_id,
                    "confidence": round(proposal.confidence, 4),
                },
                exception_id=eid,
            )

            # validation
            text_max = {
                iss["issue_id"]: float(feats[i, k, text_idx]) for k, iss in enumerate(self.issues)
            }
            decision = validate(
                exc,
                proposal,
                self.issues_by_id,
                retrieved["transaction"] is not None,
                text_max,
                self.settings.lookalike_text_sim,
            )
            audit.record(
                self.conn,
                "validation",
                {
                    "status": decision.status,
                    "predicted_issue": decision.predicted_issue_id,
                    "lookalike_issue": decision.lookalike_issue_id,
                    "reasons": decision.reasons,
                },
                exception_id=eid,
            )

            evidence: dict[str, Any] = {
                "exception": {
                    k: exc[k]
                    for k in (
                        "exception_id",
                        "txn_id",
                        "source_system",
                        "rejection_code",
                        "message",
                        "raised_ts",
                    )
                },
                **retrieved,
                "candidates": candidates[:3],
                "decision": {
                    "status": decision.status,
                    "predicted_issue_id": decision.predicted_issue_id,
                    "lookalike_issue_id": decision.lookalike_issue_id,
                    "best_issue_id": candidates[0]["issue_id"],
                    "confidence": round(decision.confidence, 4),
                    "threshold": self.model.threshold,
                },
            }

            # investigation + action
            if decision.predicted_issue_id is not None:
                issue = self.issues_by_id[decision.predicted_issue_id]
                imp = self._impact(issue["issue_id"])
                evidence["issue"] = {
                    k: issue[k]
                    for k in ("issue_id", "title", "root_cause", "remediation", "owner_team")
                }
                evidence["impact"] = {
                    k: imp[k]
                    for k in (
                        "impacted_count",
                        "impacted_notional_usd",
                        "not_flagged_count",
                        "first_trade_date",
                        "last_trade_date",
                    )
                }
                if decision.status == "auto_linked":
                    req = ensure_request(self.conn, issue, imp, self.settings)
                    evidence["remediation"] = {
                        k: req[k] for k in ("request_id", "status", "required_approver")
                    }
                    action = {
                        "event": "linked",
                        "issue_id": issue["issue_id"],
                        "request_id": req["request_id"],
                    }
                else:
                    action = {"event": "routed_to_person", "reason": decision.reasons[-1]}
            else:
                queue.append({**exc, "lookalike_issue_id": decision.lookalike_issue_id})
                action = {
                    "event": "queued_for_investigation",
                    "lookalike_issue": decision.lookalike_issue_id,
                }
            audit.record(self.conn, "action", action, exception_id=eid)

            narrative, info = summarise(
                evidence,
                use_llm=self.settings.llm_enabled,
                client=self.llm_client,
                model=self.settings.llm_model,
            )
            audit.record(self.conn, "narrative", info, exception_id=eid)

            result = TriageResult(
                exception_id=eid,
                status=decision.status,
                predicted_issue_id=decision.predicted_issue_id,
                confidence=round(decision.confidence, 4),
                lookalike_issue_id=decision.lookalike_issue_id,
                reasons=decision.reasons,
                evidence=evidence,
                narrative=narrative,
            )
            self._store(result)
            results.append(result)

        self._enqueue(queue)
        self.conn.commit()
        return results

    def triage_new_batch(self) -> list[TriageResult]:
        reset_outputs(self.conn)
        audit.record(self.conn, "model", {"threshold": self.model.threshold, **self.model.report})
        rows = self.conn.execute(
            "SELECT * FROM exceptions WHERE batch = 'new' ORDER BY exception_id"
        ).fetchall()
        return self.run([dict(r) for r in rows])

    def submit(self, payload: ExceptionIn) -> TriageResult:
        n = self.conn.execute("SELECT count(*) FROM exceptions").fetchone()[0]
        eid = f"E{n + 1:06d}"
        exc = {
            "exception_id": eid,
            "txn_id": payload.txn_id,
            "source_system": payload.source_system,
            "rejection_code": payload.rejection_code,
            "message": payload.message,
            "raised_ts": payload.raised_ts.strftime("%Y-%m-%d %H:%M:%S"),
            "batch": "new",
        }
        self.conn.execute(
            "INSERT INTO exceptions VALUES (:exception_id, :txn_id, :source_system, "
            ":rejection_code, :message, :raised_ts, :batch)",
            exc,
        )
        self._impact_cache.clear()  # a new exception changes the not-yet-flagged counts
        return self.run([exc])[0]

    # ---- persistence ----------------------------------------------------

    def _store(self, r: TriageResult) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO triage_results VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                r.exception_id,
                r.status,
                r.predicted_issue_id,
                r.confidence,
                r.lookalike_issue_id,
                json.dumps(r.reasons),
                json.dumps(r.evidence, default=str),
                r.narrative,
                audit.now(),
            ),
        )

    def _enqueue(self, items: list[dict]) -> None:
        """Infer a code for generic-code items, then store them for SQL grouping."""
        if not items:
            return
        existing = [
            dict(r)
            for r in self.conn.execute(
                "SELECT i.exception_id, i.source_system, i.inferred_code AS rejection_code, "
                "e.message FROM investigation_items AS i JOIN exceptions AS e USING (exception_id)"
            )
        ]
        pool = [x for x in existing + items if x["rejection_code"] != GENERIC_CODE]
        pool_vecs = self.model.index.transform([x["message"] for x in pool]) if pool else None
        for item in items:
            code = item["rejection_code"]
            if code == GENERIC_CODE and pool:
                vec = self.model.index.transform([item["message"]])
                sims = (vec @ pool_vecs.T).toarray()[0]
                same = np.array([p["source_system"] == item["source_system"] for p in pool])
                sims = np.where(same, sims, -1.0)
                j = int(sims.argmax())
                if sims[j] >= self.settings.inferred_code_min_sim:
                    code = pool[j]["rejection_code"]
            self.conn.execute(
                "INSERT OR REPLACE INTO investigation_items VALUES (?, ?, ?, ?, ?, ?)",
                (
                    item["exception_id"],
                    item["txn_id"],
                    item["source_system"],
                    code,
                    item["lookalike_issue_id"],
                    item["raised_ts"],
                ),
            )
            audit.record(
                self.conn,
                "investigation",
                {"event": "queued", "inferred_code": code},
                exception_id=item["exception_id"],
            )


def investigation_queue(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(read_sql("queue_groups.sql"))]
