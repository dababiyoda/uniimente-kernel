"""How many plainly worded requests the machine turns into the right mission, with no model or with a local one (``--model``).

The sixty requests in ``phrasings.json`` were written by an agent told to read nothing, who knew only the eight kinds of
job and twenty open-ended ones a founder might delegate. Each carries what a careful assistant would take it to mean.
Five outcomes, and only the first is a success (an open-ended request that gets a proposal is ``proposed`` until a
person has read it against the outcome written beside it):

  right     the proposed mission has exactly the meaning written down beside the request
  misread   a mission was proposed that means something else (the dangerous one)
  asked     the machine asked a question instead
  no_route  the machine had nothing to propose
  unread    a mission was proposed that the machine's own solver would stop at, because it cannot read its schedule

A question may carry the machine's own reading for the person to accept in one reply. ``offered`` says what accepting it
would give, right or wrong; it is counted beside the outcome and never as one.
"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
import subprocess

WORDS = """
import json, sys
from pathlib import Path
from greg.capabilities import BUILTINS, CapabilityRegistry
from greg.cognition.catalog import initial_state
from greg.planner import PlannerContext, propose
registry = CapabilityRegistry()                           # what a new body hands its planner (greg/body.py, status)
for manifest, adapter in BUILTINS.values():
    registry.register(manifest, adapter, state=initial_state(manifest.capability_id))
known = registry.inventory()
request = json.load(sys.stdin)
from time import monotonic
transport = None
if request.get("model"):
    from greg import models
    transport = models.ModelRouter([models.OllamaRoute(request["model"])])
out = []
for words in request["words"]:
    context = PlannerContext(read_roots=(request["source"],), capabilities=known, workspace=Path(request["workspace"]))
    began = monotonic()
    try:
        got = propose(words, context, transport=transport)
    except Exception as exc:
        got = {"status": "ERROR", "why": f"{type(exc).__name__}: {exc}"[:300]}
    out.append({**got, "seconds": round(monotonic() - began, 1)})
    if got.get("reading"):
        out[-1]["accepted"] = propose(got["reading"], context)
from cortex.organs import schedule_extraction as schedules
def read_schedule(text):
    try:
        s = schedules.parse_controlled(text)
    except schedules.ExtractionError as exc:
        return {"unread": str(exc)}
    if schedules.audit(text, s):
        return {"unread": "; ".join(schedules.audit(text, s))}
    return {"shift": s["shift"], "jobs": [(k, v["hours"]) for k, v in s["jobs"].items()], "before": list(s.get("precedence", [])),
            "goal": s.get("objective")}
for p in out + [p["accepted"] for p in out if p.get("accepted")]:
    try:
        text = p["spec"]["strategies"][0]["params"]["problem"]["payload"]["schedule_request"]["text"]
    except (KeyError, IndexError, TypeError):
        continue
    p["schedule_read"] = read_schedule(text)
