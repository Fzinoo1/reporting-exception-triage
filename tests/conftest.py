import shutil

import pytest

from exception_triage.config import Settings
from exception_triage.db import connect
from exception_triage.generate import build
from exception_triage.pipeline import Triage


@pytest.fixture(scope="session")
def built_db(tmp_path_factory):
    """A full-size database, built once per test session (no triage yet)."""
    path = tmp_path_factory.mktemp("data") / "triage.db"
    build(path, seed=7)
    return path


@pytest.fixture(scope="session")
def triaged(tmp_path_factory, built_db):
    """A copy of the database with the new batch triaged. Treat as read-only."""
    path = tmp_path_factory.mktemp("triaged") / "triage.db"
    shutil.copy(built_db, path)
    conn = connect(path)
    triage = Triage(conn, Settings())
    results = triage.triage_new_batch()
    return {"path": path, "conn": conn, "triage": triage, "results": results}


@pytest.fixture
def scratch_db(tmp_path, triaged):
    """A writable copy of the triaged database for tests that change state."""
    path = tmp_path / "scratch.db"
    shutil.copy(triaged["path"], path)
    return path


@pytest.fixture(scope="session")
def conn(built_db):
    return connect(built_db)
