"""TF-IDF similarity between exception messages and each issue's history."""

from __future__ import annotations

import re

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

_QUOTED = re.compile(r"'[^']*'")
_HAS_DIGIT = re.compile(r"\S*\d\S*")
_NON_ALPHA = re.compile(r"[^a-z ]+")


def normalise(message: str) -> str:
    """Lower-case and replace values (quoted strings, ids, numbers, dates) with tokens."""
    s = _QUOTED.sub(" val ", message.lower())
    s = _HAS_DIGIT.sub(" num ", s)
    s = _NON_ALPHA.sub(" ", s)
    return " ".join(s.split())


class TextIndex:
    """Reference messages grouped by issue, with max and top-5 mean cosine similarity."""

    def __init__(self, reference: dict[str, list[tuple[str, str]]]):
        self.issue_ids = list(reference)
        corpus = [normalise(t) for refs in reference.values() for _, t in refs]
        self.vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
        self.vectorizer.fit(corpus or ["empty"])
        self._ids = {k: [eid for eid, _ in v] for k, v in reference.items()}
        self._mats = {
            k: self.vectorizer.transform([normalise(t) for _, t in v]) for k, v in reference.items()
        }

    def transform(self, messages: list[str]):
        return self.vectorizer.transform([normalise(m) for m in messages])

    def similarities(self, items: list[tuple[str, str]]) -> dict[str, np.ndarray]:
        """For each issue, an (n, 2) array of [max, top-5 mean] similarity.

        A query never matches itself: if its id is in the reference set, that
        column is masked, so history features are leave-one-out.
        """
        q = self.transform([m for _, m in items])
        qids = [eid for eid, _ in items]
        out: dict[str, np.ndarray] = {}
        for issue_id in self.issue_ids:
            ref = self._mats[issue_id]
            if ref.shape[0] == 0:
                out[issue_id] = np.zeros((len(items), 2))
                continue
            sims = (q @ ref.T).toarray()
            ref_pos = {eid: j for j, eid in enumerate(self._ids[issue_id])}
            for i, eid in enumerate(qids):
                j = ref_pos.get(eid)
                if j is not None:
                    sims[i, j] = -1.0
            top = -np.sort(-sims, axis=1)[:, :5]
            valid = top >= 0
            best = top[:, 0].clip(min=0)
            mean = (top * valid).sum(axis=1) / np.maximum(valid.sum(axis=1), 1)
            out[issue_id] = np.column_stack([best, mean])
        return out
