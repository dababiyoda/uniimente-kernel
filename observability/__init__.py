"""Metrics, traces and logs, read from the ledger (#44).

    python -m observability STATE_DIR [metrics|traces|logs]

A second telemetry pipeline would be a second account of what happened, so this
derives everything from the one that exists. Payloads are never exported: only
types, states, ids and times. It reads a live institution without its lock.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime

__all__ = ["metrics", "prometheus", "traces", "logs"]


def _actions(ledger) -> dict[str, list]:
    out: dict[str, list] = {}
    for r in ledger.records:
        kind = str(r.payload.get("type", ""))
        if r.record_type == "event" and kind.startswith("action.") and r.payload.get("action_id"):
            out.setdefault(r.payload["action_id"], []).append(r)
    return out


def _seconds(first, last) -> float:
    a, b = (datetime.fromisoformat(r.ts_utc.replace("Z", "+00:00")) for r in (first, last))
    return (b - a).total_seconds()


def metrics(ledger) -> dict:
    last = [rs[-1].payload["type"].removeprefix("action.") for rs in _actions(ledger).values()]
    return {
        "chain_intact": ledger.verify_chain()[0],
        "records": len(ledger.records),
        "records_by_type": dict(Counter(r.record_type for r in ledger.records)),
        "events_by_type": dict(Counter(
            str(r.payload.get("type")) for r in ledger.by_type("event"))),
        "actions_by_final_state": dict(Counter(last)),
        "restarts": max(0, sum(r.payload.get("type") == "runtime.booted"
                               for r in ledger.by_type("event")) - 1),
    }


def prometheus(ledger) -> str:
    """Text exposition format, for a scraper someone else runs."""
    m = metrics(ledger)

    def esc(v):
        return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

    lines = [f"uniimente_chain_intact {int(m['chain_intact'])}",
             f"uniimente_restarts_total {m['restarts']}"]
    for name, label, key in (("uniimente_records_total", "type", "records_by_type"),
                             ("uniimente_events_total", "type", "events_by_type"),
                             ("uniimente_actions", "state", "actions_by_final_state")):
        lines += [f'{name}{{{label}="{esc(k)}"}} {v}' for k, v in sorted(m[key].items())]
    return "\n".join(lines) + "\n"


def traces(ledger) -> list[dict]:
    """One trace per action: every state it passed through and how long it took."""
    return [{"action_id": aid,
             "duration_seconds": _seconds(rs[0], rs[-1]),
             "spans": [{"state": r.payload["type"].removeprefix("action."),
                        "at": r.ts_utc, "seq": r.seq} for r in rs]}
            for aid, rs in _actions(ledger).items()]


def logs(ledger) -> list[dict]:
    return [{"at": r.ts_utc, "seq": r.seq, "record_type": r.record_type,
             "type": r.payload.get("type"), "action_id": r.payload.get("action_id"),
             "hash": r.hash} for r in ledger.records]
