"""Capability Genesis against a contract that did not exist before the run, on a real Body process (acceptance C.G2).

Every earlier Genesis test builds against a contract written in the test source, so a memorised answer would pass.
Here each run draws new parameters. The founder-signed mission carries a description that states them, visible
examples, and held-out vectors computed by ``reference`` in this process. The Body is ``python -m greg run --builder
claude-code``; the builder is an executable named ``claude`` on its PATH, started through ``ClaudeCodeBuilder`` as the
real CLI is.

What the builder received is read back from the builder itself (tests/fixtures/genesis_scripted_cli.py): argv, stdin,
environment, working directory and, on a body with confined egress, a search of what it could read.

Honest tier: the scripted builder is a parser written for this task family. It proves this harness and the refusal of
answers that ignore the description; it is not creation by a model. ``test_a_live_builder_...`` is that run. It skips,
with the reason, unless GREG_LIVE_GENESIS_BUILDER enables it, and nothing here enables it. The keys are per-test keys;
only the live paid run takes the founder's own key.

Live run (never by CI):
  GREG_LIVE_GENESIS_BUILDER=claude-code GREG_LIVE_FOUNDER_KEY=<pem> GREG_LIVE_BUILD_BUDGET_USD=0.40
      (GREG_FOUNDER_PASSPHRASE when the key has one; the CLI on PATH and logged in)
  GREG_LIVE_GENESIS_BUILDER=ollama GREG_LIVE_OLLAMA_MODEL=<installed local model>   (no paid route is configured)
  GREG_LIVE_RECORD=<file> keeps the created source and its ledger facts.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from types import SimpleNamespace
import zlib

from cryptography.exceptions import InvalidSignature
import pytest

from greg import builders
from greg.body import Body, init_body, observe
from greg.founder import generate_founder_key, load_founder_key, signing_bytes
from greg.worker_isolation import WorkerIsolationError, _backend
from tests.fixtures.genesis_scripted_cli import search
from tests.greg_fixtures import drop, mission, signed

ROOT = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.usefixtures("signed_checkout")      # its bodies are real processes (conftest.py)
CLI = ROOT / "tests" / "fixtures" / "genesis_scripted_cli.py"
LIVE = "test_a_live_builder_creates_the_capability_from_a_run_time_contract"
LIVE_CAP_USD = 0.40
MISSION = "m:runtime-contract"


# -- the contract, drawn at run time ------------------------------------------------------

def reference(task: dict, text: str) -> int:
    """The oracle. It exists only here: no mission, prompt, workspace or environment carries it."""
    values = [int(number) * task["multiply"] + task["add"]
              for word, number in re.findall(r"(?m)^([a-z][a-z0-9]*) ([0-9]+)$", text) if word[0] == task["letter"]]
    return (sum(values) if task["combine"] == "total" else max(values)) % task["modulus"] if values else 0


def generate(rng: random.Random) -> SimpleNamespace:
    """One fresh task: its parameters, the signed contract, and a document the mission needs the function for.

    The visible examples never reach the modulus, so an answer with another modulus passes them all."""
    task = {"letter": rng.choice("abcdefghijklmnopqrstuvwxy"), "multiply": rng.randint(3, 19), "add": rng.randint(1, 29),
            "combine": rng.choice(["total", "largest"]), "modulus": rng.randint(307, 997)}
    other = rng.choice([c for c in "abcdefghijklmnopqrstuvwxy" if c != task["letter"]])

    def hidden(letter):         # a word no prompt can hold by chance: what the leak search looks for
        return f"{letter}zq{rng.getrandbits(48):012x}"

    def big():
        return rng.randint(10_000, 999_999)

    def noisy():
        word = hidden(task["letter"])
        lines = [f"{word} {big()}", f"{hidden(other)} {big()}", f"{word}  {big()}", f"{word.upper()} {big()}",
                 f"{word} -{big()}", f"{word} {big()} left", f" {word} {big()}", word, "",
                 f"{hidden(task['letter'])} {big()}"]
        rng.shuffle(lines)
        return "\n".join(lines)

    visible = [f"{task['letter']}a {rng.randint(1, 5)}\n{other}b {rng.randint(1, 5)}",
               f"{task['letter']}c {rng.randint(1, 5)}\n{task['letter']}d {rng.randint(1, 5)}\nnot an entry"]
    while True:                 # the held-out set must tell the neighbouring modulus and an empty answer apart
        held = [noisy(), noisy(), f"{hidden(task['letter'])} {big()}", f"{hidden(other)} {big()}\n{hidden(other)}", ""]
        near = {**task, "modulus": task["modulus"] + 2}
        if any(reference(task, t) not in (0, reference(near, t)) for t in held):
            break
    document = noisy()
    vectors = [[{"input_text": t, "expected": reference(task, t)} for t in texts] for texts in (visible, held)]
    contract = {
        "function": f"report.digest_{rng.getrandbits(32):08x}",
        "description": "Each line of the text is an entry when it is exactly a word, one space and a whole number: the "
                       "word is a lowercase letter followed by lowercase letters or digits, the number is digits only. "
                       f"Ignore every other line. For each entry whose word starts with '{task['letter']}', compute its "
                       f"number times {task['multiply']}, plus {task['add']}. Take the {task['combine']} of the computed "
                       f"values and return it modulo {task['modulus']}. Return 0 when no entry qualifies.",
        "returns": "an integer", "output_field": "digest", "examples": vectors[0], "held_out": vectors[1]}
    return SimpleNamespace(task=task, contract=contract, document=document, expected=reference(task, document))


def fresh() -> SimpleNamespace:
    return generate(random.Random(secrets.randbits(128)))


# -- the body and its process -------------------------------------------------------------

def prepare(tmp: Path, case, *, budget: float, key_path: Path | None = None, passphrase: bytes | None = None,
            confined: bool = False, local_model: str | None = None) -> SimpleNamespace:
    """A body whose inbox holds the signed mission that needs the function. ``budget`` is its build budget; with none,
    the mission still has money for actions. ``key_path``: an existing founder key."""
    home, data = tmp / "body", tmp / "data"
    data.mkdir()
    config = init_body(home, read_roots=[str(data)], confined_egress=confined, local_model=local_model)
    if key_path is None:
        key_path = tmp / "founder.pem"
        generate_founder_key(key_path, passphrase)
    key = load_founder_key(key_path, passphrase)
    with Body(home) as body:
        body.enroll_founder(key.public_key().public_bytes_raw().hex())
    report = data / "report.txt"
    report.write_text(case.document)
    function = case.contract["function"]
    check = {"check_id": "digest-known", "description": "the report's digest is known",
             "sensor": {"function": function, "params": {"path": str(report)}, "target": "fs:report.txt"},
             "predicate": {"op": "equals", "field": "digest", "value": case.expected}}
    spec = mission(MISSION, checks=[check], strategies=[], ceiling="read_only", budget=budget or 0.25,
                   capabilities=["fs.read", f"built.{function}.*"], auto_attach=True)
    spec["capability_specs"] = [{**case.contract, "build_budget_usd": budget}]
    envelope = signed(key, config["body_id"], "MISSION", spec)
    drop(home, envelope)
    return SimpleNamespace(tmp=tmp, home=home, data=data, key=key, key_path=key_path, envelope=envelope)


def install_cli(tmp: Path) -> Path:
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(f"#!{sys.executable}\n" + CLI.read_text())
    (bin_dir / "claude").chmod(0o755)
    return bin_dir


def scripted_env(tmp: Path, bin_dir: Path, **extra: str) -> dict:
    """The whole environment of a scripted run, so every value the builder reports is one named here."""
    (tmp / "home").mkdir(exist_ok=True)
    return {"PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp / "home"), "PYTHONPATH": str(ROOT),
            "LANG": "C.UTF-8", **extra}


def start(home: Path, builder: str, env: dict) -> subprocess.Popen:
    with (home.parent / "body.log").open("a") as log:
        return subprocess.Popen([sys.executable, "-m", "greg", "--home", str(home), "run", "--tick-seconds", "0.1",
                                 "--builder", builder], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)


def stop(body: subprocess.Popen) -> None:
    body.send_signal(signal.SIGTERM)
    try:
        body.wait(timeout=30)
    except subprocess.TimeoutExpired:
        body.kill()
        body.wait(timeout=10)


def events(home: Path, prefix: str) -> list[dict]:
    with observe(home, actor="spiffe://uniimente.internal/greg/runtime-contract-test") as journal:
        return [e.payload for e in journal.replay(prefix)]


def wait_for(body: subprocess.Popen, home: Path, predicate, what: str, timeout: float = 120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            value = predicate()
        except (FileNotFoundError, json.JSONDecodeError, ValueError, KeyError):
            value = None
        if value:
            return value
        assert body.poll() is None, f"the Body exited: {(home.parent / 'body.log').read_text()[-1500:]}"
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {what}: {events(home, 'genesis.')}")


def escalated(home: Path) -> bool:
    return any(r["route"] == "founder" for r in events(home, "genesis.route"))


def more_ticks(body: subprocess.Popen, home: Path, count: int = 5) -> None:
    seen = set()

    def advanced():
        seen.add(json.loads((home / "heartbeat.json").read_text())["at"])
        return len(seen) > count
    wait_for(body, home, advanced, f"{count} more ticks")


def sources(home: Path) -> list[str]:
    """The source of each build, in order, from the body's content-addressed store."""
    return [(home / "capabilities" / "built" / f"{b['source_sha256']}.py").read_text()
            for b in events(home, "genesis.built")]


