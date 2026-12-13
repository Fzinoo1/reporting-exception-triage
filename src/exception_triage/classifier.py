"""Classification: deterministic evidence plus text similarity, calibrated by
logistic regression, with a known/unknown threshold chosen on history only.

Inputs are the operational tables (exceptions, exception_issue_links,
transactions, transaction_versions). Ground-truth tables are never read here.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

import numpy as np
from sklearn.linear_model import LogisticRegression

from .config import Settings
from .issues import GENERIC_CODE
from .populations import all_populations, load_issues, prior_populations
from .text import TextIndex

FEATURES = [
    "in_population",
    "in_prior_population",
    "scope_match",
    "code_match",
    "code_generic",
    "text_max",
    "text_top5",
    "txn_missing",
]
THRESHOLD_GRID = np.round(np.arange(0.05, 0.96, 0.01), 2)


@dataclass
class Context:
    issues: list[dict]
    populations: dict[str, set[str]]
    prior_populations: dict[str, set[str]]
    txn_ids: set[str]

    @property
    def issue_ids(self) -> list[str]:
        return [i["issue_id"] for i in self.issues]


def load_context(conn: sqlite3.Connection) -> Context:
    issues = load_issues(conn)
    return Context(
        issues=issues,
        populations=all_populations(conn, issues),
        prior_populations=prior_populations(conn, issues),
        txn_ids={r[0] for r in conn.execute("SELECT txn_id FROM transactions")},
    )


def feature_tensor(excs: list[dict], ctx: Context, index: TextIndex) -> np.ndarray:
    """Return an (n_exceptions, n_issues, n_features) array."""
    sims = index.similarities([(e["exception_id"], e["message"]) for e in excs])
    x = np.zeros((len(excs), len(ctx.issues), len(FEATURES)))
    for i, e in enumerate(excs):
        missing = e["txn_id"] not in ctx.txn_ids
        for k, issue in enumerate(ctx.issues):
            iid = issue["issue_id"]
            s = sims.get(iid, np.zeros((len(excs), 2)))
            x[i, k] = [
                e["txn_id"] in ctx.populations[iid],
                e["txn_id"] in ctx.prior_populations[iid],
                e["source_system"] in issue["scope_systems"],
                e["rejection_code"] == issue["rejection_code"],
                e["rejection_code"] == GENERIC_CODE,
                s[i, 0],
                s[i, 1],
                missing,
            ]
    return x


def scope_matrix(excs: list[dict], ctx: Context) -> np.ndarray:
    return np.array(
        [[e["source_system"] in i["scope_systems"] for i in ctx.issues] for e in excs], dtype=bool
    )


def _fit_lr(x: np.ndarray, truth: list[str], ctx: Context) -> LogisticRegression:
    n, k, f = x.shape
    y = np.array([[truth[i] == iid for iid in ctx.issue_ids] for i in range(n)]).reshape(-1)
    lr = LogisticRegression(max_iter=2000)
    lr.fit(x.reshape(n * k, f), y.astype(int))
    return lr


def _predict(lr: LogisticRegression, x: np.ndarray) -> np.ndarray:
    n, k, f = x.shape
    return lr.predict_proba(x.reshape(n * k, f))[:, 1].reshape(n, k)


def balanced_accuracy_by_threshold(
    probs: np.ndarray, truth_idx: np.ndarray, scope: np.ndarray
) -> np.ndarray:
    """Leave-one-issue-out simulation on labelled history.

    For each issue h, remove it from the candidate list. Its exceptions become
    'unknown'. An exception is predicted known when its best remaining
    candidate has probability >= threshold and is in scope. Returns mean
    balanced accuracy over the simulations, one value per grid threshold.
    """
    n, k = probs.shape
    scores = np.zeros((k, len(THRESHOLD_GRID)))
    for h in range(k):
        masked = probs.copy()
        masked[:, h] = -1.0
        best = masked.argmax(axis=1)
        best_p = masked[np.arange(n), best]
        best_in_scope = scope[np.arange(n), best]
        is_unknown = truth_idx == h
        for t, tau in enumerate(THRESHOLD_GRID):
            pred_known = (best_p >= tau) & best_in_scope
            known_recall = pred_known[~is_unknown].mean() if (~is_unknown).any() else 1.0
            unknown_recall = (~pred_known[is_unknown]).mean() if is_unknown.any() else 1.0
            scores[h, t] = (known_recall + unknown_recall) / 2
    return scores.mean(axis=0)


def choose_threshold(scores: np.ndarray) -> float:
    """Midpoint of the plateau of best thresholds, for stability."""
    best = np.flatnonzero(np.isclose(scores, scores.max()))
    return float(THRESHOLD_GRID[best[len(best) // 2]])


def expected_calibration_error(conf: np.ndarray, correct: np.ndarray, bins: int = 10) -> float:
    edges = np.linspace(0, 1, bins + 1)
    ece = 0.0
    for lo, hi in zip(edges[:-1], edges[1:], strict=True):
        m = (conf > lo) & (conf <= hi) if lo > 0 else (conf >= lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(conf[m].mean() - correct[m].mean())
    return float(ece)


@dataclass
class TriageModel:
    ctx: Context
    lr: LogisticRegression
    index: TextIndex
    threshold: float
    report: dict = field(default_factory=dict)

    def score(self, excs: list[dict]) -> tuple[np.ndarray, np.ndarray]:
        """Return (probabilities (n, k), features (n, k, f))."""
        x = feature_tensor(excs, self.ctx, self.index)
        return _predict(self.lr, x), x

    def coefficients(self) -> dict[str, float]:
        return {f: float(c) for f, c in zip(FEATURES, self.lr.coef_[0], strict=True)}


def load_history(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """
        SELECT e.*, l.issue_id AS linked_issue, bd.day_idx AS raised_day
        FROM exceptions AS e
        JOIN exception_issue_links AS l ON l.exception_id = e.exception_id
        JOIN business_days AS bd ON bd.d = date(e.raised_ts)
        WHERE e.batch = 'history'
        ORDER BY e.exception_id
        """
    ).fetchall()
    return [dict(r) for r in rows]


def _reference(excs: list[dict], ctx: Context) -> dict[str, list[tuple[str, str]]]:
    ref: dict[str, list[tuple[str, str]]] = {iid: [] for iid in ctx.issue_ids}
    for e in excs:
        ref[e["linked_issue"]].append((e["exception_id"], e["message"]))
    return ref


def fit(conn: sqlite3.Connection, settings: Settings, ctx: Context | None = None) -> TriageModel:
    """Train on history days 1..train_days, choose the threshold on the rest of history,
    then refit on all history with the chosen threshold kept fixed."""
    ctx = ctx or load_context(conn)
    history = load_history(conn)
    train = [e for e in history if e["raised_day"] <= settings.train_days]
    val = [e for e in history if e["raised_day"] > settings.train_days]

    train_index = TextIndex(_reference(train, ctx))
    x_train = feature_tensor(train, ctx, train_index)
    lr = _fit_lr(x_train, [e["linked_issue"] for e in train], ctx)

    x_val = feature_tensor(val, ctx, train_index)
    p_val = _predict(lr, x_val)
    truth_idx = np.array([ctx.issue_ids.index(e["linked_issue"]) for e in val])
    scores = balanced_accuracy_by_threshold(p_val, truth_idx, scope_matrix(val, ctx))
    threshold = choose_threshold(scores)
    conf = p_val.max(axis=1)
    correct = p_val.argmax(axis=1) == truth_idx
    report = {
        "train_exceptions": len(train),
        "validation_exceptions": len(val),
        "threshold": threshold,
        "validation_balanced_accuracy": float(scores.max()),
        "validation_top1_accuracy": float(correct.mean()),
        "validation_ece": expected_calibration_error(conf, correct),
    }

    full_index = TextIndex(_reference(history, ctx))
    x_all = feature_tensor(history, ctx, full_index)
    lr_full = _fit_lr(x_all, [e["linked_issue"] for e in history], ctx)
    return TriageModel(ctx=ctx, lr=lr_full, index=full_index, threshold=threshold, report=report)