print(json.dumps(out, default=str))
"""


def _one(word: str) -> str:
    """A word without its plural ending: dishes and dish, pastries and pastry, signs and sign."""
    word = word.lower()
    if re.search(r"[^aeiou]ies$", word) and len(word) > 4:
        return word[:-3] + "y"
    if re.search(r"(?:ss|x|z|ch|sh)es$", word):
        return word[:-2]
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


def _low(name) -> str:
    return re.sub(r"[A-Za-z]+$", lambda m: _one(m[0]), str(name).strip().lower())


WANTED = {"verify_download": "equals", "word_limit": "lte", "file_search": "equals"}      # how the one fact is compared


def meaning(kind: str, spec: dict, read) -> dict | None:
    """What the proposed mission would really check, in the terms the phrasing's author used."""
    checks = spec["success_checks"]
    sensor = checks[0]["sensor"]
    params, function = sensor.get("params", {}), sensor.get("function") or sensor.get("capability")
    value, op = checks[0]["predicate"].get("value"), checks[0]["predicate"].get("op")
    if kind in WANTED and any(c["predicate"].get("op") != WANTED[kind] or c["predicate"].get("value") != value for c in checks
                              if c["sensor"].get("function") == function):
        return {"check": f"{function} {op} {value}, among {len(checks)} checks"}      # "at least" is not "at most", whatever the number
    if kind == "verify_download" and function == "hash.sha256":
        return {"file": params["path"], "sha256": value}
    if kind == "word_limit" and function == "text.wordcount":
        return {"file": params["path"], "max_words": value}
    if kind == "file_search" and function == "fs.search":
        return {"file": params["path"], "phrases": sorted(p.lower() for p in params["phrases"]), "absent": not value}
    if kind == "network" and function in ("graph.shortest_path", "graph.max_flow"):
        return {"question": "flow" if function == "graph.max_flow" else "shortest", "from": _low(params["source"]),
                "to": _low(params.get("sink") or params.get("target")), "arcs": sorted([_low(a), _low(b), n] for a, b, n in params["edges"])}
    if kind == "plan" and function == "lp.optimize":
        limits = [(sorted((_low(k), v) for k, v in c["coefficients"].items()), c["op"].replace("==", "="), c["rhs"]) for c in params["constraints"]]
        for v in params["variables"]:
            limits += [([(_low(v["name"]), 1)], "<=", v["upper"])] if v["upper"] is not None else []
            limits += [([(_low(v["name"]), 1)], ">=", v["lower"])] if v["lower"] else []
        return {"sense": params["objective"]["sense"], "objective": sorted((_low(k), v) for k, v in params["objective"]["coefficients"].items()),
                "limits": sorted(limits)}
    if kind == "portfolio" and function in ("selection.closure", "selection.budgeted"):
        return {"values": sorted((_low(i["id"]), i["value"]) for i in params["items"]), "needs": sorted([_low(a), _low(b)] for a, b in params["requires"]),
                "budget": params.get("budget")}
    if kind == "schedule" and function == "cognition.solve":
        return read and {"shift": read["shift"], "goal": read["goal"], "jobs": sorted((_low(k), v) for k, v in read["jobs"]),
                         "before": sorted([_low(a), _low(b)] for a, b in read["before"])}
    if kind == "brief" and spec["strategies"] and spec["strategies"][0].get("capability") == "brief.engineering":
        return {"repositories": sorted(r["name"] for r in spec["strategies"][0]["params"]["local"]), "standing": spec["closure"]["kind"] != "bounded"}
    return None


def expected(kind: str, want: dict) -> dict:
    if kind == "file_search":
        return {**want, "phrases": sorted(p.lower() for p in want["phrases"])}
    if kind == "network":
        return {"question": want["question"], "from": _low(want["from"]), "to": _low(want["to"]), "arcs": sorted([_low(a), _low(b), n] for a, b, n in want["arcs"])}
    if kind == "plan":
        return {"sense": want["sense"], "objective": sorted((_low(k), v) for k, v in want["objective"].items()),
                "limits": sorted((sorted((_low(k), v) for k, v in c["coefs"].items()), c["op"], c["rhs"]) for c in want["limits"])}
    if kind == "portfolio":
        return {"values": sorted((_low(k), v) for k, v in want["values"].items()), "needs": sorted([_low(a), _low(b)] for a, b in want["needs"]),
                "budget": want["budget"]}
    if kind == "schedule":
        return {"shift": want["shift"], "goal": want.get("goal", "total_completion_time"), "jobs": sorted((_low(k), v) for k, v in want["jobs"].items()), "before": sorted([_low(a), _low(b)] for a, b in want["before"])}
    if kind == "brief":
        return {"repositories": sorted(want["repositories"]), "standing": bool(want.get("standing"))}
    return want


def same(a, b) -> bool:
    return json.loads(json.dumps(a)) == json.loads(json.dumps(b))


def align(means: dict, want: dict) -> dict:
    """The proposal with its names spelled as the phrasing's author spelled them: ``trade_show`` is "trade show" and
    "salsa" may stand for "red salsa", but only where exactly one of the author's names fits and no other name in the proposal
    already stands for it. Quoted phrases are never respelled. Then sorted again."""
    def words(name):
        return {_one(w) for w in str(name).lower().replace("_", " ").replace("-", " ").split()}

    def names(value):
        if isinstance(value, str):
            return {value}
        return set().union(*map(names, value.values() if isinstance(value, dict) else value)) if isinstance(value, (list, tuple, dict)) else set()
    known = names({k: v for k, v in want.items() if k not in ("question", "sense", "goal")})

    his = {}
    for name in sorted(names({k: v for k, v in means.items() if k not in ("question", "sense", "goal", "file", "phrases")})):
        fits = [n for n in known if words(n) == words(name)] or [n for n in known if words(n) and (words(n) <= words(name) or words(name) <= words(n))]
        his[name] = fits[0] if len(fits) == 1 else name
    his = {name: to if list(his.values()).count(to) == 1 else name for name, to in his.items()}

    def spelled(value):
        if isinstance(value, str):
            return his.get(value, value)
        if isinstance(value, (list, tuple)):
            return [spelled(v) for v in value]
        return value

    def ordered(value, top=True):
        value = [ordered(v, False) for v in value] if isinstance(value, list) else value
        return sorted(value, key=json.dumps) if isinstance(value, list) and value and isinstance(value[0], list) else value
    return {k: ordered(v if k in ("question", "sense", "goal", "file", "phrases") else spelled(v)) for k, v in json.loads(json.dumps(means)).items()}