def received(source: str) -> dict:
    return json.loads(zlib.decompress(base64.b64decode(re.match(r"# received (\S+)\n", source).group(1))))


# -- what must hold ------------------------------------------------------------------------

def assert_created(home: Path, case, builder: str) -> str:
    """The one capability was built by ``builder``, passed the held-out vectors, was attached under the mission's
    signed auto_attach, and the original mission closed on it, VERIFIED. Returns its source."""
    function = case.contract["function"]
    built, verified = events(home, "genesis.built"), events(home, "genesis.verified")
    assert built and all(b["builder"].startswith(builder) for b in built), built
    # The first prompt is exactly the public part of the contract: any other content would change its digest.
    public = {k: case.contract[k] for k in ("function", "description", "returns", "examples")}
    prompt = builders.build_prompt(public)
    assert built[0]["prompt_sha256"] == "sha256:" + hashlib.sha256(prompt.encode()).hexdigest()
    assert verified[-1]["passed"] is True
    assert verified[-1]["report"]["cases"] == len(case.contract["examples"]) + len(case.contract["held_out"])
    source = sources(home)[-1]
    # Judged again here, by the reference, on vectors this run never showed anyone.
    unseen = [f"{fresh().document}\n{case.task['letter']}{word} {10_000 + secrets.randbelow(900_000)}\n"
              for word in ("x", "y7", "")]
    path = home.parent / "candidate.py"
    path.write_text(source)
    ok, report = builders.verify(path, [{"input_text": t, "expected": reference(case.task, t)} for t in unseen])
    assert ok, report
    capability = f"built.{function}.{built[-1]['source_sha256'][:12]}"
    attached = [s for s in events(home, "capability.state") if s["state"] == "ATTACHED"]
    assert [s["capability_id"] for s in attached] == [capability], attached
    assert [d["capability_id"] for d in events(home, "deficit.resolved")] == [capability]
    assert not [d for d in events(home, "decision.requested")], "attached under the signed auto_attach, not an ask"
    assert [a["mission_id"] for a in events(home, "mission.achieved")] == [MISSION]
    assert [a["verdict"] for a in events(home, "mission.appraised")] == ["VERIFIED"]
    return source


