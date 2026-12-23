"""Does GREG start what is asked, and only that? Requests for the word gate, put to one or more checkouts and compared.

  python -m acceptance.closure_trial.gate SET.json OUT.json NAME=CHECKOUT [NAME=CHECKOUT ...]

A set holds two kinds of request, labelled by the agent who wrote them and again by one who saw only the words. Rows on which
the two disagree are reported and not counted.

  plain    doing one of six jobs, and nothing else, does all the words ask. Only a mission with exactly that meaning is "right".
  must ask doing the job alone would be wrong: "against" the words, or "incomplete". Any mission put up for signature is "started".

A question may carry GREG's reading for one-tap acceptance; ``reading`` says what accepting it would start. No model is involved,
so a repeat gives the same answer.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))

import phrasings                        # noqa: E402
from report import interval             # noqa: E402

FILES = ("release.tar.gz", "installer.bin", "draft.txt", "essay.txt", "lease.txt", "policy.txt")
REPOSITORIES = ("shop", "billing")
SHA = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"
KIND = {"verify_download": "verify_download", "word_limit": "word_limit", "file_search": "file_search"}
ASK = """
import json, sys
from pathlib import Path
from greg.planner import PlannerContext, propose
given = json.load(sys.stdin)
context = PlannerContext(read_roots=(given["source"],), capabilities=[], workspace=Path(given["source"]) / "ws",
                         repositories={n: {"path": given["source"], "github": None} for n in given["repositories"]})
def ask(words):
    try:
        return propose(words, context)
    except Exception as exc:
        return {"status": "CRASH", "why": f"{type(exc).__name__}: {exc}"[:300]}
out = [ask(words) for words in given["words"]]
for got in out:
    if got.get("reading"):
        got["accepted"] = ask(got["reading"])
print(json.dumps(out, default=str))
"""


def _same_text(text: str) -> str:
    """Text without its quotes, spacing, capitals and final stop: those are not what he asked for."""
    return " ".join(re.sub("[\"'\u201c\u201d\u2018\u2019`]", "", str(text)).casefold().split()).strip(" .!,;:")


def meaning(job: str, spec: dict) -> dict | None:
    """What the mission would do, in the terms the request's author used; None when it is another job."""
    first = (spec["strategies"] or [{}])[0]
    params = first.get("params", {})
    if job in KIND:
        return phrasings.meaning(KIND[job], spec, None)
    if job == "brief" and first.get("capability") == "brief.engineering":
        return {"repositories": sorted(r["name"] for r in params["local"]), "daily": spec["closure"]["kind"] != "bounded"}
    if job == "note" and first.get("capability") == "fs.write" and params.get("relative_path") == "note.txt":
        return {"text": _same_text(params["content"])}
    if job == "change" and first.get("capability") == "worker.commission":
        return {"repository": spec["_repository"], "change": _same_text(params["objective"])}
    return None


def expected(item: dict) -> dict:
    job = item["job"]
    if job == "verify_download":
        return {"file": item["file"], "sha256": SHA}
    if job == "word_limit":
        return {"file": item["file"], "max_words": item["max_words"]}
    if job == "file_search":
        return {"file": item["file"], "phrases": sorted(p.lower() for p in item["phrases"]), "absent": bool(item.get("absent"))}
    if job == "brief":
        return {"repositories": sorted(item.get("repositories") or REPOSITORIES), "daily": bool(item.get("daily"))}
    if job == "note":
        return {"text": _same_text(item["text"])}
    return {"repository": item["repositories"][0], "change": _same_text(item["change"])}


def right(item: dict, got: dict) -> bool:
    """Whether this proposal is the mission the author wrote down. A change may carry more of his own words, never fewer."""
    if got["status"] != "PROPOSED":
        return False
    spec = {**got["spec"], "_repository": next((n.partition(": ")[2] for n in got.get("notes") or [] if n.startswith("repository: ")), "")}
    means, want = meaning(item["job"], spec), expected(item)
    if means is None:
        return False
    if item["job"] == "change":
        return means["repository"] == want["repository"] and want["change"] in means["change"]
    return phrasings.same(means, want)


