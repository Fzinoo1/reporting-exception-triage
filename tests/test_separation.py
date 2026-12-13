"""Acceptance criteria 12-13: ground truth and the test batch stay out of training."""

import re
import shutil
from pathlib import Path

import exception_triage
from exception_triage.classifier import fit
from exception_triage.config import Settings
from exception_triage.db import connect

ALLOWED = {"evaluate.py", "generate.py", "schema.sql"}


def test_ac12_only_evaluation_and_generator_read_ground_truth():
    root = Path(exception_triage.__file__).parent
    offenders = []
    for path in root.rglob("*"):
        if path.suffix not in {".py", ".sql"} or path.name in ALLOWED:
            continue
        if re.search(r"\bgt_\w+", path.read_text()):
            offenders.append(path.name)
    assert offenders == []


def test_ac13_threshold_does_not_depend_on_test_batch(built_db, tmp_path):
    reference = fit(connect(built_db), Settings())
    stripped = tmp_path / "no_new.db"
    shutil.copy(built_db, stripped)
    c = connect(stripped)
    c.execute(
        "UPDATE exceptions SET message = 'scrambled', rejection_code = 'RX-999' WHERE batch = 'new'"
    )
    c.commit()
    other = fit(c, Settings())
    assert other.threshold == reference.threshold
    assert other.report == reference.report
