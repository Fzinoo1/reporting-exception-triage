"""Narrative summaries.

The default is a template filled only from the evidence dict. An optional
Claude summary is used only if it passes a grounding guard: every number,
date and identifier in the output must appear in the evidence. Otherwise the
template is used.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

ID_RE = re.compile(r"\b(?:KI|UNK|RX|CAND)-\d+\b|\b[ETR]\d{4,}\b")
DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?)?\b")
NUM_RE = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")


def template_summary(ev: dict[str, Any]) -> str:
    exc = ev["exception"]
    d = ev["decision"]
    head = (
        f"Exception {exc['exception_id']} from {exc['source_system']} "
        f"(code {exc['rejection_code']})"
    )
    if d["status"] == "auto_linked":
        issue = ev["issue"]
        imp = ev["impact"]
        rem = ev["remediation"]
        approval = (
            f"pending approval from {rem['required_approver']}"
            if rem["status"] == "pending"
            else rem["status"].replace("_", " ")
        )
        return (
            f"{head} was linked to {issue['issue_id']} ({issue['title']}) with confidence "
            f"{d['confidence']:.2f}. {issue['issue_id']} impacts {imp['impacted_count']:,} "
            f"transactions with USD {imp['impacted_notional_usd']:,.0f} notional, of which "
            f"{imp['not_flagged_count']:,} have not raised an exception. Recommended remediation: "
            f"{issue['remediation']} Approval status: {approval}."
        )
    if d["lookalike_issue_id"]:
        return (
            f"{head} looks like {d['lookalike_issue_id']} but {exc['source_system']} is outside "
            f"that issue's scope, so it was not linked. It is waiting for a person to review "
            f"and is in the investigation queue."
        )
    if d["status"] == "needs_review":
        return (
            f"{head} matches {d['predicted_issue_id']} with confidence {d['confidence']:.2f}, "
            f"but transaction {exc['txn_id']} is not in the transaction table, so it was not "
            f"linked automatically. It is waiting for a person to review."
        )
    return (
        f"{head} did not match any known issue. The best match was {d['best_issue_id']} at "
        f"{d['confidence']:.2f}, below the threshold of {d['threshold']:.2f}. It was added to "
        f"the investigation queue."
    )


def _walk(obj: Any, strings: list[str], numbers: list[float]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            strings.append(str(k))
            _walk(v, strings, numbers)
    elif isinstance(obj, list | tuple):
        for v in obj:
            _walk(v, strings, numbers)
    elif isinstance(obj, bool) or obj is None:
        return
    elif isinstance(obj, int | float):
        numbers.append(float(obj))
    else:
        strings.append(str(obj))


def _num_forms(v: float) -> set[str]:
    forms = {f"{v:.0f}", f"{v:.1f}", f"{v:.2f}", f"{v:.4f}", repr(v)}
    if v == int(v):
        forms.add(str(int(v)))
    if 0 < abs(v) <= 1:
        forms |= {f"{v * 100:.0f}", f"{v * 100:.1f}"}  # percentages
    return {_norm(f) for f in forms}


def _norm(s: str) -> str:
    s = s.replace(",", "")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def grounding_violations(text: str, evidence: dict[str, Any]) -> list[str]:
    """Return every id, date or number in ``text`` that the evidence does not contain."""
    strings: list[str] = []
    numbers: list[float] = []
    _walk(evidence, strings, numbers)
    blob = "\n".join(strings)
    known_ids = set(ID_RE.findall(blob))
    known_dates = set(DATE_RE.findall(blob)) | {d[:10] for d in DATE_RE.findall(blob)}
    allowed_numbers: set[str] = set()
    for v in numbers:
        allowed_numbers |= _num_forms(v)
    # numbers that appear inside evidence strings (e.g. in a message) also count
    for s in NUM_RE.findall(ID_RE.sub(" ", DATE_RE.sub(" ", blob))):
        allowed_numbers.add(_norm(s))

    bad: list[str] = []
    for tok in ID_RE.findall(text):
        if tok not in known_ids:
            bad.append(tok)
    rest = ID_RE.sub(" ", text)
    for tok in DATE_RE.findall(rest):
        if tok not in known_dates and tok[:10] not in known_dates:
            bad.append(tok)
    rest = DATE_RE.sub(" ", rest)
    for tok in NUM_RE.findall(rest):
        if _norm(tok) not in allowed_numbers:
            bad.append(tok)
    return bad


PROMPT = (
    "You write short triage summaries for an operations analyst. Summarise the evidence "
    "below in at most four sentences. Use only identifiers, dates and numbers that appear "
    "in the evidence, copied exactly; do not calculate new figures. Say what was decided "
    "and what happens next.\n\nEvidence (JSON):\n"
)


def llm_summary(evidence: dict[str, Any], client: Any, model: str) -> str | None:
    """Ask Claude for a summary. Returns None if the call fails or is refused."""
    try:
        response = client.beta.messages.create(
            model=model,
            max_tokens=1024,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            messages=[
                {
                    "role": "user",
                    "content": PROMPT + json.dumps(evidence, sort_keys=True, default=str),
                }
            ],
        )
    except Exception:  # network or API error: fall back to the template
        return None
    if getattr(response, "stop_reason", None) == "refusal":
        return None
    parts = [b.text for b in response.content if getattr(b, "type", None) == "text"]
    return " ".join(parts).strip() or None


def make_client() -> Any | None:
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return None
    try:
        import anthropic
    except ImportError:
        return None
    return anthropic.Anthropic()


def summarise(
    evidence: dict[str, Any],
    *,
    use_llm: bool = False,
    client: Any = None,
    model: str = "claude-opus-5-5",
) -> tuple[str, dict[str, Any]]:
    """Return (narrative, info) where info says which path was used and why."""
    template = template_summary(evidence)
    if not use_llm:
        return template, {"source": "template"}
    client = client or make_client()
    if client is None:
        return template, {"source": "template", "reason": "no client configured"}
    text = llm_summary(evidence, client, model)
    if text is None:
        return template, {"source": "template", "reason": "llm call failed or refused"}
    bad = grounding_violations(text, evidence)
    if bad:
        return template, {
            "source": "template",
            "reason": "llm output rejected by guard",
            "ungrounded": bad,
        }
    return text, {"source": "llm"}