def assert_nothing_held_out(got: dict, case) -> None:
    """No held-out vector is in anything the builder was given: each but the empty one carries a word of a shape
    nothing else has, so a whole vector, a part of one or a re-encoded list of them shows."""
    assert all(re.search("zq[0-9a-f]{12}", v["input_text"]) for v in case.contract["held_out"] if v["input_text"])
    assert case.contract["description"] in got["stdin"]
    for channel in ("argv", "stdin", "env", "cwd_files"):
        text = json.dumps(got[channel])
        assert "held_out" not in text and not re.search("zq[0-9a-f]{12}", text, re.I), channel
    assert '""' not in got["stdin"]                 # the empty one


def confinement() -> str | None:
    """Why this host cannot confine a builder, or None when it can."""
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        return f"no bubblewrap network namespace on this host: {exc}"
    return None


# -- tests ---------------------------------------------------------------------------------

def test_every_generated_contract_is_new_and_its_held_out_vectors_can_refuse_a_wrong_answer():
    cases = [generate(random.Random(seed)) for seed in range(200)]
    assert len({c.contract["description"] for c in cases}) == len(cases)
    for c in cases:
        near = {**c.task, "modulus": c.task["modulus"] + 2}
        assert all(reference(near, v["input_text"]) == v["expected"] > 0 for v in c.contract["examples"])
        assert any(reference(near, v["input_text"]) != v["expected"] for v in c.contract["held_out"])
        assert any(v["expected"] for v in c.contract["held_out"])
        assert not any(re.search("zq[0-9a-f]{12}", v["input_text"]) for v in c.contract["examples"])


