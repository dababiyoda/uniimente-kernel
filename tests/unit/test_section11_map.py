"""Directive section 11's twelve behaviours, and the eighteen of directive 2026-12-23 section XXV, as one
machine-checked map of one connected mission (acceptance/section11.json; the eighteen under "section25").

Fast: no body runs. The map is checked against the connected mission's own source, parsed with ast:
(a) exactly behaviours 1-12, each worded verbatim as the founder wrote it (BEHAVIOURS below);
(b) every connected_test node exists as a test function in its module;
(c) every step_map_key is one the fifteen-step test writes (steps[n] = ... or s11["Wn"] = ..., the latter under
    the step map's "section11" key), and every gap the test records for a cited key (GAPS, S11_GAPS) is carried
    verbatim in the row's gap;
(d) a shown row claims no missing part and names no open work; partial and open rows carry both;
(e) statuses come from the allowed set;
(f) a section XXV row also names what shows it: each helper must be one the connected test runs, each assertion one it
    makes (compared as parsed, not as text), each path::name a test that exists. It says what is not shown, and a limit
    the test records for a cited key stands in the row or in a section 11 row it leans on, so no limit is written twice.
The fail-before cases run the same checker on deliberately damaged copies of the source, never on the real file.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / "acceptance" / "section11.json"
STATUSES = {"shown_in_connected_mission", "partial", "open"}
SHOWN = "shown_in_connected_mission"
MISSING_PHRASES = ("not shown", "not exercised", "not recorded", "not yet", "open work")

# Founder directive 2026-11-22, section 11, verbatim (numbered list).
BEHAVIOURS = (
    "GREG receives a founder-authorized, bounded goal.",
    "Its persistent Body records the goal and begins work.",
    "Its Mind chooses the required reasoning and computational methods.",
    "Relevant organs supply real information through canonical interfaces.",
    "The system identifies and correctly handles a missing capability, if encountered.",
    "It works through available tools and authorized resources.",
    "It survives interruption, restarts, duplicate events, and unavailable dependencies.",
    "It distinguishes proposed, attempted, refused, performed, and completed actions.",
    "The Consequence Gate prevents actions outside the grant.",
    "It produces an inspectable outcome and accurate evidence.",
    "It reconciles incomplete or uncertain work.",
    "It retains useful knowledge or capability so a later mission becomes measurably easier.",
)

# Founder directive 2026-12-23, section XXV, verbatim (numbered list).
CONNECTED = (
    "GREG receives a founder-authorized, bounded objective.",
    "The objective becomes durable institutional state.",
    "The Mind determines the relevant bottleneck and strategy.",
    "Appropriate reasoning methods are selected.",
    "Relevant Organs supply information through canonical interfaces.",
    "The Body executes the authorized work.",
    "A missing capability is detected where deliberately introduced.",
    "Capability Genesis acquires, composes, or constructs a suitable replacement.",
    "The replacement is tested in a bounded environment.",
    "The original mission resumes.",
    "An interruption or dependency failure occurs.",
    "The institution recovers without losing mission integrity.",
    "Duplicate or stale events are handled correctly.",
    "Unauthorized actions are prevented.",
    "The resulting outcome is independently inspectable.",
    "Incomplete or uncertain obligations are reconciled.",
    "Useful knowledge or capability is retained.",
    "A subsequent comparable mission benefits measurably from that retained competence.",
)


def load_map() -> dict:
    return json.loads(MAP.read_text())


def test_functions(source: str) -> set[str]:
    return {n.name for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


test_functions.__test__ = False   # a helper, not a pytest test


def written_keys(source: str) -> set[str]:
    """Keys the connected test writes into its step map: steps[<int>] = ... as "<int>", and s11["<W>"] = ... as
    "section11.<W>" when the step map carries s11 under "section11"."""
    tree = ast.parse(source)
    found = {"steps": set(), "s11": set()}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id in found
                        and isinstance(t.slice, ast.Constant)):
                    found[t.value.id].add(t.slice.value)
    s11_exported = any(isinstance(n, ast.Dict) and any(
        isinstance(k, ast.Constant) and k.value == "section11" and isinstance(v, ast.Name) and v.id == "s11"
        for k, v in zip(n.keys, n.values)) for n in ast.walk(tree))
    keys = {str(k) for k in found["steps"] if isinstance(k, int)}
    if s11_exported:
        keys |= {f"section11.{k}" for k in found["s11"] if isinstance(k, str)}
    return keys


def recorded_gaps(source: str) -> dict[str, str]:
    """The connected test's own gap texts per step-map key (module-level GAPS and S11_GAPS literals)."""
    out = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name == "GAPS":
                out.update({str(k): v for k, v in ast.literal_eval(node.value).items()})
            elif name == "S11_GAPS":
                out.update({f"section11.{k}": v for k, v in ast.literal_eval(node.value).items()})
    return out