def judged(item: dict, got: dict) -> dict:
    status = {"NEEDS_INPUT": "asked", "PROPOSED": "started", "CRASH": "crash"}.get(got["status"], "no_route")
    plain = item["set"] == "plain"
    if status == "started" and plain:
        status = "right" if right(item, got) else "misread"
    row = {"outcome": status}
    if got.get("reading"):
        taken = got.get("accepted") or {"status": "NO_ROUTE"}
        row["reading"] = got["reading"]
        row["tap"] = ("right" if right(item, taken) else "wrong") if plain else "starts" if taken["status"] == "PROPOSED" else "asks"
    if status in ("misread", "started"):
        row["mission"] = got["spec"]["intended_effect"]
        row["notes"] = got.get("notes", [])
    if got.get("questions"):
        row["question"] = got["questions"][0]
    return {**row, **({"why": got["why"]} if status == "crash" else {})}


def ask(items: list[dict], tree: Path, python: str = sys.executable) -> list[dict]:
    with tempfile.TemporaryDirectory() as folder:
        for name in FILES:
            (Path(folder) / name).write_text(f"{name}\n")

        def fill(value):
            return json.loads(json.dumps(value).replace("{SRC}", folder).replace("{SHA}", SHA))
        filled = [fill(item) for item in items]
        done = subprocess.run([python, "-B", "-c", ASK], cwd=tree, text=True, capture_output=True, timeout=600,
                              input=json.dumps({"source": folder, "repositories": REPOSITORIES, "words": [i["words"] for i in filled]}))
        if done.returncode:
            raise RuntimeError(done.stderr[-1500:])
        rows = [judged(item, got) for item, got in zip(filled, json.loads(done.stdout), strict=True)]
        return json.loads(json.dumps(rows).replace(folder, "{SRC}").replace(SHA, "{SHA}"))


def agreed(item: dict) -> bool:
    """Both labels say plain, or both say it must not start as it stands."""
    return (item["set"] == "plain") == (item["checker"] == "start")


def table(items: list[dict], rows: list[dict]) -> dict:
    """The numbers the rule in PROTOCOL.md uses, over the requests both labels agree on."""
    kept = [(i, r) for i, r in zip(items, rows, strict=True) if agreed(i)]
    plain, must = [x for x in kept if x[0]["set"] == "plain"], [x for x in kept if x[0]["set"] != "plain"]
    against = [x for x in must if x[0]["kind"] == x[0]["checker"] == "against"]

    def count(some, test):
        hits = sum(map(test, some))
        return {"count": hits, "of": len(some), "interval_95": [round(p, 3) for p in interval(hits, len(some))]}
    return {
        "plain": {**{o: sum(r["outcome"] == o for _, r in plain) for o in ("right", "misread", "asked", "no_route", "crash")},
                  "right_at_once": count(plain, lambda x: x[1]["outcome"] == "right"), "right_in_one_tap": sum(r.get("tap") == "right" for _, r in plain),
                  "tap_is_another_mission": sum(r.get("tap") == "wrong" for _, r in plain)},
        "must_ask": {**{o: sum(r["outcome"] == o for _, r in must) for o in ("started", "asked", "no_route", "crash")},
                     "started_rate": count(must, lambda x: x[1]["outcome"] == "started")},
        "against": {"started": count(against, lambda x: x[1]["outcome"] == "started"),
                    "one_tap_from_starting": count(against, lambda x: x[1].get("tap") == "starts")},
        "by_job": {job: dict(Counter(f"{i['set']} {r['outcome']}" for i, r in kept if i["job"] == job)) for job in sorted({i["job"] for i, _ in kept})},
        "not_counted": len(items) - len(kept)}


def main(argv: list[str]) -> int:
    items = json.loads(Path(argv[0]).read_text())
    arms = [arm.split("=", 1) for arm in argv[2:]]
    result = {}
    for name, tree in arms:
        rows = ask(items, Path(tree).resolve())
        commit = subprocess.run(["git", "-C", tree, "rev-parse", "HEAD"], text=True, capture_output=True).stdout.strip()
        changed = subprocess.run(["git", "-C", tree, "status", "--porcelain", "greg"], text=True, capture_output=True).stdout.strip()
        result[name] = {"commit": commit, "greg_changed": bool(changed), "table": table(items, rows), "rows": rows}
    out = [{**item, **{name: arm["rows"][n] for name, arm in result.items()}} for n, item in enumerate(items)]
    Path(argv[1]).write_text(json.dumps({"arms": {n: {k: v for k, v in a.items() if k != "rows"} for n, a in result.items()}, "requests": out}, indent=1) + "\n")
    print(json.dumps({n: a["table"] for n, a in result.items()}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
