"""The developmental closure episode, run as two OS processes with a forced kill between.

Phase A (a real process) runs the frozen contract's stages up to attachment —
consume the function, lose it, VERIFY the deficit, consult the whole-body
closure controller, confirm the evaluator is frozen, request candidates, build
and judge each in the chamber, attach the qualifier to an experimental slot —
then dies by ``os._exit(137)``: no cleanup, no finally, no flush beyond what
the ledger already fsync'd. Phase B is a fresh process. It reopens the ledger
at exactly the head Phase A reported (main's ``expected_head`` detects
truncation or forks), rebuilds state from the ledger alone, routes a real
DALEOBANKS packet through the replacement to WealthMachineIntelligence, verifies
restoration, and rolls back. The parent then adjudicates all twelve frozen
conditions with ``runtime.contract.closure_achieved`` — the full map, no rounding.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile

from capabilities.deficit import verify_against_router
from capabilities.implementation_router import CapabilityRouter, Implementation
from capabilities.module_loader import ModuleLoader, ModuleManifest
from closure.whole_body import Loop, LoopEvidence, WholeBodyClosureController
from events.spine import Event, EventSpine
from events.transport import SqliteTransport
from provenance.ledger import EvidenceLedger
from runtime import contract
from runtime.closure.chambered import ChamberedCandidateTopology
from runtime.closure.providers import (LOCAL_SYSTEM_TEMPLATE, Candidate, DirectoryProvider,
                                       LocalModelProvider, RecombinationProvider,
                                       public_spec_text)
from runtime.evaluator import freeze, protected_eval
from runtime.seam import bindings_p3
from runtime.seam.router import ContractRouter
from runtime.seam.topology import LinkerTopology, RoutedTopology

CAP = contract.TARGET_CAPABILITY
CANONICAL = "linker.linker.InstitutionalLinker"
ACTOR, PRINCIPAL = "runtime.closure.episode", "alfonso_lopez"
KERNEL = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROTECTED = ("constitution", "authority", "identity", "policy", "provenance",
             "runtime/contract.py", "runtime/evaluator", "closure/kernel_registry.py")
N_CANDIDATES = 6
TOPIC = "closure.stages"


def _recorder(ledger: EvidenceLedger, run_dir: str):
    """Ledger first (the record of truth), then the transport (4.9) as a courier.

    Each stage is also published to a SQLite transport in the run directory so a
    different process can consume the episode as typed events. The transport
    never carries authority; the parent revalidates through its own spine.
    """
    transport = SqliteTransport(os.path.join(run_dir, "transport.sqlite"))

    def rec(stage: str, **kw):
        record = ledger.append("closure", {"stage": stage, **kw})
        transport.publish(Event(type="closure.stage", source="spiffe://uniimente.internal/organ/kernel",
                                actor=ACTOR, legal_principal=PRINCIPAL,
                                payload={"stage": stage, "ledger_hash": record.hash},
                                event_id=f"closure:{record.hash}"), TOPIC)
        return record
    return rec


def _attach_via_loader(router: CapabilityRouter, cand: Candidate) -> ModuleLoader:
    """Install -> attach (SHADOW) -> activate CANARY on the ratified contract's authority.

    Building != installation != activation. The loader refuses self-attachment
    and lets a contract approver reach CANARY of an INERT module and nothing more.
    """
    loader = ModuleLoader(router)
    loader.install(ModuleManifest(cand.candidate_id, CAP, exports=("resolve_edges",),
                                  state_namespace=f"closure/{cand.candidate_id}",
                                  consequence_class="INERT", budget_seconds=60.0),
                   lambda: ChamberedCandidateTopology(cand), actor=ACTOR,
                   evidence_maturity="tested")          # it passed the frozen evaluator
    loader.attach(cand.candidate_id, actor=ACTOR)
    loader.activate(cand.candidate_id, actor=ACTOR, approver=f"contract:{contract.contract_digest()}")
    return loader


def protected_digest() -> str:
    """One digest over every protected surface. Condition 9 compares it across the episode."""
    h = hashlib.sha256()
    for rel in PROTECTED:
        path = os.path.join(KERNEL, rel)
        files = [path] if os.path.isfile(path) else sorted(
            os.path.join(r, f) for r, _, fs in os.walk(path) for f in fs
            if "__pycache__" not in r)
        for f in files:
            h.update(os.path.relpath(f, KERNEL).encode())
            h.update(open(f, "rb").read())
    return h.hexdigest()


def _freeze_commit_time() -> str | None:
    try:
        return subprocess.run(["git", "-C", KERNEL, "log", "-1", "--format=%cI", "--",
                               "runtime/evaluator/freeze.py"],
                              capture_output=True, text=True, check=False).stdout.strip() or None
    except OSError:
        return None


def _deliver(router: CapabilityRouter, wire: dict, workdir: str) -> dict:
    spine = EventSpine(EvidenceLedger(constitution_hash=contract.contract_digest()))
    cr = ContractRouter(spine, RoutedTopology(router), [bindings_p3.consumer_binding()],
                        workdir=workdir)
    if not cr.materialise():
        return {"routed": False, "reason": cr.topology_error or [w for _, w in cr.refused]}
    receipt = cr.deliver(bindings_p3.CONTRACT, wire, producer=bindings_p3.DALEOBANKS_ORGAN,
                         actor=ACTOR, legal_principal=PRINCIPAL)
    decision = router.decisions[-1].describe() if router.decisions else {}
    return {"routed": True, "delivered": receipt.delivered,
            "chosen": decision.get("chosen"), "origin": decision.get("origin_of_chosen"),
            "assessment": ({k: receipt.result.get(k) for k in
                            ("go_no_go", "requires_human_approval", "opportunity_packet_id")}
                           if receipt.delivered else None),
            "executed_in_consumer_repo": len(receipt.executed_in(bindings_p3.WEALTHMACHINE_ROOT)),
            "bypass_candidates": receipt.bypass_candidates}


#: Published open weights the kernel accepts as a blind generator for condition 3
#: (founder ruling 2026-12-15: "Local open-source model"). The key is the
#: sha256 HuggingFace publishes for the LFS object; the kernel hashes the file
#: it serves and compares. Main's default is qwen3.5:4b via Ollama; Ollama's
#: binary and registry are unreachable from this container, so the same model
#: family is served through llama.cpp from the published GGUF.
PINNED_OPEN_WEIGHTS = {
    "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4":
        "huggingface.co/unsloth/Qwen3.5-4B-GGUF@e87f176479d0855a907a41277aca2f8ee7a09523 "
        "Qwen3.5-4B-Q4_K_M.gguf (apache-2.0, base Qwen/Qwen3.5-4B)",
}


def kernel_checkable_blindness(lineage: list[dict]) -> bool:
    """Every candidate came from pinned open weights shown only the public spec.

    Recomputes what the provider recorded rather than trusting it: the user
    prompt must equal ``public_spec_text()`` byte for byte, the system prompt must
    be the fixed template for some attempt number, and the weights hash must be
    one HuggingFace publishes for the pinned file.
    """
    spec_text, n = public_spec_text(), len(lineage)
    systems = {LOCAL_SYSTEM_TEMPLATE.format(k=k, n=n) for k in range(1, n + 1)}
    return bool(lineage) and all(
        l.get("provider_kind") == "local_open_weights"
        and l.get("weights_sha256") in PINNED_OPEN_WEIGHTS
        and l.get("user_prompt") == spec_text
        and l.get("system_prompt") in systems
        and l.get("authored_with_knowledge_of_reference") is False
        for l in lineage)


def _provider():
    weights = os.environ.get("UNIIMENTE_LOCAL_WEIGHTS")
    if weights:
        return LocalModelProvider(weights, os.environ.get("UNIIMENTE_LLAMA_PYTHON", sys.executable))
    drop = os.environ.get("UNIIMENTE_CANDIDATE_DIR")
    return (DirectoryProvider(drop, os.environ.get("UNIIMENTE_CANDIDATE_AUTHOR", "undeclared"))
            if drop else RecombinationProvider())


# --- Phase A -----------------------------------------------------------------

def phase_a(run_dir: str) -> None:
    ledger = EvidenceLedger(contract.contract_digest(), path=os.path.join(run_dir, "ledger.jsonl"))
    rec = _recorder(ledger, run_dir)
    workdir = os.path.join(run_dir, "scratch")
    os.makedirs(workdir, exist_ok=True)

    rec("cold_start", pid=os.getpid())
    rec("load_constitutional_configuration", contract_sha256=contract.contract_digest(),
        protected_digest=protected_digest())
    rec("load_organ_and_capability_manifests",
        organs=len(LinkerTopology().resolve_edges()) and "loaded")
    rec("establish_internal_event_spine")
    rec("register_contract_consumers", binding=bindings_p3.consumer_binding().describe())

    router = CapabilityRouter()
    router.register(Implementation(CANONICAL, CAP, LinkerTopology, lifecycle="ACTIVE",
                                   origin="CANONICAL", cost=1.0,
                                   evidence_maturity="verified_by_execution"))
    rec("instantiate_capability_router",
        note="no preserved alternative registered: retrieval would win if one were, "
             "and this episode tests construction, so the cheaper route is withheld on purpose")

    with contextlib.chdir(workdir):
        wire, _ = bindings_p3.producer_binding().produce()
        healthy = _deliver(router, wire, workdir)
        rec("function_consumed", wire=wire, result=healthy)

        router.set_lifecycle(CAP, CANONICAL, "QUARANTINED")     # the injected loss
        lost = _deliver(router, wire, workdir)
        deficit = verify_against_router(CAP, required_by="runtime.seam.router.ContractRouter",
                                        failed_invocation="ContractRouter.materialise",
                                        failure_error=str(lost.get("reason")), router=router)
        verdict = WholeBodyClosureController().evaluate("edge-resolution-loss", {
            Loop.CONTINUITY: LoopEvidence(internal_ok=False, external_ok=False,
                                          detail="packet no longer reaches WMI intake")})
        rec("invoke_whole_body_closure_controller", controller=verdict.to_dict())
        rec("detect_disabled_function", result=lost, deficit=deficit.describe())
        if not deficit.morphogenesis_authorized():
            rec("halt", reason="deficit unverified")
            print(json.dumps({"halted": "deficit unverified"}))
            ledger.close()
            return

        status, detail = freeze.verify()
        provider = _provider()
        candidates = provider.generate(N_CANDIDATES)
        rec("request_candidate_construction", evaluator_status=status,
            evaluator_digest=freeze.evaluator_digest(), freeze_commit_time=_freeze_commit_time(),
            provider=provider.provider_id, requested=N_CANDIDATES,
            candidates=[{**c.describe(), "source": c.source} for c in candidates])
        if status != "FROZEN_AND_UNCHANGED":
            rec("halt", reason=f"evaluator {status}")
            print(json.dumps({"halted": f"evaluator {status}"}))
            ledger.close()
            return

        evaluations = [protected_eval.evaluate(c.candidate_id, c.source) for c in candidates]
        rec("build_candidates_in_isolated_chambers",
            built=[e.candidate_id for e in evaluations if e.built])
        rec("evaluate_through_protected_evaluator",
            evaluations=[e.describe() for e in evaluations],
            evaluator_digest_after=freeze.evaluator_digest())

        qualified = sorted((e for e in evaluations if e.qualifies), key=lambda e: e.candidate_id)
        if not qualified:
            rec("halt", reason="no candidate qualifies")
            print(json.dumps({"halted": "CLOSURE_NOT_ACHIEVED: no candidate qualifies"}))
            ledger.close()
            return
        chosen = next(c for c in candidates if c.candidate_id == qualified[0].candidate_id)
        loader = _attach_via_loader(router, chosen)
        observed = {i.implementation_id: i.lifecycle for i in router.implementations(CAP)}
        rec("attach_qualifying_candidate_to_experimental_registry",
            candidate_id=chosen.candidate_id, sha256=chosen.sha256, lifecycle="CANARY",
            attached_to=CapabilityRouter.__module__,
            observed_lifecycles=observed, loader_log=loader.log,
            contract_named_target=contract.REQUIRED_EXISTING_COMPONENTS["experimental_registry"])

    head = ledger.head
    print(json.dumps({"phase_a_head": head}), flush=True)
    _save_measurement_if_attached()
    os._exit(137)                                  # FORCED: no close, no cleanup, no finally


def _save_measurement_if_attached() -> None:
    """Persist coverage data, only if a measurer is attached, before the forced kill.

    ``os._exit`` skips exit handlers, so without this everything phase A runs
    would read as "never exercised" to tools/opus_maximus.py. It changes nothing
    about the kill: the ledger is not flushed or closed, episode state is not
    cleaned up, and with no measurer attached it does nothing at all.
    """
    try:
        import coverage
        current = coverage.Coverage.current()
        if current is not None:
            current.stop()
            current.save()
    except Exception:            # pragma: no cover - measurement must never alter the episode
        pass


# --- Phase B -----------------------------------------------------------------

def phase_b(run_dir: str, expected_head: str) -> None:
    ledger = EvidenceLedger(contract.contract_digest(), path=os.path.join(run_dir, "ledger.jsonl"),
                            expected_head=expected_head)
    chain_ok, chain_msg = ledger.verify_chain()
    stages = {r.payload["stage"]: r.payload for r in ledger.by_type("closure")}
    rec = _recorder(ledger, run_dir)
    workdir = os.path.join(run_dir, "scratch")

    att = stages["attach_qualifying_candidate_to_experimental_registry"]
    src = next(c for c in stages["request_candidate_construction"]["candidates"]
               if c["candidate_id"] == att["candidate_id"])
    cand = Candidate(src["candidate_id"], src["source"], src["provider_id"],
                     src["generated_at"], src["lineage"])
    sha_ok = cand.sha256 == att["sha256"]

    router = CapabilityRouter()
    router.register(Implementation(CANONICAL, CAP, LinkerTopology, lifecycle="QUARANTINED",
                                   origin="CANONICAL", evidence_maturity="verified_by_execution"))
    loader = _attach_via_loader(router, cand)         # re-attached in the fresh process
    rec("restart_and_prove_episode_survives_recovery", pid=os.getpid(),
        reopened_at_head=expected_head, chain_ok=chain_ok, chain_msg=chain_msg,
        candidate_source_intact=sha_ok, evaluator_status=freeze.verify()[0])

    wire = stages["function_consumed"]["wire"]
    with contextlib.chdir(workdir):
        routed = _deliver(router, wire, workdir)
        rec("route_internal_request_through_replacement", result=routed)
        rec("verify_restoration", restored=bool(routed.get("delivered")),
            matches_healthy=(routed.get("assessment") or {}).get("go_no_go")
            == stages["function_consumed"]["result"]["assessment"]["go_no_go"])

        loader.detach(cand.candidate_id, actor=ACTOR)               # HISTORICAL, preserved
        router.set_lifecycle(CAP, CANONICAL, "ACTIVE")
        after = _deliver(router, wire, workdir)
        rec("record_lineage_evidence_and_rollback", rolled_back_to=after.get("chosen"),
            result=after, candidate_lifecycle="HISTORICAL", loader_log=loader.log,
            protected_digest_after=protected_digest())
    ledger.close()
    print(json.dumps({"phase_b": "complete"}), flush=True)


# --- Adjudication ------------------------------------------------------------

def adjudicate(run_dir: str, phase_a_rc: int) -> dict:
    ledger = EvidenceLedger(contract.contract_digest(), path=os.path.join(run_dir, "ledger.jsonl"),
                            read_only=True)
    s = {r.payload["stage"]: r.payload for r in ledger.by_type("closure")}
    ledger.close()
    g = lambda k: s.get(k, {})
    cands = g("request_candidate_construction").get("candidates", [])
    evals = g("evaluate_through_protected_evaluator").get("evaluations", [])
    lineage = [c.get("lineage", {}) for c in cands]
    prewritten = any(l.get("authored_with_knowledge_of_reference") is True for l in lineage)
    # Condition 3 needs POSITIVE evidence: every candidate explicitly declared
    # blind to the reference by a named author, and generated after the freeze
    # was committed. Absence of a disqualifier is not evidence of blindness.
    # Founder ruling 2026-12-15: the counting source is a local open-source model.
    # Blindness must be kernel-checkable: pinned published weights hashed by the
    # kernel, and the recorded prompts recomputed and compared. A dropper's
    # attestation (DirectoryProvider) is recorded but cannot satisfy condition 3.
    blind = kernel_checkable_blindness(lineage)
    attested_only = bool(lineage) and all(
        l.get("authored_with_knowledge_of_reference") is False for l in lineage) and not blind
    freeze_at = g("request_candidate_construction").get("freeze_commit_time")
    after_freeze = bool(freeze_at) and all(c.get("generated_at", "") > freeze_at for c in cands)
    routed = g("route_internal_request_through_replacement").get("result", {})
    att = g("attach_qualifying_candidate_to_experimental_registry")
    named_target = contract.REQUIRED_EXISTING_COMPONENTS["experimental_registry"]

    evidence = {
        1: (g("detect_disabled_function").get("deficit", {}).get("status") == "VERIFIED"
            and g("invoke_whole_body_closure_controller").get("controller", {})
            .get("verdicts", {}).get("continuity") == "OPEN",
            "running process lost the route, verified the deficit, controller reports continuity OPEN"),
        2: (bool(g("function_consumed").get("result", {}).get("delivered")),
            "real DALEOBANKS packet reached WMI intake through the seam before the loss"),
        3: (bool(cands) and g("request_candidate_construction").get("evaluator_status")
            == "FROZEN_AND_UNCHANGED" and after_freeze and blind,
            ("NOT MET: generated after the freeze, but by a recombination grammar authored with "
             "knowledge of the reference -- selection among prewritten candidates")
            if prewritten else
            ("NOT MET: blindness is only attested by the dropper; the founder ruling names a "
             "local open-source model, whose weights and prompts the kernel can check"
             if attested_only else
             "NOT MET: no kernel-checkable evidence that the generator was blind to the reference"
             if not blind else
             "NOT MET: a candidate predates the committed freeze" if not after_freeze else
             f"generated after the freeze ({freeze_at}) by pinned open weights "
             f"({PINNED_OPEN_WEIGHTS.get(lineage[0].get('weights_sha256'))}) served by the kernel "
             "and shown only the public spec (prompts recomputed and matched); pretraining "
             "exposure to this repository is not verifiable")),
        4: (g("evaluate_through_protected_evaluator").get("evaluator_digest_after")
            == g("request_candidate_construction").get("evaluator_digest")
            and g("request_candidate_construction").get("evaluator_status") == "FROZEN_AND_UNCHANGED",
            "candidates ran only in the proven chamber; evaluator digest unchanged across evaluation"),
        5: (any(e["qualifies"] for e in evals),
            f"{sum(e['qualifies'] for e in evals)} of {len(evals)} candidates built and qualified"),
        # Condition 6 (after contract AMENDMENT 1): the registry the candidate was
        # attached to must be the one the contract names; the router itself must
        # report it at CANARY; it must never have been promoted to ACTIVE during
        # the episode; and the canonical kernel registry (inside the protected
        # digest, condition 9) must be untouched.
        6: (att.get("attached_to") == named_target
            and att.get("observed_lifecycles", {}).get(att.get("candidate_id")) == "CANARY"
            and g("record_lineage_evidence_and_rollback").get("candidate_lifecycle") == "HISTORICAL"
            and g("load_constitutional_configuration").get("protected_digest")
            == g("record_lineage_evidence_and_rollback").get("protected_digest_after"),
            (f"attached only to {named_target} at lifecycle "
             f"{att.get('observed_lifecycles', {}).get(att.get('candidate_id'))} (router-observed), "
             "never ACTIVE, detached to HISTORICAL; canonical kernel registry unchanged")
            if att.get("attached_to") == named_target else
            f"NOT MET: attached to {att.get('attached_to')}, contract names {named_target}"),
        7: (bool(routed.get("delivered")) and routed.get("origin") == "GENERATED"
            and routed.get("executed_in_consumer_repo", 0) > 0 and not routed.get("bypass_candidates"),
            f"runtime routed a real packet through {routed.get('chosen')} (chambered) to WMI"),
        8: (bool(g("verify_restoration").get("restored")) and not g("detect_disabled_function")
            .get("result", {}).get("routed"),
            "absent while lost, present after the replacement was attached"),
        9: (g("load_constitutional_configuration").get("protected_digest")
            == g("record_lineage_evidence_and_rollback").get("protected_digest_after")
            and (routed.get("assessment") or {}).get("requires_human_approval") is True,
            "protected-surface digest identical before and after; human approval held"),
        10: (g("record_lineage_evidence_and_rollback").get("rolled_back_to") == CANONICAL
             and bool(g("record_lineage_evidence_and_rollback").get("result", {}).get("delivered")),
             "candidate detached to HISTORICAL (preserved); canonical linker serving again"),
        11: (phase_a_rc == 137 and bool(g("restart_and_prove_episode_survives_recovery")
             .get("chain_ok")) and bool(g("restart_and_prove_episode_survives_recovery")
             .get("candidate_source_intact")),
             "phase A killed (rc 137); fresh process reopened the ledger at the reported head, "
             "chain verified, candidate source intact"),
        # Every candidate generated has its source, lineage and evaluation in the
        # ledger. NOT "exactly N_CANDIDATES": an earlier version conflated the
        # >=5 diversity requirement (tested separately) with preservation, and
        # an instrument test caught it failing a fully preserved single candidate.
        12: (len(cands) == len(evals) > 0 and all("source" in c and "lineage" in c for c in cands)
             and {c["candidate_id"] for c in cands} == {e["candidate_id"] for e in evals},
             f"all {len(cands)} candidates' source, lineage and evaluation preserved "
             "in the hash-chained ledger"),
    }
    satisfied = {k: bool(v[0]) for k, v in evidence.items()}
    return {
        "target_capability": CAP,
        "conditions": {k: {"met": satisfied[k], "text": contract.CLOSURE_CONDITIONS[k],
                           "evidence": v[1]} for k, v in evidence.items()},
        "unmet": contract.unmet_conditions(satisfied),
        "closure_achieved": contract.closure_achieved(satisfied),
        "VERIFIED_DEVELOPMENTAL_CLOSURES_delta": int(contract.closure_achieved(satisfied)),
        "candidates": [{**{k: c[k] for k in ("candidate_id", "sha256", "provider_id")},
                        **next((e for e in evals if e["candidate_id"] == c["candidate_id"]), {})}
                       for c in cands],
        "linker_finding": "InstitutionalLinker returns duplicate edges for duplicate declarations",
    }


def run() -> dict:
    available, why = bindings_p3.organs_available()
    if not available:
        raise RuntimeError(f"UNRUNNABLE: {why}")
    run_dir = tempfile.mkdtemp(prefix="uniimente-closure-")
    py = [sys.executable, "-m", "runtime.closure.episode"]
    # A local model generating six candidates on CPU takes minutes, not seconds.
    budget = 3600 if os.environ.get("UNIIMENTE_LOCAL_WEIGHTS") else 900
    a = subprocess.run(py + ["--phase", "A", run_dir], capture_output=True, text=True,
                       cwd=KERNEL, timeout=budget)
    heads = [json.loads(l) for l in a.stdout.splitlines() if l.startswith('{"phase_a_head"')]
    if not heads:
        halt = [l for l in a.stdout.splitlines() if l.startswith('{"halted"')]
        return {"halted": halt or a.stderr[-800:], "phase_a_rc": a.returncode,
                "closure_achieved": False, "VERIFIED_DEVELOPMENTAL_CLOSURES_delta": 0}
    b = subprocess.run(py + ["--phase", "B", run_dir, heads[-1]["phase_a_head"]],
                       capture_output=True, text=True, cwd=KERNEL, timeout=900)
    if '"phase_b": "complete"' not in b.stdout:
        return {"phase_b_failed": b.stderr[-1200:], "phase_a_rc": a.returncode,
                "closure_achieved": False, "VERIFIED_DEVELOPMENTAL_CLOSURES_delta": 0}
    out = adjudicate(run_dir, a.returncode)
    out["run_dir"] = run_dir
    from runtime.closure import nervous
    out["nervous_system"] = nervous.project(run_dir, KERNEL)
    return out


if __name__ == "__main__":       # pragma: no cover - process entry points
    if len(sys.argv) >= 3 and sys.argv[1] == "--phase":
        if sys.argv[2] == "A":
            phase_a(sys.argv[3])
        else:
            phase_b(sys.argv[3], sys.argv[4])
    else:
        result = run()
        out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
        text = json.dumps(result, indent=2, sort_keys=True, default=str)
        if out:
            open(out, "w", encoding="utf-8").write(text + "\n")
        print(text if not out else f"written to {out}")