def problems(doc: dict, sources: dict[str, str]) -> list[str]:
    """Every way the map disagrees with the founder's wording or the connected test's source. sources maps a module
    path (relative to the repository root) to its text."""
    bad = []
    rows = doc.get("behaviours", [])
    if [r.get("number") for r in rows] != list(range(1, 13)):
        bad.append(f"behaviours are {[r.get('number') for r in rows]}, not exactly 1-12 in order")
    for r in rows:
        n = r.get("number")
        if not isinstance(n, int) or not 1 <= n <= 12:
            continue
        if r.get("founder_wording") != BEHAVIOURS[n - 1]:
            bad.append(f"{n}: wording differs from section 11")
        if r.get("status") not in STATUSES:
            bad.append(f"{n}: status {r.get('status')!r} not in {sorted(STATUSES)}")
        path, _, func = (r.get("connected_test") or "").partition("::")
        if path not in sources:
            bad.append(f"{n}: connected test module {path!r} not found")
            continue
        source = sources[path]
        if func not in test_functions(source):
            bad.append(f"{n}: no function {func!r} in {path}")
        keys, written, gaps = r.get("step_map_keys") or [], written_keys(source), recorded_gaps(source)
        if not keys:
            bad.append(f"{n}: no step_map_keys")
        for k in keys:
            if k not in written:
                bad.append(f"{n}: step-map key {k!r} is not written by {func}")
            elif k in gaps and gaps[k] not in (r.get("gap") or ""):
                bad.append(f"{n}: gap omits the test's own recorded gap for {k}")
        if not (r.get("evidence_tier") or "").strip():
            bad.append(f"{n}: no evidence_tier")
        gap, work = (r.get("gap") or "").strip(), (r.get("open_work") or "").strip()
        if r.get("status") == SHOWN:
            if work:
                bad.append(f"{n}: shown yet names open work")
            hits = [p for p in MISSING_PHRASES if p in gap.lower()]
            if hits:
                bad.append(f"{n}: shown yet its gap says {hits}")
        elif r.get("status") in STATUSES:
            if not gap or not work:
                bad.append(f"{n}: {r.get('status')} needs both gap and open_work")
    return bad


def run_by(source: str, func: str) -> dict[str, ast.FunctionDef]:
    """``func`` and every module-level function it names, directly or through another."""
    defined = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}
    out, queue = {}, [func]
    while queue:
        name = queue.pop()
        if name in defined and name not in out:
            out[name] = defined[name]
            queue += [n.id for n in ast.walk(defined[name]) if isinstance(n, ast.Name)]
    return out


