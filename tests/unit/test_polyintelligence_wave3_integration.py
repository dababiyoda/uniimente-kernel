"""Wave 3 Integration Tests: Alien #29-#33 Registration, 2A-Sealed-Tripwire, ORBIT Bridge & SymbioSoup Sleep Hook."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pytest

from greg import daleobanks_bridge, sleep_compute
from greg.brief_forms import facts_of
from greg.cognition import catalog, contracts, epistemic_tom, orbit, reserved, worlds
from greg.cognition.genomes import library
from greg.tools import contracts as tool_contracts
from greg.tools.research_in import ResearchInAdapter
from greg.tools.voicestudio import VoiceStudioAdapter

ALIEN_FAMILIES = (
    "hyperdimensional",
    "fast_weights",
    "difflogic",
    "meta_active_inference_v2",
    "wasm_metabolism",
)


def _sample_receipt(*, assumption: str = "bounded dry-run assumption") -> contracts.CognitiveReceipt:
    geom = contracts.ProblemGeometry(
        epistemic_class="arithmetic",
        consequence_class="read_only",
        exactness_required=True,
    )
    cv = contracts.ConsequenceVector()
    from dataclasses import asdict

    return contracts.CognitiveReceipt(
        problem_id="p:w3-int",
        geometry=asdict(geom),
        consequence_class="read_only",
        consequence_vector=asdict(cv),
        method="cognition.exact",
        method_version="1.0",
        epistemic_class="arithmetic",
        input_digest="sha256:" + "0" * 64,
        evidence_refs=["ref:test"],
        assumptions=[assumption],
        excluded_variables=[],
        output={"value": 42},
        uncertainty={"statement": "exact given inputs"},
        proof_type="exact_calculation",
        proof_artifact={"expression": "6 * 7", "result": {"value": 42}},
        alternative_methods_considered=[],
        method_selection_reason="exact arithmetic fast path",
        strongest_counterargument="none within stated bounds",
        falsification_condition="arithmetic mismatch",
        abstention_state="NONE",
        missing_information=[],
        compute_cost={"model_calls": 0, "solver_calls": 1},
        money_cost=0.0,
        latency=0.001,
        evaluator="greg.cognition.verification",
        evaluator_result={"verdict": "STRUCTURALLY_VERIFIED", "checks": {"exact": True}},
        formal_validity="VALID_CONDITIONAL_ON_MODEL",
        empirical_validity="WORLD_UNVERIFIED",
        authority_created=False,
    )


def test_alien_substrates_registered_everywhere():
    items = library.executables()
    assert len(catalog.SEED_FAMILIES) == 8
    for fam in ALIEN_FAMILIES:
        assert fam in items, fam
        assert fam in catalog.FAMILIES, fam
        assert fam in worlds.GENOMES, fam
        assert worlds.GENOMES[fam][0] == "mathematical_instance"
        assert items[fam].genome.authority_ceiling == "read_only"
        assert catalog.initial_state(f"cognition.{fam}") == "VERIFIED"

    execs, note = reserved.EXECUTED_ON_GREG["cortex.meta.active_inference"]
    assert "cognition.meta_active_inference" in execs
    assert "cognition.meta_active_inference_v2" in execs
    assert "v1 preserved" in note


def test_sealed_tripwire_blocks_tool_adapters_receipts_orbit_and_encoded_variants(tmp_path: Path):
    secret = "RESERVE/FLOOR<SECRET>=918273"
    url_variant = quote(secret, safe="")
    double_pct_mixed = quote(url_variant, safe="").replace("%252F", "%252f")
    json_partial_variant = json.dumps(secret)[1:-1].replace("/", r"\/").replace("<", r"\u003c")
    json_go_full_variant = (
        json.dumps(secret)[1:-1]
        .replace("/", r"\/")
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )
    all_variants = (secret, url_variant, double_pct_mixed, json_partial_variant, json_go_full_variant)

    sidecar = epistemic_tom.SealedPrivateStore(tmp_path / "private_sidecar.json")
    sidecar.put("scope:w3int", 1, {"reserve_floor": secret})

    # (a) Tool adapter build_envelope + live adapter re-raise + scrub-evasion prevention.
    tool_contracts.install_epistemic_canary_hook(
        lambda: sidecar.all_secrets("scope:w3int"),
        context="tool_adapter:w3int",
    )
    try:
        for leaked in all_variants:
            with pytest.raises(tool_contracts.OutboundCanaryError) as exc_info:
                tool_contracts.build_envelope(
                    ok=True,
                    dry_run=True,
                    payload={"note": f"leaked {leaked}"},
                    tool_id="research_in",
                    action="search",
                )
            assert secret not in str(exc_info.value)

        # Registered private_state secret passed in secrets= must still BLOCK, never silently redact.
        with pytest.raises(tool_contracts.OutboundCanaryError):
            tool_contracts.build_envelope(
                ok=True,
                dry_run=True,
                payload={"note": secret},
                tool_id="research_in",
                action="search",
                secrets=(secret,),
            )

        # Regular unregistered API key continues to be scrubbed cleanly to [credential].
        api_key = "sk-" + "unregisteredTestKey123456"
        clean_env = tool_contracts.build_envelope(
            ok=True,
            dry_run=True,
            payload={"note": f"ok with {api_key}"},
            tool_id="research_in",
            action="search",
            secrets=(api_key,),
        )
        assert clean_env["ok"] is True
        assert api_key not in json.dumps(clean_env)
        assert "[credential]" in clean_env["payload"]["note"]

        # Concrete tool adapters never swallow OutboundCanaryError.
        ri = ResearchInAdapter(base_url="http://127.0.0.1:8765")
        with pytest.raises(tool_contracts.OutboundCanaryError):
            ri.invoke("search", {"q": url_variant}, dry_run=True)

        vs = VoiceStudioAdapter(transport=lambda *a, **kw: {"audio": json_partial_variant})
        with pytest.raises(tool_contracts.OutboundCanaryError):
            vs.invoke("list_voices", {}, dry_run=False, context={"stop_check": lambda: False})
    finally:
        tool_contracts.set_outbound_canary_hook(None)

    # (b) CognitiveReceipt.to_dict() and to_cortex_v02() via both explicit param and installed hook.
    for leaked in all_variants:
        leaky_receipt = _sample_receipt(assumption=f"assume {leaked}")
        with pytest.raises(epistemic_tom.CanaryLeakError) as exc_info:
            leaky_receipt.to_dict(private_secrets=(secret,))
        assert secret not in str(exc_info.value)
        with pytest.raises(epistemic_tom.CanaryLeakError):
            leaky_receipt.to_cortex_v02(private_secrets=(secret,))

    contracts.install_receipt_canary_hook(lambda: sidecar.all_secrets("scope:w3int"))
    try:
        leaky_receipt = _sample_receipt(assumption=f"assume {url_variant}")
        with pytest.raises(epistemic_tom.CanaryLeakError):
            leaky_receipt.to_dict()
        with pytest.raises(epistemic_tom.CanaryLeakError):
            leaky_receipt.to_cortex_v02()

        clean_receipt = _sample_receipt(assumption="clean public assumption")
        assert clean_receipt.to_dict()["authority_created"] is False
        assert clean_receipt.to_cortex_v02()["authority_created"] is False
    finally:
        contracts.set_receipt_canary_hook(None)

    # (c) orbit.py blocks leaks (including URL- and JSON-escaped variants) on input and output.
    for leaked in all_variants:
        leaky_core = orbit.InvariantCore(
            objective="publish check",
            factual_truth="HOLD",
            uncertainty="1 gap",
            legality="review required",
            consequence_gate_limits="Gate required",
            claims_text=f"note {leaked}",
        )
        with pytest.raises(epistemic_tom.CanaryLeakError):
            orbit.render_orbit(
                organ="DALEOBANKS",
                audience="observing",
                core=leaky_core,
                sidecar=sidecar,
                scope="scope:w3int",
            )


def test_daleobanks_bridge_render_orbit_surface_locks_core_and_blocks_leaks(tmp_path: Path):
    sidecar = epistemic_tom.SealedPrivateStore(tmp_path / "db_priv.json")
    sidecar.put("scope:db", 1, {"reserve": "DB-RESERVE-664422"})
    core = orbit.InvariantCore(
        objective="publish verified dry-run summary",
        factual_truth="BOUNDED_TEST: synthetic dry-run only",
        uncertainty="1 unverified assumption",
        legality="human legal review required",
        consequence_gate_limits="Kernel Consequence Gate required; authority_created=False",
        claims_text="Synthetic dry-run completed.",
        not_evidenced=("live conversion rate",),
    )

    triad = daleobanks_bridge.render_orbit_surface(
        core,
        sidecar=sidecar,
        scope="scope:db",
        voice_reference=core.render_block(),
    )
    assert triad["organ"] == "DALEOBANKS"
    assert triad["invariant_verified"] is True
    assert triad["authority_created"] is False
    assert triad["executes"] is False
    blocks = {aud: facts_of(triad["surfaces"][aud]["rendered_text"]) for aud in orbit.AUDIENCES}
    assert len(set(blocks.values())) == 1
    assert set(triad["memetic_entropy"]) == set(orbit.AUDIENCES)

    with pytest.raises(epistemic_tom.CanaryLeakError):
        daleobanks_bridge.render_orbit_surface(
            core,
            audience="observing",
            action_note="do not share DB-RESERVE-664422",
            sidecar=sidecar,
            scope="scope:db",
        )


def test_sleep_compute_wires_symbiosoup_stage_b_airgapped():
    from developmental.symbiosoup_stage_b import default_symbiosoup_hook

    fixed_now = datetime(2026, 12, 25, 12, 0, 0, tzinfo=timezone.utc)
    baseline = sleep_compute.run_sleep_cycle(queue_briefs=False, now=fixed_now, live=False)
    baseline_again = sleep_compute.run_sleep_cycle(queue_briefs=False, now=fixed_now, live=False)
    assert baseline.cycle_id == baseline_again.cycle_id
    assert "symbiosoup" not in baseline.consolidation

    with pytest.raises(ValueError, match="explicit symbiosoup_hook"):
        sleep_compute.run_sleep_cycle(
            queue_briefs=False,
            now=fixed_now,
            live=False,
            run_symbiosoup=True,
        )

    with_soup = sleep_compute.run_sleep_cycle(
        queue_briefs=False,
        now=fixed_now,
        live=False,
        symbiosoup_hook=default_symbiosoup_hook,
        open_deficits=[{"deficit_id": "d-1", "function": "meta", "failure_signature": "novelty"}],
    )
    assert with_soup.live is False
    assert with_soup.authority_created is False
    soup = with_soup.consolidation["symbiosoup"]
    assert soup["live"] is False
    assert soup["authority_created"] is False
    assert soup["gate_access"] is False
    assert soup["external_effects"] == 0
    assert soup["seed_count"] == 64
    assert soup["cubff_parity_verified"] is False
    assert soup["stage_a_verification"]["status_tag"] == "INCONCLUSIVE"
    assert soup["open_deficit_count"] == 1

    with pytest.raises(ValueError, match="refuses live=True"):
        default_symbiosoup_hook(live=True)
    with pytest.raises(ValueError, match="n_seeds"):
        default_symbiosoup_hook(n_seeds=999)


def test_contracts_prescrub_token_prefix_metadata_and_hook_replacement():
    token_secret = "sk-" + "proj-WAVE3CANARYSECRET99887766"
    hook = tool_contracts.make_epistemic_canary_hook(
        lambda: [token_secret],
        context="w3_iter2_make_hook",
    )
    tool_contracts.set_outbound_canary_hook(hook)
    try:
        # 1. TOKEN_PREFIX_PATTERNS secret with secrets=() must BLOCK pre-scrub, not silently redact.
        with pytest.raises(tool_contracts.OutboundCanaryError) as exc_tok:
            tool_contracts.build_envelope(
                ok=True,
                dry_run=True,
                payload={"x": token_secret},
                tool_id="research_in",
                action="search",
                secrets=(),
            )
        assert token_secret not in str(exc_tok.value)

        # 2. make_epistemic_canary_hook() installed via set_outbound_canary_hook() resists secrets= evasion.
        with pytest.raises(tool_contracts.OutboundCanaryError):
            tool_contracts.build_envelope(
                ok=True,
                dry_run=True,
                payload={"x": token_secret},
                tool_id="research_in",
                action="search",
                secrets=(token_secret,),
            )

        # 3. Metadata fields (error_code, tool_id, license_boundary, failure_class) checked pre-scrub.
        for field_name in ("error_code", "tool_id", "license_boundary", "failure_class"):
            kwargs = {
                "ok": False,
                "dry_run": True,
                "payload": {},
                "tool_id": "research_in",
                "action": "search",
                "secrets": (token_secret,),
            }
            kwargs[field_name] = token_secret
            with pytest.raises(tool_contracts.OutboundCanaryError):
                tool_contracts.build_envelope(**kwargs)

        # 4. Replacing with a non-epistemic hook clears stale _EPISTEMIC_CANARY_CONFIG completely.
        seen: list[dict] = []
        tool_contracts.set_outbound_canary_hook(lambda env: seen.append(env))
        env = tool_contracts.build_envelope(
            ok=True,
            dry_run=True,
            payload={"x": token_secret},
            tool_id="research_in",
            action="search",
            secrets=(token_secret,),
        )
        assert env["payload"]["x"] == "[credential]"
        assert len(seen) == 1
    finally:
        tool_contracts.set_outbound_canary_hook(None)