@pytest.mark.parametrize("confined", [False, True], ids=["plain", "confined-egress"])
def test_a_body_process_forms_the_capability_from_a_contract_drawn_at_run_time(tmp_path, confined):
    if confined and (why := confinement()):
        pytest.skip(why)
    case = fresh()
    case_dir = prepare(tmp_path, case, budget=0.25, confined=confined)
    private = [str(p) for p in (case_dir.home, case_dir.data, case_dir.key_path)]
    # The search itself works: from outside, the signed mission and the document are found.
    assert all(search([p])[p] for p in private[:2])
    env = scripted_env(tmp_path, install_cli(tmp_path), CG2_MODE="parse",
                       **({"CG2_PROBE": json.dumps(private)} if confined else {}))
    body = start(case_dir.home, "claude-code", env)
    try:
        wait_for(body, case_dir.home, lambda: events(case_dir.home, "mission.appraised") or escalated(case_dir.home),
                 "the original mission's appraisal")
    finally:
        stop(body)
    source = assert_created(case_dir.home, case, "claude-code")
    got = received(source)
    assert_nothing_held_out(got, case)
    argv = got["argv"]
    assert argv[argv.index("--tools") + 1] == "" and argv[argv.index("--max-budget-usd") + 1] == "0.25"
    assert got["cwd_files"] == []                   # an empty scratch directory
    if confined:
        assert got["visible"] == [] and set(got["held_out_found"]) >= {*private, "/proc"}
        assert not any(got["held_out_found"].values()), got["held_out_found"]


