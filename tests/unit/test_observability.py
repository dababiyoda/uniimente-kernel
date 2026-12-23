"""Telemetry read from the ledger."""
import json

from observability import logs, metrics, prometheus, traces
from observability.__main__ import main
from provenance.ledger import EvidenceLedger

ANCHOR = "sha256:" + "a" * 64


def _fill(ledger):
    for state in ("proposed", "recorded"):
        ledger.append("event", {"type": f"action.{state}", "action_id": "A1",
                                "note": "SECRET"})
    ledger.append("event", {"type": "action.refused", "action_id": "A2", "reasons": ["SECRET"]})
    ledger.append("event", {"type": 'odd"\n', "x": "SECRET"})


def test_metrics_and_traces_follow_each_action():
    ledger = EvidenceLedger(ANCHOR)
    _fill(ledger)
    assert metrics(ledger)["actions_by_final_state"] == {"recorded": 1, "refused": 1}
    first = traces(ledger)[0]
    assert [s["state"] for s in first["spans"]] == ["proposed", "recorded"]
    assert first["duration_seconds"] >= 0


def test_no_payload_is_exported():
    ledger = EvidenceLedger(ANCHOR)
    _fill(ledger)
    assert "SECRET" not in prometheus(ledger) + json.dumps([traces(ledger), logs(ledger)])
    assert 'type="odd\\"\\n"' in prometheus(ledger)


def test_the_command_reads_a_running_institution(tmp_path, capsys):
    ledger = EvidenceLedger(ANCHOR, path=str(tmp_path / "ledger.jsonl"))   # holds the lock
    _fill(ledger)
    before = len(ledger.records)
    for view in ("metrics", "traces", "logs"):
        assert main([str(tmp_path), view]) == 0
    assert "uniimente_chain_intact 1" in capsys.readouterr().out
    assert len(ledger.records) == before
    assert main([str(tmp_path / "nothing")]) == 1
