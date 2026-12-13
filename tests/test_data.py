"""Acceptance criteria 1-11: the synthetic data."""

import hashlib

from exception_triage.classifier import load_context
from exception_triage.db import connect, read_sql
from exception_triage.generate import FAMILIES, build
from exception_triage.issues import GENERIC_CODE, ISSUES_BY_ID


def test_ac1_volume_days_systems(conn):
    n = conn.execute("SELECT count(*) FROM transactions").fetchone()[0]
    assert 57_000 <= n <= 63_000

    def distinct(col):
        return conn.execute(f"SELECT count(DISTINCT {col}) FROM transactions").fetchone()[0]

    assert distinct("trade_date") == 60
    assert distinct("source_system") == 10
    assert distinct("asset_class") == 5


def _digest(path):
    c = connect(path)
    h = hashlib.sha256()
    for line in c.iterdump():
        h.update(line.encode())
    return h.hexdigest()


def test_ac2_same_seed_same_data(tmp_path):
    a, b, c = tmp_path / "a.db", tmp_path / "b.db", tmp_path / "c.db"
    build(a, seed=3, txns_per_day=200)
    build(b, seed=3, txns_per_day=200)
    build(c, seed=4, txns_per_day=200)
    assert _digest(a) == _digest(b)
    assert _digest(a) != _digest(c)


def test_ac3_seven_issues_two_share_a_system(conn):
    rows = conn.execute("SELECT scope_systems FROM known_issues").fetchall()
    assert len(rows) == 7
    systems = [s for (s,) in rows]
    assert len(set(systems)) < len(systems)


def test_ac4_populations_non_empty_and_in_scope(conn):
    ctx = load_context(conn)
    for issue in ctx.issues:
        pop = ctx.populations[issue["issue_id"]]
        assert pop, issue["issue_id"]
        marks = ",".join("?" * len(pop))
        q = f"SELECT DISTINCT source_system FROM transactions WHERE txn_id IN ({marks})"
        systems = {r[0] for r in conn.execute(q, sorted(pop))}
        assert systems <= set(issue["scope_systems"])


def test_ac5_duplicate_uti_uses_window_and_ignores_amends(conn):
    sql = read_sql("issues/ki_002.sql")
    assert "ROW_NUMBER() OVER" in sql
    ctx = load_context(conn)
    pop = ctx.populations["KI-002"]
    actions = {
        r[0]
        for r in conn.execute(
            f"SELECT action_type FROM transactions WHERE txn_id IN ({','.join('?' * len(pop))})",
            sorted(pop),
        )
    }
    assert actions == {"NEW"}
    # amendments that share a UTI with a NEW report exist and are not in the population
    amends = conn.execute(
        "SELECT a.txn_id FROM transactions a JOIN transactions n ON n.uti = a.uti "
        "WHERE a.action_type = 'AMEND' AND n.action_type = 'NEW' AND a.source_system = 'EQ-ALPHA'"
    ).fetchall()
    assert amends and not ({r[0] for r in amends} & pop)


def test_ac6_unknown_families_only_in_last_15_days(conn):
    rows = conn.execute(
        "SELECT min(bd.day_idx) FROM gt_transaction_defect g JOIN transactions t USING (txn_id) "
        "JOIN business_days bd ON bd.d = t.trade_date WHERE g.family LIKE 'UNK-%'"
    ).fetchone()
    assert rows[0] >= 46
    known_min = conn.execute(
        "SELECT min(bd.day_idx) FROM gt_transaction_defect g JOIN transactions t USING (txn_id) "
        "JOIN business_days bd ON bd.d = t.trade_date WHERE g.family LIKE 'KI-%'"
    ).fetchone()[0]
    assert known_min < 46


def test_ac7_unknown_family_design(conn):
    ki1 = ISSUES_BY_ID["KI-001"]
    assert FAMILIES["UNK-1"]["code"] == ki1["rejection_code"]
    assert FAMILIES["UNK-1"]["system"] not in ki1["scope_systems"]
    known_systems = {s for i in ISSUES_BY_ID.values() for s in i["scope_systems"]}
    assert FAMILIES["UNK-2"]["system"] in known_systems
    codes = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT e.rejection_code FROM exceptions e JOIN gt_exception_family g "
            "USING (exception_id) WHERE g.family = 'UNK-1'"
        )
    }
    assert codes <= {"RX-110", GENERIC_CODE}


def test_ac8_about_60_percent_raise_an_exception(conn):
    total, raised = conn.execute(
        "SELECT count(*), sum(EXISTS (SELECT 1 FROM exceptions e WHERE e.txn_id = g.txn_id)) "
        "FROM gt_transaction_defect g"
    ).fetchone()
    assert 0.5 <= raised / total <= 0.7


def test_ac9_quarter_generic(conn):
    total, generic = conn.execute(
        "SELECT count(*), sum(rejection_code = ?) FROM exceptions", (GENERIC_CODE,)
    ).fetchone()
    assert 0.2 <= generic / total <= 0.3


def test_ac10_missing_and_corrected(conn):
    missing = conn.execute(
        "SELECT count(*) FROM exceptions e WHERE NOT EXISTS "
        "(SELECT 1 FROM transactions t WHERE t.txn_id = e.txn_id)"
    ).fetchone()[0]
    assert missing >= 1
    corrected_after = conn.execute(
        "SELECT count(*) FROM exceptions e JOIN transactions t USING (txn_id) "
        "WHERE t.corrected_ts > e.raised_ts"
    ).fetchone()[0]
    assert corrected_after >= 1


def test_ac11_history_linked_new_not(conn):
    unlinked_history = conn.execute(
        "SELECT count(*) FROM exceptions e LEFT JOIN exception_issue_links l USING (exception_id) "
        "WHERE e.batch = 'history' AND l.exception_id IS NULL"
    ).fetchone()[0]
    linked_new = conn.execute(
        "SELECT count(*) FROM exceptions e JOIN exception_issue_links l USING (exception_id) "
        "WHERE e.batch = 'new'"
    ).fetchone()[0]
    assert unlinked_history == 0 and linked_new == 0


def test_message_wording_varies(conn):
    distinct = conn.execute("SELECT count(DISTINCT message) FROM exceptions").fetchone()[0]
    total = conn.execute("SELECT count(*) FROM exceptions").fetchone()[0]
    assert distinct / total > 0.5