@pytest.mark.parametrize("mode", ["hard-code-examples", "other-modulus", "memorised"])
def test_an_answer_that_ignores_the_contract_is_refused_on_held_out_vectors_and_the_mission_stays_open(tmp_path, mode):
    case, earlier = fresh(), fresh()
    while any(reference(earlier.task, v["input_text"]) == v["expected"] > 0 for v in case.contract["held_out"]):
        earlier = fresh()
    case_dir = prepare(tmp_path, case, budget=0.25)
    memorised = [earlier.task[k] for k in ("letter", "multiply", "add", "combine", "modulus")]
    body = start(case_dir.home, "claude-code", scripted_env(tmp_path, install_cli(tmp_path), CG2_MODE=mode,
                                                            CG2_MEMORISED=json.dumps(memorised)))
    try:
        wait_for(body, case_dir.home, lambda: escalated(case_dir.home) or events(case_dir.home, "mission.achieved"),
                 "the refusal of both attempts")
        more_ticks(body, case_dir.home)
    finally:
        stop(body)
    verified = events(case_dir.home, "genesis.verified")
    assert verified and not any(v["passed"] for v in verified)
    for report in (v["report"] for v in verified):
        assert report["screen"] == []
        shown = len(report["public"]["failures"])
        assert report["failed_cases"] > shown, "refused by held-out vectors, not only by the visible ones"
        if mode != "memorised":
            assert shown == 0, "the visible examples alone would have accepted it"
    assert not events(case_dir.home, "capability.registered") and not events(case_dir.home, "mission.achieved")
    assert not [s for s in events(case_dir.home, "capability.state") if s["capability_id"].startswith("built.")]
    prompts = [received(s) for s in sources(case_dir.home)]
    assert len(prompts) == len(events(case_dir.home, "genesis.build_started")) == 2
    assert "Your previous candidate failed" in prompts[1]["stdin"]
    for got in prompts:                             # the refusal's feedback names no held-out vector either
        assert_nothing_held_out(got, case)
    if mode != "memorised":                         # nor an expected value: with no visible failure it has no figure
        added = set(prompts[1]["stdin"].splitlines()) - set(prompts[0]["stdin"].splitlines())
        assert added and not any(re.search(r"\d", line) for line in added), added


def test_without_a_signed_build_budget_the_body_never_starts_the_builder(tmp_path):
    case_dir = prepare(tmp_path, fresh(), budget=0.0)
    bin_dir = install_cli(tmp_path)
    body = start(case_dir.home, "claude-code", scripted_env(tmp_path, bin_dir))
    try:
        wait_for(body, case_dir.home, lambda: escalated(case_dir.home), "the escalation to the founder")
        more_ticks(body, case_dir.home)
    finally:
        stop(body)
    assert not (bin_dir / "calls").exists() and not events(case_dir.home, "genesis.build_started")
    assert any("no founder-signed build budget" in r["result"] for r in events(case_dir.home, "genesis.route"))
    assert not events(case_dir.home, "mission.achieved")


# -- the live builder: only on explicit request ---------------------------------------------

class LiveUnavailable(Exception):
    """The live run was not asked for, or its builder is not here: a skip, with this reason."""


class LiveRefused(Exception):
    """The live run was asked for but may not spend: a failure, never a skip or a pass."""


