"""Reasoning and validation rules.

Reasoning proposes a link from the model's probabilities. Validation is plain
Python that can only downgrade a proposal: it never creates a link.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Decision:
    status: str
    predicted_issue_id: str | None
    confidence: float
    lookalike_issue_id: str | None = None
    reasons: list[str] = field(default_factory=list)


def in_scope(source_system: str, issue: dict) -> bool:
    return source_system in issue["scope_systems"]


def propose(probs: list[float], issues: list[dict], threshold: float) -> Decision:
    """Reasoning: link to the most probable issue if it clears the threshold."""
    best = max(range(len(issues)), key=lambda k: probs[k])
    conf = float(probs[best])
    issue_id = issues[best]["issue_id"]
    if conf >= threshold:
        return Decision(
            "auto_linked",
            issue_id,
            conf,
            reasons=[f"{issue_id} probability {conf:.2f} >= threshold {threshold:.2f}"],
        )
    return Decision(
        "unknown",
        None,
        conf,
        reasons=[f"best match {issue_id} at {conf:.2f} is below threshold {threshold:.2f}"],
    )


def find_lookalike(
    exc: dict, issues: list[dict], text_max: dict[str, float], min_sim: float
) -> str | None:
    """An out-of-scope issue whose code matches or whose wording is close."""
    hits = []
    for issue in issues:
        if in_scope(exc["source_system"], issue):
            continue
        sim = text_max.get(issue["issue_id"], 0.0)
        if exc["rejection_code"] == issue["rejection_code"] or sim >= min_sim:
            hits.append((exc["rejection_code"] == issue["rejection_code"], sim, issue["issue_id"]))
    if not hits:
        return None
    return max(hits)[2]


def validate(
    exc: dict,
    proposal: Decision,
    issues_by_id: dict[str, dict],
    txn_exists: bool,
    text_max: dict[str, float],
    min_sim: float,
) -> Decision:
    d = Decision(
        proposal.status,
        proposal.predicted_issue_id,
        proposal.confidence,
        None,
        list(proposal.reasons),
    )
    system = exc["source_system"]

    if d.predicted_issue_id is not None:
        issue = issues_by_id[d.predicted_issue_id]
        if not in_scope(system, issue):
            d.reasons.append(
                f"looks like {issue['issue_id']} in a new system ({system}); "
                f"{system} is outside its scope, so it was not linked"
            )
            d.status = "needs_review"
            d.lookalike_issue_id = issue["issue_id"]
            d.predicted_issue_id = None
            return d
        if not txn_exists:
            d.status = "needs_review"
            d.reasons.append(f"transaction {exc['txn_id']} is not in the transaction table")
            return d
        return d

    lookalike = find_lookalike(exc, list(issues_by_id.values()), text_max, min_sim)
    if lookalike is not None:
        d.status = "needs_review"
        d.lookalike_issue_id = lookalike
        d.reasons.append(
            f"looks like {lookalike} in a new system ({system}); "
            f"{system} is outside its scope, so it was not linked"
        )
    return d