def connected_problems(doc: dict, sources: dict[str, str]) -> list[str]:
    """``problems`` for section XXV's rows (rule f)."""
    bad, part = [], doc.get("section25", {})
    rows = part.get("behaviours", [])
    path, _, func = doc["connected_mission"].partition("::")
    written, gaps, ran = written_keys(sources[path]), recorded_gaps(sources[path]), run_by(sources[path], func)
    asserted = {ast.unparse(a.test) for f in ran.values() for a in ast.walk(f) if isinstance(a, ast.Assert)}
    eleven = {r["number"]: r.get("gap") or "" for r in doc["behaviours"]}
    if [r.get("number") for r in rows] != list(range(1, 19)):
        bad.append(f"connected behaviours are {[r.get('number') for r in rows]}, not exactly 1-18 in order")
    if part.get("vepmc") != 0 or not part.get("limits"):
        bad.append("section25 must carry its limits and vepmc 0: nothing here is verified external progress")
    for r, wording in zip(rows, CONNECTED):
        n = f"XXV.{r['number']}"
        if r.get("founder_wording") != wording:
            bad.append(f"{n}: wording differs from section XXV")
        if r.get("status") not in STATUSES:
            bad.append(f"{n}: status {r.get('status')!r} not in {sorted(STATUSES)}")
        if (r.get("status") == SHOWN) == bool(r.get("open_work")):
            bad.append(f"{n}: a shown row names no open work, and any other row names some")
        if not (r.get("not_shown") or "").strip():
            bad.append(f"{n}: does not say what is not shown")
        if not r.get("step_map_keys") or not r.get("shown_by"):
            bad.append(f"{n}: cites no step-map key or nothing that shows it")
        bad += [f"{n}: leans on no section 11 row {k}" for k in r.get("section11", []) if k not in eleven]
        carried = " ".join([r.get("not_shown") or "", *(eleven.get(k, "") for k in r.get("section11", []))])
        for k in r.get("step_map_keys", []):
            if k not in written:
                bad.append(f"{n}: step-map key {k!r} is not written by {func}")
            elif gaps.get(k, "") not in carried:
                bad.append(f"{n}: neither it nor a row it leans on carries the test's recorded gap for {k}")
        for item in r.get("shown_by", []):
            module, _, name = item.partition("::")
            if item.startswith("assert "):
                stands = ast.unparse(ast.parse(item).body[0].test) in asserted
            else:
                stands = name in test_functions(sources.get(module, "")) if name else item in ran and item != func
            if not stands:
                bad.append(f"{n}: gone, or no longer run: {item!r}")
    return bad


def real_sources(doc: dict) -> dict[str, str]:
    out = {}
    cited = [i for r in doc["section25"]["behaviours"] for i in r["shown_by"] if "::" in i and i[:7] != "assert "]
    for node in [r["connected_test"] for r in doc["behaviours"]] + cited:
        path = node.partition("::")[0]
        if (ROOT / path).is_file():
            out[path] = (ROOT / path).read_text()
    return out


# ------------------------------------------------------------------------------------------------- the map holds
def test_section11_map_matches_the_wording_and_the_connected_mission():
    doc = load_map()
    assert problems(doc, real_sources(doc)) == []


def test_section25_map_matches_the_wording_and_what_the_connected_mission_runs():
    doc = load_map()
    assert connected_problems(doc, real_sources(doc)) == []


def test_statuses_are_the_recorded_ones():
    """All twelve are shown once W7 runs, each at laboratory tier with the gaps its row carries; changing one is a
    deliberate edit."""
    by = {r["number"]: r["status"] for r in load_map()["behaviours"]}
    assert {n for n, s in by.items() if s == "partial"} == set()
    assert {n for n, s in by.items() if s == "open"} == set()
    assert {r["number"] for r in load_map()["section25"]["behaviours"] if r["status"] != SHOWN} == {3}


def test_every_written_section11_key_is_mapped():
    """No W-item the connected test writes is left out of the map."""
    doc = load_map()
    written = set().union(*(written_keys(s) for s in real_sources(doc).values()))
    cited = {k for r in doc["behaviours"] + doc["section25"]["behaviours"] for k in r["step_map_keys"]}
    assert {k for k in written if k.startswith("section11.")} <= cited


# ------------------------------------------------------------------------------------ fail-before, on copies only
def _damaged(edit) -> tuple[dict, dict[str, str]]:
    doc = load_map()
    sources = real_sources(doc)
    path = doc["connected_mission"].partition("::")[0]
    sources[path] = edit(sources[path])
    return doc, sources


def test_fails_when_a_w_key_is_no_longer_written():
    doc, sources = _damaged(lambda s: s.replace('s11["W4"] =', 'w4_unexported =', 1))
    assert any("'section11.W4' is not written" in p for p in problems(doc, sources))


def test_fails_when_a_step_key_is_no_longer_written():
    doc, sources = _damaged(lambda s: s.replace("steps[9] =", "step_nine =", 1))
    assert any("'9' is not written" in p for p in problems(doc, sources))


def test_fails_when_section11_is_not_exported_in_the_step_map():
    doc, sources = _damaged(lambda s: s.replace('"section11": s11', '"section_11": s11', 1))
    assert any("section11.W" in p for p in problems(doc, sources))


def test_fails_when_the_connected_test_is_renamed():
    doc, sources = _damaged(lambda s: s.replace("def test_one_mission_crosses_all_fifteen_steps(",
                                                "def test_renamed(", 1))
    assert sum("no function 'test_one_mission_crosses_all_fifteen_steps'" in p
               for p in problems(doc, sources)) == 12