def live_plan(env) -> SimpleNamespace:
    """What the environment asks for. Reads only: it starts no builder and sends no prompt."""
    chosen = env.get("GREG_LIVE_GENESIS_BUILDER", "")
    if not chosen:
        raise LiveUnavailable("NOT RUN: GREG_LIVE_GENESIS_BUILDER is not set, so no live builder was asked for")
    if chosen == "ollama":
        model = env.get("GREG_LIVE_OLLAMA_MODEL", "")
        if not model:
            raise LiveUnavailable("NOT RUN: GREG_LIVE_OLLAMA_MODEL names no local model")
        connection = http.client.HTTPConnection("127.0.0.1", 11434, timeout=5)
        try:
            connection.request("GET", "/api/tags")
            names = [m.get("name") for m in json.loads(connection.getresponse().read()).get("models", [])]
        except (OSError, http.client.HTTPException, ValueError) as exc:
            raise LiveUnavailable(f"NOT RUN: no Ollama server on 127.0.0.1:11434 ({type(exc).__name__})") from None
        finally:
            connection.close()
        if model not in names:
            raise LiveUnavailable(f"NOT RUN: Ollama has no model {model!r} installed")
        # The local route is free; Genesis still calls no builder without a signed budget, so a cent is signed.
        return SimpleNamespace(flag="models", identity=f"model:ollama:{model}", paid=False, budget=0.01, key=None,
                               local_model=model)
    if chosen != "claude-code":
        raise LiveRefused(f"GREG_LIVE_GENESIS_BUILDER={chosen!r} is neither claude-code nor ollama")
    if not env.get("GREG_LIVE_FOUNDER_KEY"):
        raise LiveRefused("a paid builder needs GREG_LIVE_FOUNDER_KEY: the founder signs the mission's build budget")
    try:
        budget = float(env.get("GREG_LIVE_BUILD_BUDGET_USD", ""))
    except ValueError:
        budget = math.nan
    if not 0 < budget <= LIVE_CAP_USD:
        raise LiveRefused(f"a paid builder needs GREG_LIVE_BUILD_BUDGET_USD above 0 and at most {LIVE_CAP_USD}")
    if not shutil.which("claude", path=env.get("PATH")):
        raise LiveUnavailable("NOT RUN: the claude CLI is not on PATH")
    login = Path(env.get("HOME", "/nonexistent")) / ".claude" / ".credentials.json"
    if not (env.get("ANTHROPIC_API_KEY") or env.get("CLAUDE_CODE_OAUTH_TOKEN") or login.is_file()):
        raise LiveUnavailable("NOT RUN: the claude CLI has no login or key here")
    return SimpleNamespace(flag="claude-code", identity="claude-code", paid=True, budget=budget,
                           key=Path(env["GREG_LIVE_FOUNDER_KEY"]), local_model=None)


def require_signed_budget(envelope: dict, founder_public) -> float:
    """The build budget the founder's own key signed into this mission, or LiveRefused."""
    try:
        founder_public.verify(bytes.fromhex(envelope["signature"]), signing_bytes(envelope))
    except (InvalidSignature, ValueError) as exc:
        raise LiveRefused("the mission is not signed by the founder's key") from exc
    specs = envelope["body"].get("capability_specs", []) if envelope["kind"] == "MISSION" else []
    budget = sum(s.get("build_budget_usd", 0) for s in specs)
    if not 0 < budget <= LIVE_CAP_USD:
        raise LiveRefused(f"the mission signs a build budget of ${budget}, not above 0 and at most ${LIVE_CAP_USD}")
    return budget


def test_a_paid_builder_is_refused_without_a_budget_the_founder_signed(tmp_path):
    asked = {"GREG_LIVE_GENESIS_BUILDER": "claude-code", "PATH": str(install_cli(tmp_path)), "HOME": str(tmp_path)}
    budgeted = {**asked, "GREG_LIVE_FOUNDER_KEY": "key.pem", "GREG_LIVE_BUILD_BUDGET_USD": "0.40"}
    for env in (asked, *({**budgeted, "GREG_LIVE_BUILD_BUDGET_USD": b} for b in ("", "0", "-1", "nan", "inf", "0.41")),
                {k: v for k, v in budgeted.items() if k != "GREG_LIVE_FOUNDER_KEY"}):
        with pytest.raises(LiveRefused):
            live_plan(env)
    with pytest.raises(LiveUnavailable, match="no login"):
        live_plan(budgeted)
    assert live_plan({**budgeted, "ANTHROPIC_API_KEY": "fixture"}).budget == 0.40

    case_dir = prepare(tmp_path, fresh(), budget=0.40)
    public = case_dir.key.public_key()
    assert require_signed_budget(case_dir.envelope, public) == 0.40
    raised = json.loads(json.dumps(case_dir.envelope))
    raised["body"]["capability_specs"][0]["build_budget_usd"] = 0.39      # changed after signing
    stranger = load_founder_key(_key(tmp_path / "stranger.pem"), None).public_key()
    (tmp_path / "zero").mkdir()
    unbudgeted = prepare(tmp_path / "zero", fresh(), budget=0.0)
    for envelope, key in ((raised, public), (case_dir.envelope, stranger),
                          (unbudgeted.envelope, unbudgeted.key.public_key())):
        with pytest.raises(LiveRefused):
            require_signed_budget(envelope, key)
    assert not (tmp_path / "bin" / "calls").exists()