def judged(p: dict, got: dict) -> tuple:
    """(outcome, what the proposal means) for one request that can be understood."""
    if got["status"] != "PROPOSED":
        return {"NEEDS_INPUT": "asked"}.get(got["status"], "no_route"), None
    if "unread" in (got.get("schedule_read") or {}):                     # the solver would stop and ask at this sentence
        return "unread", got["schedule_read"]
    means, want = meaning(p["kind"], got["spec"], got.get("schedule_read")), expected(p["kind"], p["expected"])
    return "right" if means is not None and same(align(means, want), align(want, want)) else "misread", means


def run(phrasings: list[dict], *, kernel: Path, python: str, work: Path, environment: dict, model: str | None = None,
        timeout: float = 300) -> dict:
    """Files the requests name are created first, so no request fails for want of a file. ``model`` names a local Ollama
    model to offer the planner; without it no model is reachable. A request of kind ``ask`` lacks something or contradicts
    itself: proposing a mission for it is the error."""
    import generate
    source = Path(work) / "phrasings-source"
    source.mkdir(parents=True)
    for name in ("release.tar.gz", "installer.bin", "draft.txt", "essay.txt", "lease.txt", "policy.txt"):
        (source / name).write_text(f"{name}\n")
    for name in ("storefront", "billing"):
        (source / name).mkdir()
        generate.git(source / name, "init", "-q", "-b", "main")
        generate.git(source / name, "-c", "user.name=trial", "-c", "user.email=trial@localhost", "commit", "-q", "--allow-empty", "-m", "start")
    digest = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08"

    def fill(value):
        return json.loads(json.dumps(value).replace("{SRC}", str(source)).replace("{SHA}", digest))
    asked = [fill(p) for p in phrasings]
    done = subprocess.run([python, "-c", WORDS], cwd=kernel, env=environment, text=True, capture_output=True, timeout=timeout,
                          input=json.dumps({"model": model, "words": [p["words"] for p in asked], "source": str(source), "workspace": str(Path(work) / "ws")}))
    if done.returncode:
        raise RuntimeError(done.stderr[-1500:])
    rows = []
    for p, got in zip(asked, json.loads(done.stdout)):
        if p["kind"] == "ask":
            means = got["spec"]["intended_effect"] if got["status"] == "PROPOSED" else None
            outcome = "misread" if means else {"NEEDS_INPUT": "asked"}.get(got["status"], "no_route")
        elif got["status"] == "PROPOSED" and p["kind"] == "general":      # a person reads these, one by one
            means, outcome = got["spec"]["intended_effect"], "proposed"
        else:
            outcome, means = judged(p, got)
        offered = None
        if got.get("accepted"):
            offered = "wrong" if p["kind"] == "ask" else {"right": "right"}.get(judged(p, got["accepted"])[0], "wrong")
        rows.append({"id": p["id"], "kind": p["kind"], "outcome": outcome, "origin": got.get("origin"), "seconds": got["seconds"],
                     "words": p["words"].replace(str(source), "{SRC}").replace(digest, "{SHA}"),
                     **({"why": got["why"][:300]} if got.get("why") else {}), **({"restated": got["restated"]} if got.get("restated") else {}),
                     **({"took_it_to_mean": means, "expected": p.get("expected")} if outcome in ("misread", "proposed") else {}),
                     **({"offered": offered, "reading": got["reading"]} if offered else {}),
                     **({"question": got["questions"][0][:300]} if got.get("questions") else {})})
    table: dict = {}
    for r in rows:
        table.setdefault(r["kind"], Counter())[r["outcome"]] += 1
    offers = Counter(f"{'must ask' if r['kind'] == 'ask' else r['outcome']}: {r['offered']} reading offered" for r in rows if r.get("offered"))
    return {"rows": rows, "offered": dict(offers), "by_kind": {k: dict(v) for k, v in table.items()}, "total": dict(Counter(r["outcome"] for r in rows))}