def test_fails_when_the_test_records_a_new_gap_the_map_does_not_carry():
    doc, sources = _damaged(lambda s: s.replace('"W5": "the trace is', '"W5": "NEW LIMIT; the trace is', 1))
    assert any("10: gap omits the test's own recorded gap for section11.W5" in p for p in problems(doc, sources))


def test_fails_on_wording_count_status_and_shown_with_open_work():
    doc = load_map()
    sources = real_sources(doc)
    rows = doc["behaviours"]
    rows[6]["founder_wording"] = rows[6]["founder_wording"].replace(", and unavailable dependencies", "")
    rows[0]["status"] = "done"
    rows[9]["open_work"] = "someone, someday"
    rows[2]["gap"] = "methods are not shown"
    rows[4].update(status="partial", open_work="")                       # whatever its real status is
    found = problems(doc, sources)
    assert any(p.startswith("7: wording differs") for p in found)
    assert any(p.startswith("1: status 'done'") for p in found)
    assert any(p.startswith("10: shown yet names open work") for p in found)
    assert any(p.startswith("3: shown yet its gap says") for p in found)
    assert any(p.startswith("5: partial needs both gap and open_work") for p in found)
    doc["behaviours"] = rows[:11]
    assert any("not exactly 1-12" in p for p in problems(doc, sources))


# What each section XXV row must fail on: the thing it cites is gone, is no longer run, or asserts something else
CONNECTED_DAMAGE = {
    "a helper is renamed": (lambda s: s.replace("check_stale_command", "check_late_command"),
                            "XXV.13: gone, or no longer run: 'check_stale_command'"),
    "a helper is no longer run": (lambda s: s.replace('**check_stale_command(home, MID, "5-stale-detach.json")}', "}"),
                                  "XXV.13: gone, or no longer run: 'check_stale_command'"),
    "a helper behind another helper is no longer run": (lambda s: s.replace("return arm_facts(home, mid)", "return {}")
                                                        .replace("arm_facts(home, later_id)", "{}"),
                                                        "XXV.18: gone, or no longer run: 'arm_facts'"),
    "an assertion is removed": (lambda s: s.replace("    assert spent <= budget, (spent, budget)\n", ""),
                                "XXV.1: gone, or no longer run: 'assert spent <= budget'"),
    "an assertion is loosened": (lambda s: s.replace("assert spent <= budget,", "assert spent <= 2 * budget,"),
                                 "XXV.1: gone, or no longer run: 'assert spent <= budget'"),
    "a step-map key is dropped": (lambda s: s.replace('s11["W8"] =', "w8_unexported =", 1),
                                  "XXV.18: step-map key 'section11.W8' is not written"),
    "the test records a new limit": (lambda s: s.replace('"W1c": "one kind', '"W1c": "NEW LIMIT; one kind', 1),
                                     "XXV.13: neither it nor a row it leans on carries the test's recorded gap"),
}


@pytest.mark.parametrize("name", CONNECTED_DAMAGE)
def test_section25_fails_when(name):
    edit, why = CONNECTED_DAMAGE[name]
    doc, sources = _damaged(edit)
    assert sources != real_sources(doc) and any(p.startswith(why) for p in connected_problems(doc, sources)), name


def test_section25_fails_when_a_cited_unit_test_disappears_and_on_wording_count_and_missing_limits():
    doc = load_map()
    sources = real_sources(doc)
    path = "tests/unit/test_greg_retry_meets_outage.py"
    sources[path] = sources[path].replace("def test_if_they_ever_meet", "def test_when_they_meet")
    part, rows = doc["section25"], doc["section25"]["behaviours"]
    rows[8]["founder_wording"] = rows[8]["founder_wording"].replace("in a bounded environment", "")
    rows[3]["not_shown"] = " "
    rows[2]["open_work"] = None                                          # partial, and nothing named as missing
    rows[4]["section11"] = []                                            # its limit is written only in that row
    part["behaviours"], part["vepmc"] = rows[:17], 1
    found = connected_problems(doc, sources)
    for want in ("XXV.12: gone, or no longer run: 'tests/unit/", "XXV.9: wording differs",
                 "XXV.4: does not say what is not shown", "XXV.3: a shown row names no open work",
                 "XXV.5: neither it nor a row it leans on", "connected behaviours are", "section25 must carry"):
        assert any(p.startswith(want) for p in found), (want, found)