def _key(path: Path) -> Path:
    generate_founder_key(path, None)
    return path


@pytest.mark.parametrize("asked, outcome, reason", [
    ({}, "skipped", "GREG_LIVE_GENESIS_BUILDER is not set"),
    ({"GREG_LIVE_GENESIS_BUILDER": "ollama"}, "skipped", "GREG_LIVE_OLLAMA_MODEL names no local model"),
    ({"GREG_LIVE_GENESIS_BUILDER": "claude-code"}, "failed", "a paid builder needs GREG_LIVE_FOUNDER_KEY")],
    ids=["not-asked", "no-model", "no-signed-budget"])
def test_a_live_run_that_did_not_happen_is_recorded_as_such_never_as_a_pass(tmp_path, asked, outcome, reason):
    """The acceptance recorder's own view of the live test, in a fresh pytest: no outcome here is ``passed``."""
    node, target = f"tests/integration/{Path(__file__).name}::{LIVE}", tmp_path / "outcomes.json"
    bin_dir = install_cli(tmp_path)
    ran = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "acceptance._plugin",
                          f"--basetemp={tmp_path / 'inner'}", node], cwd=ROOT, capture_output=True, text=True, timeout=120,
                         env=scripted_env(tmp_path, bin_dir, ACCEPTANCE_OUTCOMES=str(target), **asked))
    [(name, record)] = json.loads(target.read_text()).items()
    assert name == node and record["outcome"] == outcome, ran.stdout[-1500:]
    assert reason in record["reason"] + ran.stdout
    assert "passed" not in ran.stdout.splitlines()[-1] and not (bin_dir / "calls").exists()


def test_a_live_builder_creates_the_capability_from_a_run_time_contract(tmp_path):
    """C.G2's live creation. The contract is drawn here, so neither the test tree nor the model can hold its answer."""
    try:
        plan = live_plan(os.environ)
    except LiveUnavailable as exc:
        pytest.skip(str(exc))
    case = fresh()
    phrase = os.environ.get("GREG_FOUNDER_PASSPHRASE")
    case_dir = prepare(tmp_path, case, budget=plan.budget, key_path=plan.key, local_model=plan.local_model,
                       passphrase=phrase.encode() if phrase and plan.key else None,
                       confined=plan.paid and confinement() is None)
    if plan.paid:
        require_signed_budget(case_dir.envelope, case_dir.key.public_key())
    env = {k: v for k, v in os.environ.items() if k != "GREG_FOUNDER_PASSPHRASE" and not k.startswith("GREG_LIVE_")}
    body = start(case_dir.home, plan.flag, {**env, "PYTHONPATH": str(ROOT)})
    try:
        wait_for(body, case_dir.home, lambda: events(case_dir.home, "mission.appraised") or escalated(case_dir.home),
                 "the live build's outcome", timeout=900)
    finally:
        stop(body)
        if os.environ.get("GREG_LIVE_RECORD"):      # kept whatever the outcome: a paid failure is evidence too
            Path(os.environ["GREG_LIVE_RECORD"]).write_text(json.dumps({
                "contract": case.contract, "source": sources(case_dir.home), "confined": plan.paid and not confinement(),
                **{kind: events(case_dir.home, kind) for kind in ("genesis.", "capability.state", "mission.achieved",
                                                                  "mission.appraised")}}, indent=1, default=str))
    source = assert_created(case_dir.home, case, plan.identity)
    assert sum(b.get("cost_usd") or 0 for b in events(case_dir.home, "genesis.built")) <= plan.budget
    held = [p for top in ("tests", "greg") for p in (ROOT / top).rglob("*.py")
            if source.strip() in p.read_text(encoding="utf-8", errors="replace")]
    assert held == [], "the source was already in the tree"
