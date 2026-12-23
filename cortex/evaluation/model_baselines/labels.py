"""Labels for the held-out geometry requests: the blind sheet, a second labeller's merge, and agreement (B.G7).

    python -m cortex.evaluation.model_baselines.labels sheet
    python -m cortex.evaluation.model_baselines.labels merge --sheet FILLED.csv --labeller ID --kind human --attest

The builder's own labels are provisional and never gold. Gold is an independent labeller's file; the builder's labels
only measure agreement. Independence is attested, not proven: this code can refuse a missing or self-made label
file, it cannot authenticate who filled in the sheet.
"""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

from . import common as C

CLASSES = ("constraint_feasibility", "deductive_logical", "optimization", "estimate", "causal", "strategic", "other")
STRATUM = {"constraint_feasibility": "formal", "deductive_logical": "formal", "optimization": "formal",
           "estimate": "estimation", "causal": "causal", "strategic": "strategic"}
SUITES = {p: C.HERE / "suites" / f"geometry-requests-{p}-v1.json" for p in ("dev", "heldout")}
PROVISIONAL = {p: C.HERE / "labels" / f"geometry-{p}-builder-provisional-v1.json" for p in ("dev", "heldout")}
SHEET = C.HERE / "labels" / "geometry-heldout-blind-sheet-v1.csv"
GOLD = C.HERE / "labels" / "geometry-heldout-gold-v1.json"
ATTESTATION = ("did_not_write_the_proposer", "did_not_write_the_requests", "did_not_see_the_builder_labels")
MIN_KAPPA = 0.60
MIN_PER_STRATUM = 10


def items(partition: str) -> list[dict]:
    return json.loads(SUITES[partition].read_text(encoding="utf-8"))["items"]


def write_sheet(path: Path = SHEET) -> None:
    """Id, text and blank columns only: no class, stratum, or builder label."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(["item_id", "text", "label", "note"])
        writer.writerows([i["item_id"], i["text"], "", ""] for i in items("heldout"))


def read_sheet(path: Path) -> dict[str, str]:
    with path.open(newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    if [(r.get("item_id"), r.get("text")) for r in rows] != [(i["item_id"], i["text"]) for i in items("heldout")]:
        raise C.Refused("the sheet's ids or texts are not the frozen held-out requests, in order")
    labels = {r["item_id"]: (r["label"] or "").strip() for r in rows}
    bad = {k: v for k, v in labels.items() if v not in CLASSES}
    if bad:
        raise C.Refused(f"unlabelled or unknown labels: {bad}")
    return labels


def agreement(a: dict[str, str], b: dict[str, str]) -> dict:
    """Raw agreement and Cohen's kappa over the same items; kappa is None when chance agreement is total."""
    if set(a) != set(b) or not a:
        raise C.Refused("the two label sets do not cover the same items")
    n = len(a)
    observed = sum(a[k] == b[k] for k in a) / n
    chance = sum(sum(v == c for v in a.values()) * sum(v == c for v in b.values()) for c in CLASSES) / n ** 2
    return {"n": n, "raw": observed, "kappa": None if chance == 1 else (observed - chance) / (1 - chance),
            "disagreements": sorted(k for k in a if a[k] != b[k])}


def merge(sheet: Path, labeller: str, kind: str, attested: bool, out: Path = GOLD) -> dict:
    if out.exists():
        raise C.Refused(f"{out.name} exists; a relabelling is a new, separately recorded file")
    gold = {"schema": "greg-geometry-labels/1", "partition": "heldout", "status": "INDEPENDENT_LABELS",
            "suite_sha256": C.sha256_file(SUITES["heldout"]),
            "labeller": {"id": labeller.strip(), "kind": kind, **{a: attested for a in ATTESTATION}},
            "labels": read_sheet(sheet)}
    builder = json.loads(PROVISIONAL["heldout"].read_text(encoding="utf-8"))["labels"]
    gold["agreement_with_builder"] = agreement(gold["labels"], builder)
    _check_labeller(gold)
    C.write_json(out, gold)
    return gold["agreement_with_builder"]


def _check_labeller(gold: dict) -> None:
    who = gold.get("labeller") or {}
    builder = json.loads(PROVISIONAL["heldout"].read_text(encoding="utf-8"))["labeller"]["id"]
    if not who.get("id") or who["id"].casefold() == builder.casefold():
        raise C.Refused("the held-out labels need a labeller other than the builder of the requests and proposer")
    if not all(who.get(a) is True for a in ATTESTATION):
        raise C.Refused(f"the labeller has not attested {list(ATTESTATION)}")


def independent_gold(path: Path = GOLD) -> dict:
    """The gold labels, or Refused with the reason. Agreement is recomputed, never read from the file."""
    if not path.exists():
        raise C.Refused("no independent labels: the builder's labels are provisional and never gold")
    gold = json.loads(path.read_text(encoding="utf-8"))
    _check_labeller(gold)
    if gold.get("status") != "INDEPENDENT_LABELS" or gold.get("suite_sha256") != C.sha256_file(SUITES["heldout"]):
        raise C.Refused("the labels are not independent labels of the frozen held-out requests")
    labels = gold["labels"]
    if set(labels) != {i["item_id"] for i in items("heldout")} or not set(labels.values()) <= set(CLASSES):
        raise C.Refused("the labels do not cover exactly the frozen held-out requests with known classes")
    agreed = agreement(labels, json.loads(PROVISIONAL["heldout"].read_text(encoding="utf-8"))["labels"])
    if agreed["kappa"] is None or agreed["kappa"] < MIN_KAPPA:
        raise C.Refused(f"agreement kappa {agreed['kappa']} is below the pre-registered {MIN_KAPPA}")
    thin = {s: n for s in sorted(set(STRATUM.values()))
            if (n := sum(STRATUM.get(v) == s for v in labels.values())) < MIN_PER_STRATUM}
    if thin:
        raise C.Refused(f"strata with fewer than {MIN_PER_STRATUM} independently labelled items: {thin}")
    return {"labels": labels, "labeller": gold["labeller"], "agreement": agreed, "sha256": C.sha256_file(path)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("sheet", "merge"))
    ap.add_argument("--sheet", type=Path)
    ap.add_argument("--labeller", default="")
    ap.add_argument("--kind", choices=("human", "agent_session"))
    ap.add_argument("--attest", action="store_true", help="I wrote neither the proposer nor the requests and have not "
                    "seen the builder's labels")
    args = ap.parse_args(argv)
    if args.command == "sheet":
        write_sheet()
        return 0
    if not args.sheet or not args.kind:
        ap.error("merge needs --sheet, --labeller, --kind and --attest")
    try:
        print(json.dumps(merge(args.sheet, args.labeller, args.kind, args.attest), indent=1))
    except C.Refused as exc:
        print(f"REFUSED: {exc}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
