"""Acceptance criteria 26-27: CLI end to end and a deterministic evaluation."""

import json

from exception_triage.cli import main


def test_ac26_ac27_cli_end_to_end(tmp_path, capsys):
    db = str(tmp_path / "cli.db")
    main(["--db", db, "build-data", "--seed", "7"])
    main(["--db", db, "triage"])
    out1, out2 = tmp_path / "e1.json", tmp_path / "e2.json"
    main(["--db", db, "evaluate", "--out", str(out1)])
    main(["--db", db, "evaluate", "--out", str(out2)])
    main(["--db", db, "impact", "KI-003"])
    text = capsys.readouterr().out
    assert "Triaged" in text and "KI-003 Late reporting" in text
    assert out1.read_text() == out2.read_text()
    metrics = json.loads(out1.read_text())
    for key in [
        "known_vs_unknown_accuracy",
        "known_linked_to_right_issue",
        "auto_link_precision",
        "unknown_wrongly_auto_linked",
        "impact_by_issue",
        "queue",
        "model",
    ]:
        assert key in metrics
    assert metrics["queue"]["unknown_families_surfaced"] <= 4
    assert set(metrics["impact_by_issue"]) == {f"KI-00{i}" for i in range(1, 8)}
    assert "threshold" in metrics["model"] and "validation_ece" in metrics["model"]
