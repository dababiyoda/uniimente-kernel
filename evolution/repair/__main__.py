"""Run the Package 3 experiment and emit its evidence record as JSON.

    python -m evolution.repair > record.json

Ledger-backed, so the run produces a verifiable hash chain alongside the record.
Reads nothing from the network, writes nothing outside stdout, spends nothing.
"""
from __future__ import annotations

import json
import sys
import argparse

from evolution.repair.harness import ReplacementExperiment
from provenance.ledger import EvidenceLedger
from evolution.repair.subjects import FROZEN, SR001, SR002, SR003


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--subject", choices=("frozen", "sr001", "sr002", "sr003"), default="frozen")
    args = parser.parse_args()
    ledger = EvidenceLedger("sha256:package3-governed-functional-replacement")
    record = ReplacementExperiment(ledger=ledger,
        subject={"sr001": SR001, "sr002": SR002, "sr003": SR003}.get(args.subject, FROZEN)).run()

    chain_ok, chain_msg = ledger.verify_chain()
    record["ledger"] = {"chain_verifies": chain_ok, "detail": chain_msg,
                        "head": ledger.head, "records": len(ledger.records)}

    json.dump(record, sys.stdout, indent=2, sort_keys=True, default=str)
    sys.stdout.write("\n")

    # Non-zero exit if the experiment's own invariants did not hold, so CI
    # cannot record a green run over a broken one.
    ok = (record["continuity"]["unchanged"]
          and record["detected_loss"]["lost"] is True
          and record["control_healthy"]["lost"] is False
          and chain_ok)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
