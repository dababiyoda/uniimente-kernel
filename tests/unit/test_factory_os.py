"""Unit tests for the Git-native 6-Station Factory OS scripts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "scripts/ci"))

import alchemy_archive  # noqa: E402
import alchemy_search  # noqa: E402
import check_private_leaks  # noqa: E402
import check_station_gate  # noqa: E402
import check_work_order_locks  # noqa: E402
import factory_boot  # noqa: E402
import factory_retro  # noqa: E402
import github_alignment_engine  # noqa: E402
import select_tests_for_diff  # noqa: E402
import sync_fleet_contracts  # noqa: E402


def _write_wo(dirpath: Path, wid: str, **overrides) -> Path:
    now = datetime.now(timezone.utc)
    base = {
        "id": wid,
        "title": f"Test {wid}",
        "milestone": "Wave-1",
        "lane": "factory",
        "station": "S2",
        "repo": "dababiyoda/uniimente-kernel",
        "base_ref": "main",
        "branch": f"wo/{wid.lower()}",
        "owned_paths": [f"mod/{wid.lower()}.py"],
        "alchemy_checked": ["none-found:test"],
        "authority_tier": "Standard",
        "author_session": "agent-a",
        "red_team_session": "",
        "verifier_session": "",
        "product_delta": "delta",
        "acceptance_commands": ["pytest -q"],
        "updated_utc": now.isoformat(),
        "expires_utc": (now + timedelta(hours=24)).isoformat(),
    }
    base.update(overrides)
    p = dirpath / f"{wid}.yaml"
    p.write_text(yaml.safe_dump(base, sort_keys=False), encoding="utf-8")
    return p


def test_work_order_lock_overlap_rejected(tmp_path: Path):
    _write_wo(tmp_path, "WO-1001", owned_paths=["greg/workers.py"], author_session="agent-a")
    _write_wo(tmp_path, "WO-1002", owned_paths=["greg"], author_session="agent-b")
    errors, warnings = check_work_order_locks.validate_work_orders(tmp_path)
    assert not warnings
    assert any("LOCK COLLISION" in e for e in errors)


def test_work_order_disjoint_and_expired_allowed(tmp_path: Path):
    past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()
    _write_wo(tmp_path, "WO-1001", owned_paths=["greg/body.py"], author_session="agent-a")
    _write_wo(tmp_path, "WO-1002", owned_paths=["greg/workers.py"], author_session="agent-b")
    _write_wo(tmp_path, "WO-1003", owned_paths=["greg/body.py"], author_session="agent-c", expires_utc=past)
    _write_wo(tmp_path, "WO-1004", owned_paths=["greg/disjoint.py"], author_session="agent-d", expires_utc=past)
    errors, warnings = check_work_order_locks.validate_work_orders(tmp_path)
    # Expired S2 retains pairwise lock collision until explicitly released.
    assert any("LOCK COLLISION" in e and "WO-1001" in e and "WO-1003" in e for e in errors)
    assert not any("WO-1004" in e for e in errors)
    assert any("EXPIRED" in w and "WO-1003" in w for w in warnings)
    assert any("EXPIRED" in w and "WO-1004" in w for w in warnings)


def test_station_gate_rejects_self_review_and_accepts_distinct(tmp_path: Path):
    _write_wo(
        tmp_path, "WO-2001", station="S4",
        author_session="alice", red_team_session="alice", verifier_session="bob",
    )
    errs = check_station_gate.validate_station_gates(tmp_path)
    assert any("self-red-team" in e for e in errs)

    _write_wo(
        tmp_path, "WO-2001", station="S5",
        author_session="alice", red_team_session="carol", verifier_session="bob",
    )
    assert check_station_gate.validate_station_gates(tmp_path) == []


def test_private_leak_guard_catches_secret_and_excluded_term(tmp_path: Path):
    bad = tmp_path / "doc.md"
    bad.write_text("token=" + "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2\n", encoding="utf-8")
    findings = check_private_leaks.scan_paths(tmp_path, ["doc.md"])
    assert any("github_pat" in f for f in findings)

    denylist = tmp_path / "denylist.txt"
    denylist.write_text("# synthetic test terms\n\\bSYNTHETIC_EXCLUDED_ALPHA\\b\n", encoding="utf-8")
    patterns = check_private_leaks.load_denylist(denylist)

    bad2 = tmp_path / "scope.md"
    bad2.write_text("Target venture: SYNTHETIC_EXCLUDED_ALPHA\n", encoding="utf-8")
    findings2 = check_private_leaks.scan_paths(tmp_path, ["scope.md"], denylist_patterns=patterns)
    assert any("external_denylist_term[1]" in f for f in findings2)
    assert all("SYNTHETIC_EXCLUDED_ALPHA" not in f for f in findings2)


def test_alchemy_search_and_factory_retro_and_boot(tmp_path: Path, capsys):
    cat = tmp_path / "cat.json"
    cat.write_text(json.dumps({
        "entries": [
            {"id": "ALC-1", "repo": "dababiyoda/uniimente-kernel", "pr_number": 166,
             "disposition": "MECHANISM_SUBSTRATE", "title": "RFC 9162 witness quorum",
             "archive_tag": "archive/lineage/test", "commit_sha": "abcdef123456"}
        ]
    }), encoding="utf-8")
    hits = alchemy_search.search_catalog(cat, "witness quorum")
    assert len(hits) == 1 and hits[0]["id"] == "ALC-1"

    log = tmp_path / "log.jsonl"
    log.write_text(json.dumps({"ci_minutes": 12.0, "lead_hours": 60.0, "lock_collisions": 1, "red_team_catches": 2}) + "\n", encoding="utf-8")
    report = factory_retro.analyze_log(log)
    assert len(report["proposals"]) == 3

    _write_wo(tmp_path, "WO-3001", station="S1", author_session="", owned_paths=[])
    assert factory_boot.main(["--wo-dir", str(tmp_path), "--catalog", str(cat), "--status"]) == 0
    out = capsys.readouterr().out
    assert "UNIIMENTE / GREG" in out and "WO-3001" in out


def test_sync_fleet_contracts_covers_all_14_repos(tmp_path: Path):
    assert len(sync_fleet_contracts.FLEET_ROLES) == 14
    written = sync_fleet_contracts.sync_repo(tmp_path, "RAILSCOUT")
    assert written == ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]
    assert "RAILSCOUT" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")


def test_sync_fleet_contracts_new_files_strictly_idempotent(tmp_path: Path):
    sync_fleet_contracts.sync_repo(tmp_path, "gods-eye-view-EGGREGORE-TOOL")
    first_bytes = {fn: (tmp_path / fn).read_bytes() for fn in ("AGENTS.md", "CLAUDE.md", "GEMINI.md")}
    sync_fleet_contracts.sync_repo(tmp_path, "gods-eye-view-EGGREGORE-TOOL")
    for fn, before in first_bytes.items():
        after = (tmp_path / fn).read_bytes()
        assert after == before
        text = after.decode("utf-8")
        assert text.count(sync_fleet_contracts.BANNER_START) == 1
        assert text.count(sync_fleet_contracts.BANNER_END) == 1


def test_alchemy_archive_incremental_save_on_mid_run_error(tmp_path: Path, monkeypatch):
    catalog_path = tmp_path / "catalog.json"
    pr1 = {
        "number": 10,
        "title": "First contained PR",
        "commit_sha": "1111111122222222333333334444444455555555",
        "head_ref": "feat/one",
        "base_ref": "main",
        "target_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    }
    pr2 = {
        "number": 20,
        "title": "Second contained PR",
        "commit_sha": "6666666677777777888888889999999900000000",
        "head_ref": "feat/two",
        "base_ref": "main",
        "target_sha": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    }
    monkeypatch.setattr(alchemy_archive, "find_contained_prs", lambda *a, **kw: ([pr1, pr2], []))

    def fake_git(repo_dir, *args, check=True):
        if args[:2] == ("rev-parse", "-q"):
            return subprocess.CompletedProcess(["git", *args], 1, "", "")
        if args[:1] == ("push",) and "pr-20-" in args[2]:
            raise RuntimeError("simulated mid-run push failure")
        if args[:2] == ("ls-remote", "--tags"):
            return subprocess.CompletedProcess(["git", *args], 0, f"{pr1['commit_sha']}\trefs/tags/ok\n", "")
        return subprocess.CompletedProcess(["git", *args], 0, "", "")

    monkeypatch.setattr(alchemy_archive, "_git", fake_git)

    with pytest.raises(RuntimeError, match="simulated mid-run push failure"):
        alchemy_archive.main([
            "--repo-dir", str(tmp_path),
            "--catalog", str(catalog_path),
            "--apply-tags",
        ])

    assert catalog_path.is_file()
    saved = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert [e["id"] for e in saved["entries"]] == ["ALC-uniimente-kernel-PR10"]
    assert saved["entries"][0]["archive_tag"] == "archive/lineage/uniimente-kernel-pr-10-11111111"
    assert not list(tmp_path.glob("*.tmp"))


def test_alchemy_archive_updates_seed_by_pr_number_and_dry_run_is_readonly(tmp_path: Path, monkeypatch):
    catalog_path = tmp_path / "catalog.json"
    seed = {
        "schema_version": "1.0",
        "policy": "Zero-deletion Mechanism Alchemy Catalog.",
        "updated_utc": "2026-12-24T15:55:00Z",
        "entries": [
            {
                "id": "ALC-kernel-seed-witness-166",
                "repo": "dababiyoda/uniimente-kernel",
                "pr_number": 166,
                "title": "RFC 9162 consistency proofs, durable witnesses and k-of-n quorum",
                "commit_sha": "",
                "archive_tag": "",
                "disposition": "MECHANISM_SUBSTRATE",
                "carried_by": "origin/claude/greg-full-machine-completion-whgiee",
                "recombination_tags": ["witness", "quorum", "rfc9162"],
                "archived_utc": "2026-12-24T15:55:00Z",
            }
        ],
    }
    initial_bytes = (json.dumps(seed, indent=2) + "\n").encode("utf-8")
    catalog_path.write_bytes(initial_bytes)

    sha_166 = "abcdef1234567890abcdef1234567890abcdef12"
    pr_166 = {
        "number": 166,
        "title": "PR #166 original title",
        "commit_sha": sha_166,
        "head_ref": "feat/witness",
        "base_ref": "main",
        "target_sha": "8b465cb94be346c311d663c0dc7ebf5461a9ea81",
    }
    monkeypatch.setattr(alchemy_archive, "find_contained_prs", lambda *a, **kw: ([pr_166], []))

    # Dry run must not mutate catalog.
    assert alchemy_archive.main(["--repo-dir", str(tmp_path), "--catalog", str(catalog_path)]) == 0
    assert catalog_path.read_bytes() == initial_bytes

    def fake_git(repo_dir, *args, check=True):
        if args[:2] == ("rev-parse", "-q"):
            return subprocess.CompletedProcess(["git", *args], 1, "", "")
        if args[:1] == ("rev-parse",):
            return subprocess.CompletedProcess(["git", *args], 0, pr_166["target_sha"] + "\n", "")
        if args[:2] == ("ls-remote", "--tags"):
            return subprocess.CompletedProcess(["git", *args], 0, f"{sha_166}\trefs/tags/ok\n", "")
        return subprocess.CompletedProcess(["git", *args], 0, "", "")

    gh_calls: list[list[str]] = []

    def fake_run(cmd, check=True, capture_output=True, text=True):
        gh_calls.append(cmd)
        if cmd[:2] == ["gh", "api"]:
            return subprocess.CompletedProcess(
                cmd, 0, json.dumps({"state": "open", "head_sha": sha_166}), ""
            )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(alchemy_archive, "_git", fake_git)
    monkeypatch.setattr(alchemy_archive.subprocess, "run", fake_run)

    allowlist_path = tmp_path / "allow.json"
    allowlist_path.write_text(json.dumps([166]), encoding="utf-8")
    assert alchemy_archive.main([
        "--repo-dir", str(tmp_path),
        "--catalog", str(catalog_path),
        "--apply-tags",
        "--close-prs",
        "--allowlist-file", str(allowlist_path),
    ]) == 0

    updated = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert len(updated["entries"]) == 1
    entry = updated["entries"][0]
    assert entry["id"] == "ALC-kernel-seed-witness-166"
    assert entry["title"] == "RFC 9162 consistency proofs, durable witnesses and k-of-n quorum"
    assert entry["disposition"] == "MECHANISM_SUBSTRATE"
    assert entry["carried_by"] == "origin/claude/greg-full-machine-completion-whgiee"
    assert entry["recombination_tags"] == ["witness", "quorum", "rfc9162"]
    assert entry["commit_sha"] == sha_166
    assert entry["archive_tag"] == f"archive/lineage/uniimente-kernel-pr-166-{sha_166[:8]}"
    assert entry["archived_utc"] != "2026-12-24T15:55:00Z"
    assert any("ALC-kernel-seed-witness-166" in arg for cmd in gh_calls for arg in cmd)


def test_github_alignment_engine_missing_codeowners_fails_cleanly(tmp_path: Path, capsys):
    missing = tmp_path / "does-not-exist" / "CODEOWNERS"
    rc = github_alignment_engine.main(["--codeowners", str(missing)])
    assert rc != 0
    err = capsys.readouterr().err
    assert str(missing) in err
    assert "--codeowners" in err


def test_private_leak_guard_scripts_clean_and_external_denylist_cli(
    tmp_path: Path, monkeypatch, capsys
):
    assert check_private_leaks.scan_paths(ROOT, ["scripts"]) == []
    assert not hasattr(check_private_leaks, "PRIVATE_SCOPE_TERMS")

    # Unset env var scans secrets cleanly and emits honest note.
    monkeypatch.delenv(check_private_leaks.DENYLIST_ENV_VAR, raising=False)
    clean = tmp_path / "clean.md"
    clean.write_text("All public enterprise content.\n", encoding="utf-8")
    rc = check_private_leaks.main(["--root", str(tmp_path), "--paths", "clean.md"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "UNIIMENTE_PRIVATE_DENYLIST_FILE unset" in out
    assert "0 external denylist terms loaded" in out

    # Synthetic denylist via env var detects match without echoing term verbatim.
    denylist = tmp_path / "denylist.txt"
    denylist.write_text(
        "# header comment\n\n\\bSYNTHETIC_EXCLUDED_BETA\\b\n",
        encoding="utf-8",
    )
    flagged = tmp_path / "flagged.md"
    flagged.write_text("Line 1 ok\nLine 2 has synthetic_excluded_beta\n", encoding="utf-8")
    monkeypatch.setenv(check_private_leaks.DENYLIST_ENV_VAR, str(denylist))
    rc_bad = check_private_leaks.main(["--root", str(tmp_path), "--paths", "flagged.md"])
    assert rc_bad == 1
    out_bad = capsys.readouterr().out
    assert "flagged.md:2:" in out_bad
    assert "external_denylist_term[1]" in out_bad
    assert "synthetic_excluded_beta" not in out_bad.lower()

    # Missing denylist file fails loudly with non-zero exit code (CLI overrides env).
    missing = tmp_path / "missing-denylist.txt"
    rc_missing = check_private_leaks.main([
        "--root", str(tmp_path), "--paths", "clean.md", "--denylist-file", str(missing)
    ])
    assert rc_missing == 1
    err_missing = capsys.readouterr().err
    assert str(missing) in err_missing


def test_station_gate_enforces_s6_for_all_tiers(tmp_path: Path):
    for tier in ("Standard", "Constitutional"):
        _write_wo(
            tmp_path, "WO-4001", station="S6", authority_tier=tier,
            author_session="alice", red_team_session="", verifier_session="",
        )
        errs = check_station_gate.validate_station_gates(tmp_path)
        assert any("S6" in e and "red_team_session" in e for e in errs)
        assert any("S6" in e and "verifier_session" in e for e in errs)

        _write_wo(
            tmp_path, "WO-4001", station="S6", authority_tier=tier,
            author_session="alice", red_team_session="bob", verifier_session="carol",
        )
        assert check_station_gate.validate_station_gates(tmp_path) == []

    # Lightweight at S6 requires author + at least one distinct reviewer.
    _write_wo(
        tmp_path, "WO-4001", station="S6", authority_tier="Lightweight",
        author_session="alice", red_team_session="", verifier_session="",
    )
    errs_lw = check_station_gate.validate_station_gates(tmp_path)
    assert any("distinct reviewer" in e for e in errs_lw)

    _write_wo(
        tmp_path, "WO-4001", station="S6", authority_tier="Lightweight",
        author_session="alice", red_team_session="Alice ", verifier_session="",
    )
    errs_lw_self = check_station_gate.validate_station_gates(tmp_path)
    assert any("self-red-team" in e for e in errs_lw_self)

    _write_wo(
        tmp_path, "WO-4001", station="S6", authority_tier="Lightweight",
        author_session="alice", red_team_session="bob", verifier_session="",
    )
    assert check_station_gate.validate_station_gates(tmp_path) == []


@pytest.mark.parametrize("station", ["S4", "S5", "S6", "DONE"])
def test_station_gate_normalizes_case_and_whitespace_sessions(tmp_path: Path, station: str):
    _write_wo(
        tmp_path, "WO-4101", station=station,
        author_session="builder-1", red_team_session="Builder-1", verifier_session="BUILDER-1",
    )
    errs = check_station_gate.validate_station_gates(tmp_path)
    assert any("self-red-team" in e for e in errs)
    assert any("self-verification" in e for e in errs)
    assert any("S3 and S4 must be distinct" in e for e in errs)

    _write_wo(
        tmp_path, "WO-4101", station=station,
        author_session="builder-1", red_team_session=" builder-1 ", verifier_session="reviewer-2",
    )
    errs2 = check_station_gate.validate_station_gates(tmp_path)
    assert any("self-red-team" in e for e in errs2)


def test_pr_diff_lock_and_station_gates_cover_edge_cases(tmp_path: Path, capsys):
    wo_dir = tmp_path / "work_orders"
    wo_dir.mkdir()

    # (a) Uncovered file fails; (b) S1 / owned_paths: [] fails; (c) prefix trap fails.
    _write_wo(wo_dir, "WO-5001", station="S1", owned_paths=[], author_session="")
    _write_wo(
        wo_dir, "WO-5002", station="S2", branch="feat/stop",
        owned_paths=["greg/stop"], author_session="alice",
    )
    lock_errs, _ = check_work_order_locks.validate_diff_coverage(
        wo_dir, ["greg/stopping.py", "unowned/file.py"], branch="feat/stop"
    )
    assert any("greg/stopping.py" in e and "UNOWNED DIFF FILE" in e for e in lock_errs)
    assert any("unowned/file.py" in e and "UNOWNED DIFF FILE" in e for e in lock_errs)

    st_errs = check_station_gate.validate_diff_station_gates(
        wo_dir, ["greg/stopping.py"], branch="feat/stop", min_station="S2"
    )
    assert any("greg/stopping.py" in e and "UNCOVERED DIFF FILE" in e for e in st_errs)

    # (d) Wrong-branch active S2 collision fails.
    _write_wo(
        wo_dir, "WO-5003", station="S2", branch="feat/other",
        owned_paths=["greg/other.py"], author_session="bob",
    )
    collision_errs, _ = check_work_order_locks.validate_diff_coverage(
        wo_dir, ["greg/other.py"], branch="feat/mine"
    )
    assert any("BRANCH LOCK COLLISION" in e for e in collision_errs)
    assert any("WRONG BRANCH CLAIM" in e for e in collision_errs)

    # (f) Valid covered S2 diff passes --min-station S2; (e) fails --min-station S5.
    assert check_work_order_locks.validate_diff_coverage(
        wo_dir, ["greg/stop/helper.py"], branch="feat/stop"
    )[0] == []
    assert check_station_gate.validate_diff_station_gates(
        wo_dir, ["greg/stop/helper.py"], branch="feat/stop", min_station="S2"
    ) == []
    s5_errs = check_station_gate.validate_diff_station_gates(
        wo_dir, ["greg/stop/helper.py"], branch="feat/stop", min_station="S5"
    )
    assert any("STATION TOO LOW" in e and "S2" in e and "S5" in e for e in s5_errs)

    # Reviewed S5 WO passes --min-station S5.
    _write_wo(
        wo_dir, "WO-5002", station="S5", branch="feat/stop",
        owned_paths=["greg/stop"], author_session="alice",
        red_team_session="carol", verifier_session="dave",
    )
    assert check_station_gate.validate_diff_station_gates(
        wo_dir, ["greg/stop/helper.py"], branch="feat/stop", min_station="S5"
    ) == []

    # Empty diff passes cleanly with explicit note; --min-station without diff flags fails.
    assert check_work_order_locks.main(["--dir", str(wo_dir), "--changed-files"]) == 0
    assert "empty diff" in capsys.readouterr().out
    assert check_station_gate.main(["--dir", str(wo_dir), "--min-station", "S5"]) == 2


def test_select_tests_for_diff_mapping_and_unmatched_notice(tmp_path: Path, capsys):
    # Synthetic repo layout testing source->test mapping, direct test passthrough, and unmatched warning.
    (tmp_path / "greg").mkdir()
    (tmp_path / "greg/stopping.py").write_text("# stop logic\n", encoding="utf-8")
    (tmp_path / "greg/mystery_orphan.py").write_text("# no test\n", encoding="utf-8")
    (tmp_path / "scripts/ci").mkdir(parents=True)
    (tmp_path / "scripts/ci/check_station_gate.py").write_text("# gate\n", encoding="utf-8")
    (tmp_path / "tests/unit").mkdir(parents=True)
    (tmp_path / "tests/unit/test_greg_stopping.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    (tmp_path / "tests/unit/test_factory_os.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    (tmp_path / "tests/unit/test_direct.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    (tmp_path / "README.md").write_text("docs\n", encoding="utf-8")

    selected, unmatched = select_tests_for_diff.select_tests(
        tmp_path,
        [
            "greg/stopping.py",
            "scripts/ci/check_station_gate.py",
            "tests/unit/test_direct.py",
            "greg/mystery_orphan.py",
            "README.md",
        ],
    )
    assert selected == [
        "tests/unit/test_direct.py",
        "tests/unit/test_factory_os.py",
        "tests/unit/test_greg_stopping.py",
    ]
    assert unmatched == ["greg/mystery_orphan.py"]

    # CLI emits notice on stderr for uncovered .py file and succeeds without --require-coverage.
    rc = select_tests_for_diff.main([
        "--repo-root", str(tmp_path),
        "--changed-files", "greg/stopping.py", "greg/mystery_orphan.py",
    ])
    assert rc == 0
    captured = capsys.readouterr()
    assert "tests/unit/test_greg_stopping.py" in captured.out
    assert "greg/mystery_orphan.py" in captured.err

    # With --require-coverage, uncovered .py fails non-zero.
    rc_req = select_tests_for_diff.main([
        "--repo-root", str(tmp_path),
        "--changed-files", "greg/mystery_orphan.py",
        "--require-coverage",
    ])
    assert rc_req == 1
    req_err = capsys.readouterr().err
    assert "greg/mystery_orphan.py" in req_err
    assert "ERROR:" in req_err

    # Docs-only diff produces no warnings.
    assert select_tests_for_diff.main([
        "--repo-root", str(tmp_path),
        "--changed-files", "README.md",
        "--require-coverage",
    ]) == 0
    assert capsys.readouterr().err == ""


def test_workflow_concurrency_and_canonical_ci_triggers_and_gates():
    wf_dir = ROOT / ".github/workflows"
    expected_expr = "${{ github.event_name == 'pull_request' }}"
    workflows = sorted(wf_dir.glob("*.yml"))
    assert len(workflows) >= 14

    for wf_path in workflows:
        data = yaml.safe_load(wf_path.read_text(encoding="utf-8"))
        concurrency = data.get("concurrency")
        if isinstance(concurrency, dict) and "cancel-in-progress" in concurrency:
            assert concurrency["cancel-in-progress"] == expected_expr, (
                f"{wf_path.name}: expected PR-only cancel-in-progress, got {concurrency['cancel-in-progress']!r}"
            )

    retro = yaml.safe_load((wf_dir / "factory-retro.yml").read_text(encoding="utf-8"))
    assert "concurrency" not in retro or retro["concurrency"].get("cancel-in-progress") is not True

    canonical_raw = (wf_dir / "canonical-ci.yml").read_text(encoding="utf-8")
    canonical = yaml.safe_load(canonical_raw)
    triggers = canonical.get(True, canonical.get("on"))
    assert set(triggers["pull_request"]["types"]) == {"labeled", "synchronize", "reopened"}
    assert "noop-" in canonical["concurrency"]["group"]
    assert "github.event.action == 'labeled'" in canonical["concurrency"]["group"]
    assert "ci:full" in canonical["concurrency"]["group"]
    assert "station:s5-merge-ready" in canonical["concurrency"]["group"]
    jobs = canonical["jobs"]
    assert len(jobs) == 12
    for job_name, job_cfg in jobs.items():
        cond = str(job_cfg.get("if") or "")
        assert "github.event_name != 'pull_request'" in cond, f"job {job_name} missing PR event guard"
        assert "ci:full" in cond and "station:s5-merge-ready" in cond, f"job {job_name} missing label gate"
        assert "github.event.action != 'labeled'" in cond, f"job {job_name} missing unrelated-label guard"

    tier1_raw = (wf_dir / "tier1-fast-pr.yml").read_text(encoding="utf-8")
    assert re.search(r"mapfile.*<\s*<\(", tier1_raw) is None
    assert "mktemp" in tier1_raw and "sel_file" in tier1_raw
    assert "check_private_leaks.py --base-ref" in tier1_raw

    tier2_raw = (wf_dir / "tier2-merge-gate.yml").read_text(encoding="utf-8")
    tier2 = yaml.safe_load(tier2_raw)
    t2_triggers = tier2.get(True, tier2.get("on"))
    assert set(t2_triggers["pull_request"]["types"]) == {"labeled", "synchronize", "reopened"}
    assert "noop-" in tier2["concurrency"]["group"]
    assert "github.event.action == 'labeled'" in tier2["concurrency"]["group"]
    assert "station:s5-merge-ready" in tier2["concurrency"]["group"]
    assert "github.event.action != 'labeled'" in str(tier2["jobs"]["merge_gate"].get("if") or "")
    assert "check_private_leaks.py --base-ref" in tier2_raw


def _init_git_repo(repo: Path) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.invalid",
        GIT_COMMITTER_NAME="Test",
        GIT_COMMITTER_EMAIL="test@example.invalid",
    )

    def _run(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
            check=True,
            capture_output=True,
            env=env,
        )

    _run("init", "-q", "-b", "main")
    (repo / "greg").mkdir(exist_ok=True)
    (repo / "greg/old.py").write_text("# old\n", encoding="utf-8")
    (repo / "café.py").write_text("# initial\n", encoding="utf-8")
    (repo / "deleted.py").write_text("# will delete\n", encoding="utf-8")
    _run("add", "-A")
    _run("commit", "-q", "-m", "base")


def _git_cmd(repo: Path, *args: str) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_AUTHOR_NAME="Test",
        GIT_AUTHOR_EMAIL="test@example.invalid",
        GIT_COMMITTER_NAME="Test",
        GIT_COMMITTER_EMAIL="test@example.invalid",
    )
    subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", "-C", str(repo), *args],
        check=True,
        capture_output=True,
        env=env,
    )


def test_work_order_locks_rename_non_ascii_repo_case_s3_s6_done_and_bad_paths(tmp_path: Path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_git_repo(repo)
    _git_cmd(repo, "checkout", "-q", "-b", "feat/mv")
    _git_cmd(repo, "mv", "greg/old.py", "greg/new.py")
    (repo / "café.py").write_text("# modified\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "rename and modify non-ascii")

    changed = check_work_order_locks.get_changed_files_from_git(repo, "main")
    assert "greg/old.py" in changed
    assert "greg/new.py" in changed
    assert "café.py" in changed

    # Rename bypass against active S2 lock is caught, and café.py is not quotepath-mangled.
    wo_dir = tmp_path / "wo"
    wo_dir.mkdir()
    _write_wo(wo_dir, "WO-6001", station="S2", branch="feat/other", owned_paths=["greg/old.py"])
    _write_wo(wo_dir, "WO-6002", station="S2", branch="feat/mv", owned_paths=["greg/new.py", "café.py"])
    errs, _ = check_work_order_locks.validate_diff_coverage(wo_dir, changed, branch="feat/mv")
    assert any("greg/old.py" in e and "BRANCH LOCK COLLISION" in e for e in errs)
    assert not any("café.py" in e for e in errs)

    # Repo case/whitespace collisions are caught in both validate_work_orders and find_covering_work_orders.
    repo_wo = tmp_path / "repo_wo"
    repo_wo.mkdir()
    _write_wo(repo_wo, "WO-6101", repo="dababiyoda/uniimente-kernel", branch="b1", owned_paths=["a.py"])
    _write_wo(repo_wo, "WO-6102", repo="dababiyoda/Uniimente-Kernel", branch="b2", owned_paths=["a.py"])
    _write_wo(repo_wo, "WO-6103", repo="dababiyoda/uniimente-kernel ", branch="b3", owned_paths=["a.py"])
    r_errs, _ = check_work_order_locks.validate_work_orders(repo_wo)
    assert sum("LOCK COLLISION" in e for e in r_errs) >= 3
    orders = check_work_order_locks.load_work_orders(repo_wo)
    hits = check_work_order_locks.find_covering_work_orders(
        orders, "a.py", allowed_stations=check_work_order_locks.ACTIVE_LOCK_STATIONS,
        repo="DABABIYODA/UNIIMENTE-KERNEL ",
    )
    assert len(hits) == 3

    # S2 vs S4 collision caught, and S3..S6 remain locked even past expires_utc.
    past = (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()
    s_wo = tmp_path / "s_wo"
    s_wo.mkdir()
    _write_wo(
        s_wo, "WO-6201", station="S4", branch="feat/a", owned_paths=["greg/shared.py"],
        author_session="alice", red_team_session="bob", verifier_session="carol",
        expires_utc=past,
    )
    _write_wo(s_wo, "WO-6202", station="S2", branch="feat/b", owned_paths=["greg/shared.py"])
    s_errs, s_warns = check_work_order_locks.validate_work_orders(s_wo)
    assert any("LOCK COLLISION" in e and "WO-6201" in e and "WO-6202" in e for e in s_errs)
    assert any("lock retained while unmerged" in w for w in s_warns)
    d_errs, _ = check_work_order_locks.validate_diff_coverage(s_wo, ["greg/shared.py"], branch="feat/b")
    assert any("BRANCH LOCK COLLISION" in e and "S4" in e and "WO-6201" in e for e in d_errs)

    # DONE cannot claim coverage of new PR diffs in either locks or station gate.
    done_wo = tmp_path / "done_wo"
    done_wo.mkdir()
    _write_wo(
        done_wo, "WO-6301", station="DONE", branch="feat/done", owned_paths=["greg/done.py"],
        author_session="alice", red_team_session="bob", verifier_session="carol",
    )
    assert any(
        "UNOWNED DIFF FILE" in e
        for e in check_work_order_locks.validate_diff_coverage(done_wo, ["greg/done.py"], branch="feat/done")[0]
    )
    assert any(
        "UNCOVERED DIFF FILE" in e
        for e in check_station_gate.validate_diff_station_gates(
            done_wo, ["greg/done.py"], branch="feat/done", min_station="S5"
        )
    )

    # Invalid owned_paths (".", "   ", "..", "a/../b") and invisible-only author_session rejected.
    bad_wo = tmp_path / "bad_wo"
    bad_wo.mkdir()
    _write_wo(bad_wo, "WO-6401", station="S2", owned_paths=["."], author_session="\u200b")
    _write_wo(bad_wo, "WO-6402", station="S2", owned_paths=["   "], author_session="ok-user")
    _write_wo(bad_wo, "WO-6403", station="S4", owned_paths=["a/../b"], author_session="ok-user",
              red_team_session="rt", verifier_session="vf")
    b_errs, _ = check_work_order_locks.validate_work_orders(bad_wo)
    assert any("WO-6401" in e and "owned_paths" in e for e in b_errs)
    assert any("WO-6401" in e and "author_session" in e for e in b_errs)
    assert any("WO-6402" in e and "owned_paths" in e for e in b_errs)
    assert any("WO-6403" in e and "owned_paths" in e for e in b_errs)

    # Invalid --changed-files entries rejected cleanly with exit 1.
    for bad_arg in (".", "", "   ", "..", "a/../b"):
        assert check_work_order_locks.main(["--dir", str(wo_dir), "--changed-files", bad_arg]) == 1
        assert check_station_gate.main(["--dir", str(wo_dir), "--changed-files", bad_arg]) == 1


@pytest.mark.parametrize("pair", [
    ("builder-1", "builder-1\u200b"),
    ("builder-1", "builder\u200c-1"),
    ("builder-1", "\ufeffbuilder-1"),
    ("builder-1", "builder\u2060-1"),
    ("builder-1", "\uff42\uff55\uff49\uff4c\uff44\uff45\uff52-1"),
    ("caf\u00e9", "cafe\u0301"),
])
def test_station_gate_unicode_session_normalization_and_branch_consistency(tmp_path: Path, pair: tuple[str, str]):
    a, b = pair
    wo_dir = tmp_path / "wo"
    wo_dir.mkdir()
    _write_wo(wo_dir, "WO-7001", station="S6", author_session=a, red_team_session=b, verifier_session="other-3")
    errs = check_station_gate.validate_station_gates(wo_dir)
    assert any("self-red-team" in e for e in errs)

    # Invisible-only author_session collapses to empty and is rejected.
    _write_wo(wo_dir, "WO-7001", station="S6", author_session="\u200b\ufeff", red_team_session="rt", verifier_session="vf")
    errs_empty = check_station_gate.validate_station_gates(wo_dir)
    assert any("requires author_session" in e for e in errs_empty)

    # --branch "" and --branch "   " behave consistently between locks and station gate.
    b_dir = tmp_path / "branch_wo"
    b_dir.mkdir()
    _write_wo(b_dir, "WO-7002", station="S2", branch="feat/real", owned_paths=["greg/x.py"])
    for blank in ("", "   "):
        assert check_work_order_locks.validate_diff_coverage(b_dir, ["greg/x.py"], branch=blank)[0] == []
        assert check_station_gate.validate_diff_station_gates(
            b_dir, ["greg/x.py"], branch=blank, min_station="S2"
        ) == []


def test_select_tests_non_ascii_and_stop_precision(tmp_path: Path, capsys):
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_git_repo(repo)
    (repo / "tests/unit").mkdir(parents=True)
    (repo / "tests/unit/test_greg_stopping.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    (repo / "greg/stop.py").write_text("# distinct module\n", encoding="utf-8")
    _git_cmd(repo, "checkout", "-q", "-b", "feat/nonascii")
    (repo / "café.py").write_text("# changed non-ascii\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "non-ascii edit")

    rc = select_tests_for_diff.main(["--repo-root", str(repo), "--base-ref", "main", "--require-coverage"])
    assert rc == 1
    assert "café.py" in capsys.readouterr().err

    selected, unmatched = select_tests_for_diff.select_tests(repo, ["greg/stop.py"])
    assert "tests/unit/test_greg_stopping.py" not in selected
    assert unmatched == ["greg/stop.py"]


def test_check_private_leaks_hardening_cases(tmp_path: Path, capsys):
    assert "greg" in check_private_leaks.DEFAULT_SCOPES
    assert "scripts" in check_private_leaks.DEFAULT_SCOPES
    assert "tests/unit/test_factory_os.py" in check_private_leaks.DEFAULT_SCOPES

    root = tmp_path / "repo"
    root.mkdir()
    _init_git_repo(root)

    # UTF-8 BOM in denylist does not disable term 1.
    dl_bom = tmp_path / "dl_bom.txt"
    dl_bom.write_bytes("\ufeffZzSynthBomAlpha\n".encode("utf-8"))
    target = root / "bom_target.txt"
    target.write_text("contains ZzSynthBomAlpha\n", encoding="utf-8")
    rc_bom = check_private_leaks.main(["--root", str(root), "--paths", "bom_target.txt", "--denylist-file", str(dl_bom)])
    assert rc_bom == 1
    assert "external_denylist_term[1]" in capsys.readouterr().out

    # Duplicate named regex group does not echo the group name.
    dl_dup = tmp_path / "dl_dup.txt"
    dl_dup.write_text("(?P<ZzSynthSecretGroup>a)(?P<ZzSynthSecretGroup>b)\n", encoding="utf-8")
    with pytest.raises(ValueError) as exc_info:
        check_private_leaks.load_denylist(dl_dup)
    assert "ZzSynthSecretGroup" not in str(exc_info.value)
    assert exc_info.value.__cause__ is None

    # Out-of-root absolute path and .. traversal fail cleanly without ValueError traceback.
    outside = tmp_path / "outside.txt"
    outside.write_text("clean\n", encoding="utf-8")
    for bad_path in (str(outside), "../outside.txt"):
        rc_esc = check_private_leaks.main(["--root", str(root), "--paths", bad_path])
        assert rc_esc == 1
        out_esc = capsys.readouterr().out
        assert "escapes repository root" in out_esc

    # Direct file symlink escaping repo root is refused without reading outside target.
    outside_leak = tmp_path / "outside_leak.txt"
    outside_leak.write_text("token=" + "ghp_" + "Z1Y2X3W4V5U6T7S8R9Q0P1O2\n", encoding="utf-8")
    link_ok = root / "sym_ok.txt"
    link_ok.symlink_to(outside_leak)
    esc_sym_findings = check_private_leaks.scan_paths(root, ["sym_ok.txt"])
    assert any("sym_ok.txt" in f and "escapes repository root" in f for f in esc_sym_findings)
    assert all("github_pat" not in f for f in esc_sym_findings)

    # Valid in-repo symlink still gets scanned and catches leaks.
    in_repo_leak = root / "in_repo_leak.txt"
    in_repo_leak.write_text("token=" + "ghp_" + "Z1Y2X3W4V5U6T7S8R9Q0P1O2\n", encoding="utf-8")
    in_repo_link = root / "sym_in_repo.txt"
    in_repo_link.symlink_to(in_repo_leak)
    assert any("github_pat" in f for f in check_private_leaks.scan_paths(root, ["sym_in_repo.txt"]))
    in_repo_link.unlink()
    in_repo_leak.unlink()

    # Broken direct symlink fails closed.
    broken = root / "broken.txt"
    broken.symlink_to(tmp_path / "does_not_exist.txt")
    assert any("broken symlink" in f for f in check_private_leaks.scan_paths(root, ["broken.txt"]))

    # Unreadable file fails closed (skipped only when running as root).
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        unreadable = root / "unreadable.txt"
        unreadable.write_text("secret\n", encoding="utf-8")
        unreadable.chmod(0o000)
        try:
            assert any("unreadable file" in f for f in check_private_leaks.scan_paths(root, ["unreadable.txt"]))
        finally:
            unreadable.chmod(0o644)

    # --base-ref scans non-default changed files and skips deleted files cleanly.
    link_ok.unlink()
    broken.unlink()
    _git_cmd(root, "checkout", "-q", "-b", "feat/leak")
    (root / "deleted.py").unlink()
    (root / "greg/new.py").write_text("hit = 'ZzSynthBomAlpha'\n", encoding="utf-8")
    _git_cmd(root, "add", "-A")
    _git_cmd(root, "commit", "-q", "-m", "add leak and delete file")
    rc_diff = check_private_leaks.main(["--root", str(root), "--paths", "--base-ref", "main", "--denylist-file", str(dl_bom)])
    assert rc_diff == 1
    out_diff = capsys.readouterr().out
    assert "greg/new.py:1:" in out_diff
    assert "external_denylist_term[1]" in out_diff


def test_sync_fleet_contracts_idempotency_indentation_and_marker_errors(tmp_path: Path):
    # (a) Empty dir: run1 == run2 == run3
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    sync_fleet_contracts.sync_repo(empty_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    e1 = (empty_dir / "AGENTS.md").read_bytes()
    sync_fleet_contracts.sync_repo(empty_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    e2 = (empty_dir / "AGENTS.md").read_bytes()
    sync_fleet_contracts.sync_repo(empty_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    e3 = (empty_dir / "AGENTS.md").read_bytes()
    assert e1 == e2 == e3

    # (b) Existing file without markers + leading indentation preserved byte-for-byte
    custom_dir = tmp_path / "custom"
    custom_dir.mkdir()
    original = "  indented: true\n# Custom Rules\n"
    (custom_dir / "AGENTS.md").write_text(original, encoding="utf-8")
    sync_fleet_contracts.sync_repo(custom_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    r1 = (custom_dir / "AGENTS.md").read_bytes()
    sync_fleet_contracts.sync_repo(custom_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    r2 = (custom_dir / "AGENTS.md").read_bytes()
    sync_fleet_contracts.sync_repo(custom_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    r3 = (custom_dir / "AGENTS.md").read_bytes()
    assert r1 == r2 == r3
    assert r1.decode("utf-8").endswith(f"---\n\n{original}")

    # (c) Reversed, duplicate, and unpaired markers raise ValueError without modifying file.
    bs = sync_fleet_contracts.BANNER_START
    be = sync_fleet_contracts.BANNER_END
    bad_cases = [
        f"Top\n{be}\nKeep\n{bs}\nBottom\n",
        f"{bs}\nold\n{be}\n{bs}\nmore\n{be}\n",
        f"{bs}\nunpaired\n",
        f"unpaired\n{be}\n",
    ]
    for idx, content in enumerate(bad_cases):
        case_dir = tmp_path / f"bad_{idx}"
        case_dir.mkdir()
        p = case_dir / "AGENTS.md"
        p.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            sync_fleet_contracts.sync_repo(case_dir, "RAILSCOUT", filenames=("AGENTS.md",))
        assert p.read_text(encoding="utf-8") == content


def test_self_covering_new_wo_and_existing_wo_edit_blocked(tmp_path: Path):
    repo = tmp_path / "repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    _write_wo(
        wo_dir,
        "WO-0002",
        station="S2",
        branch="factory/wave1-alignment-and-ci",
        owned_paths=["work_orders/WO-0002.yaml", "work_orders/SCHEMA.yaml", "work_orders/README.md"],
        author_session="antigravity-wave1",
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add WO-0002")

    # (a) Brand-new WO-0099.yaml on feat/other passes both locks and station gate without colliding with WO-0002.
    _git_cmd(repo, "checkout", "-q", "-b", "feat/other")
    _write_wo(
        wo_dir,
        "WO-0099",
        station="S2",
        branch="feat/other",
        owned_paths=["greg/other_feature.py"],
        author_session="other-agent",
    )
    (repo / "greg/other_feature.py").write_text("# feature\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add WO-0099 and feature")

    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo),
        "--base-ref", "main", "--branch", "feat/other", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 0
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo),
        "--base-ref", "main", "--branch", "feat/other", "--repo", "dababiyoda/uniimente-kernel",
        "--min-station", "S2",
    ]) == 0

    # (b) Modifying existing WO-0002.yaml on feat/other fails both gates.
    wo2_path = wo_dir / "WO-0002.yaml"
    wo2_path.write_text(wo2_path.read_text(encoding="utf-8") + "# unauthorized edit\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "tamper WO-0002")

    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo),
        "--base-ref", "main", "--branch", "feat/other", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo),
        "--base-ref", "main", "--branch", "feat/other", "--repo", "dababiyoda/uniimente-kernel",
        "--min-station", "S2",
    ]) == 1


def test_git_mv_body_to_mine_fails_locks_and_station_gate(tmp_path: Path):
    repo = tmp_path / "repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    (repo / "greg/body.py").write_text("# body\n", encoding="utf-8")
    (repo / "mine").mkdir()
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add body")

    _git_cmd(repo, "checkout", "-q", "-b", "feat/mv-body")
    _git_cmd(repo, "mv", "greg/body.py", "mine/body.py")
    _write_wo(wo_dir, "WO-8001", station="S2", branch="feat/mv-body", owned_paths=["mine"])
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "move body under mine")

    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo),
        "--base-ref", "main", "--branch", "feat/mv-body", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo),
        "--base-ref", "main", "--branch", "feat/mv-body", "--repo", "dababiyoda/uniimente-kernel",
        "--min-station", "S2",
    ]) == 1


def test_founder_only_paths_hard_refused_in_locks_and_station_gate(tmp_path: Path):
    # (a) Standard WO owning parent dir `policy` at S2 fails for policy/consequence_gate.py.
    d_policy = tmp_path / "d_policy"
    d_policy.mkdir()
    _write_wo(d_policy, "WO-9001", station="S2", authority_tier="Standard", branch="feat/p", owned_paths=["policy"])
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in check_work_order_locks.validate_work_orders(d_policy)[0])
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in check_station_gate.validate_station_gates(d_policy))
    assert any(
        "FOUNDER-ONLY PATH REFUSED" in e
        for e in check_work_order_locks.validate_diff_coverage(d_policy, ["policy/consequence_gate.py"], branch="feat/p")[0]
    )
    assert any(
        "FOUNDER-ONLY PATH REFUSED" in e
        for e in check_station_gate.validate_diff_station_gates(
            d_policy, ["policy/consequence_gate.py"], branch="feat/p", min_station="S2"
        )
    )

    # (b) Standard WO owning `constitution` fails.
    d_const = tmp_path / "d_const"
    d_const.mkdir()
    _write_wo(d_const, "WO-9002", station="S2", authority_tier="Standard", branch="feat/c", owned_paths=["constitution"])
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in check_work_order_locks.validate_work_orders(d_const)[0])
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in check_station_gate.validate_station_gates(d_const))

    # (c) Standard WO owning sibling `policy/other.py` passes cleanly.
    d_sib = tmp_path / "d_sib"
    d_sib.mkdir()
    _write_wo(d_sib, "WO-9003", station="S2", authority_tier="Standard", branch="feat/s", owned_paths=["policy/other.py"])
    assert check_work_order_locks.validate_work_orders(d_sib)[0] == []
    assert check_station_gate.validate_station_gates(d_sib) == []
    assert check_work_order_locks.validate_diff_coverage(d_sib, ["policy/other.py"], branch="feat/s")[0] == []
    assert check_station_gate.validate_diff_station_gates(
        d_sib, ["policy/other.py"], branch="feat/s", min_station="S2"
    ) == []

    # (d) Constitutional WO at S2 touching policy/consequence_gate.py fails --min-station S2 as unreviewed.
    d_c2 = tmp_path / "d_c2"
    d_c2.mkdir()
    _write_wo(
        d_c2, "WO-9004", station="S2", authority_tier="Constitutional", branch="feat/gate",
        owned_paths=["policy/consequence_gate.py"], author_session="founder-auth",
    )
    assert any(
        "FOUNDER-ONLY PATH REFUSED" in e
        for e in check_work_order_locks.validate_diff_coverage(d_c2, ["policy/consequence_gate.py"], branch="feat/gate")[0]
    )
    assert any(
        "FOUNDER-ONLY PATH REFUSED" in e
        for e in check_station_gate.validate_diff_station_gates(
            d_c2, ["policy/consequence_gate.py"], branch="feat/gate", min_station="S2"
        )
    )

    # (e) Session names are self-declared text, so even a Constitutional WO at S5/S6/DONE with 3 distinct
    # names is refused; only a founder signature unlocks (tests/unit/test_factory_gate_hardening.py).
    for st in ("S5", "S6", "DONE"):
        _write_wo(
            d_c2, "WO-9004", station=st, authority_tier="Constitutional", branch="feat/gate",
            owned_paths=["policy/consequence_gate.py"],
            author_session="session-a", red_team_session="session-b", verifier_session="session-c",
        )
        assert any(
            "FOUNDER-ONLY PATH REFUSED" in e
            for e in check_work_order_locks.validate_diff_coverage(d_c2, ["policy/consequence_gate.py"], branch="feat/gate")[0]
        )
        assert any(
            "FOUNDER-ONLY PATH REFUSED" in e
            for e in check_station_gate.validate_diff_station_gates(
                d_c2, ["policy/consequence_gate.py"], branch="feat/gate", min_station=st
            )
        )

    _write_wo(
        d_c2, "WO-9004", station="S5", authority_tier="Constitutional", branch="feat/gate",
        owned_paths=["policy/consequence_gate.py"],
        author_session="session-a", red_team_session="session-a\u200b", verifier_session="session-c",
    )
    assert any(
        "FOUNDER-ONLY PATH REFUSED" in e
        for e in check_work_order_locks.validate_diff_coverage(d_c2, ["policy/consequence_gate.py"], branch="feat/gate")[0]
    )
    assert any(
        "FOUNDER-ONLY PATH REFUSED" in e
        for e in check_station_gate.validate_diff_station_gates(
            d_c2, ["policy/consequence_gate.py"], branch="feat/gate", min_station="S5"
        )
    )


def test_select_tests_critical_path_stopping_mapping(tmp_path: Path):
    (tmp_path / "greg").mkdir()
    (tmp_path / "greg/body.py").write_text("# body\n", encoding="utf-8")
    (tmp_path / "greg/workers.py").write_text("# workers\n", encoding="utf-8")
    (tmp_path / "tests/unit").mkdir(parents=True)
    # Without test_greg_stopping.py on disk, it is not emitted.
    sel_absent, _ = select_tests_for_diff.select_tests(tmp_path, ["greg/body.py", "greg/workers.py"])
    assert "tests/unit/test_greg_stopping.py" not in sel_absent

    # Once present on disk, both greg/body.py and greg/workers.py select it.
    (tmp_path / "tests/unit/test_greg_stopping.py").write_text("def test_ok(): pass\n", encoding="utf-8")
    sel_body, _ = select_tests_for_diff.select_tests(tmp_path, ["greg/body.py"])
    sel_workers, _ = select_tests_for_diff.select_tests(tmp_path, ["greg/workers.py"])
    assert "tests/unit/test_greg_stopping.py" in sel_body
    assert "tests/unit/test_greg_stopping.py" in sel_workers


def test_check_private_leaks_unreadable_dirs_and_escaping_symlink_in_dir(tmp_path: Path):
    root = tmp_path / "repo"
    (root / "scripts/sub/locked2").mkdir(parents=True)
    (root / "scripts/locked_sub").mkdir(parents=True)
    (root / "locked_dir").mkdir(parents=True)
    dummy_tok = "token=" + "ghp_" + "123456789012345678901234\n"
    (root / "scripts/sub/locked2/leak.py").write_text(dummy_tok, encoding="utf-8")
    (root / "scripts/locked_sub/leak.py").write_text(dummy_tok, encoding="utf-8")
    (root / "locked_dir/secret.py").write_text(dummy_tok, encoding="utf-8")

    # Escaping symlink inside scanned dir must report escape instead of reading outside file.
    esc_root = tmp_path / "esc_repo"
    (esc_root / "scripts").mkdir(parents=True)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("token=" + "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2\n", encoding="utf-8")
    esc_link = esc_root / "scripts/escape_link.txt"
    esc_link.symlink_to(outside)
    esc_findings = check_private_leaks.scan_paths(esc_root, ["scripts"])
    assert any("scripts/escape_link.txt" in f and "path escapes repository root" in f for f in esc_findings)
    assert all("github_pat" not in f for f in esc_findings)
    esc_link.unlink()

    # Escaping directory symlink inside scanned dir must also report escape without walking outside.
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "ext.py").write_text("token=" + "ghp_" + "B1B2C3D4E5F6G7H8I9J0K1L2\n", encoding="utf-8")
    esc_dir_link = esc_root / "scripts/escape_dir"
    esc_dir_link.symlink_to(outside_dir)
    esc_dir_findings = check_private_leaks.scan_paths(esc_root, ["scripts"])
    assert any("scripts/escape_dir" in f and "path escapes repository root" in f for f in esc_dir_findings)
    assert all("github_pat" not in f for f in esc_dir_findings)
    esc_dir_link.unlink()

    # Unreadable directories (direct, nested, 2-level, under ".") fail closed when non-root.
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        locked_paths = [root / "locked_dir", root / "scripts/locked_sub", root / "scripts/sub/locked2"]
        for lp in locked_paths:
            lp.chmod(0o000)
        try:
            for scope, expected in [
                (["locked_dir"], "locked_dir"),
                (["scripts"], "scripts/locked_sub"),
                (["scripts"], "scripts/sub/locked2"),
                (["."], "locked_dir"),
            ]:
                findings = check_private_leaks.scan_paths(root, scope)
                assert any(expected in f and "unreadable path (PermissionError)" in f for f in findings), (
                    f"expected unreadable path finding for {expected} under {scope}, got {findings}"
                )
        finally:
            for lp in locked_paths:
                lp.chmod(0o755)


def test_check_private_leaks_base_ref_raw_whitespace_backslash_and_missing_non_delete(tmp_path: Path, capsys):
    root = tmp_path / "repo"
    root.mkdir()
    _init_git_repo(root)
    _git_cmd(root, "config", "core.quotepath", "true")

    dl = tmp_path / "dl.txt"
    dl.write_text("ZzAdvSyntheticAlpha\n", encoding="utf-8")

    for idx, fname in enumerate([" lead.py", "trail.py ", "foo\\bar.py"]):
        branch = f"feat/raw-{idx}"
        _git_cmd(root, "checkout", "-q", "-b", branch, "main")
        (root / fname).write_text("x = 'ZzAdvSyntheticAlpha'\n", encoding="utf-8")
        _git_cmd(root, "add", "--", fname)
        _git_cmd(root, "commit", "-q", "-m", f"add {fname!r}")
        rc = check_private_leaks.main(["--root", str(root), "--paths", "--base-ref", "main", "--denylist-file", str(dl)])
        out = capsys.readouterr().out
        assert rc == 1, f"expected rc=1 for {fname!r}, got {rc}: {out}"
        assert "external_denylist_term[1]" in out
        assert "ZzAdvSyntheticAlpha" not in out

    # Missing non-deleted file from --base-ref fails closed; deleted ("D") file is skipped cleanly.
    _git_cmd(root, "checkout", "-q", "-b", "feat/missing-non-d", "main")
    (root / "deleted.py").unlink()
    (root / "greg/kept.py").write_text("clean = 1\n", encoding="utf-8")
    _git_cmd(root, "add", "-A")
    _git_cmd(root, "commit", "-q", "-m", "delete old and add kept")
    (root / "greg/kept.py").unlink()
    rc_missing = check_private_leaks.main(["--root", str(root), "--paths", "--base-ref", "main", "--denylist-file", str(dl)])
    out_missing = capsys.readouterr().out
    assert rc_missing == 1
    assert "greg/kept.py" in out_missing and "missing changed file" in out_missing


def test_founder_only_casefold_symlink_typechange_and_escaping_wo(tmp_path: Path):
    # HIGH 1: Mixed-case founder-only paths refused in both cwl and csg (WO + diff).
    for idx, bad_path in enumerate([
        "Policy/Consequence_Gate.py",
        "POLICY/CONSEQUENCE_GATE.PY",
        "Constitution/ucl.md",
        ".GitHub/CODEOWNERS",
    ]):
        d = tmp_path / f"case_{idx}"
        d.mkdir()
        _write_wo(d, "WO-9101", station="S2", authority_tier="Standard", branch="feat/c", owned_paths=[bad_path])
        assert any("FOUNDER-ONLY PATH REFUSED" in e for e in check_work_order_locks.validate_work_orders(d)[0])
        assert any("FOUNDER-ONLY PATH REFUSED" in e for e in check_station_gate.validate_station_gates(d))
        assert any(
            "FOUNDER-ONLY PATH REFUSED" in e
            for e in check_work_order_locks.validate_diff_coverage(d, [bad_path], branch="feat/c")[0]
        )
        assert any(
            "FOUNDER-ONLY PATH REFUSED" in e
            for e in check_station_gate.validate_diff_station_gates(d, [bad_path], branch="feat/c", min_station="S2")
        )

    # HIGH 2A: New symlinks pointing to policy/consequence_gate.py and policy/.
    repo = tmp_path / "sym_repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    (repo / "policy").mkdir()
    (repo / "policy/consequence_gate.py").write_text("# gate\n", encoding="utf-8")
    (repo / "greg/body.py").write_text("# body\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add policy and body")

    _git_cmd(repo, "checkout", "-q", "-b", "feat/sym")
    (repo / "greg/innocent_link.py").symlink_to("../policy/consequence_gate.py")
    (repo / "my_pol").symlink_to("policy")
    _write_wo(
        wo_dir, "WO-9201", station="S2", authority_tier="Standard", branch="feat/sym",
        owned_paths=["greg/innocent_link.py", "my_pol"],
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add symlinks to founder-only")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/sym", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/sym", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1

    # HIGH 2B: Existing symlink dir my_pol/consequence_gate.py via --changed-files.
    _write_wo(
        wo_dir, "WO-9201", station="S2", authority_tier="Standard", branch="feat/sym",
        owned_paths=["my_pol/consequence_gate.py"],
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "update WO-9201 to my_pol/consequence_gate.py")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--changed-files", "my_pol/consequence_gate.py",
        "--branch", "feat/sym", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--changed-files", "my_pol/consequence_gate.py",
        "--branch", "feat/sym", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1

    # HIGH 2C: Typechange T replacing tracked greg/body.py with symlink to ../policy/consequence_gate.py.
    _git_cmd(repo, "checkout", "-q", "-b", "feat/typechange", "main")
    (repo / "greg/body.py").unlink()
    (repo / "greg/body.py").symlink_to("../policy/consequence_gate.py")
    wo_dir.mkdir(exist_ok=True)
    _write_wo(
        wo_dir, "WO-9202", station="S2", authority_tier="Standard", branch="feat/typechange",
        owned_paths=["greg/body.py"],
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "typechange body to gate symlink")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/typechange", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/typechange", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1

    # LOW 8: Symlinked WO-0099.yaml pointing outside repository root is refused.
    _git_cmd(repo, "checkout", "-q", "-b", "feat/sym-wo", "main")
    evil_wo = tmp_path / "evil_wo.yaml"
    _write_wo(tmp_path, "evil_wo", id="WO-0099", station="S2", branch="feat/sym-wo", owned_paths=["greg/old.py"])
    assert evil_wo.is_file()
    wo_dir.mkdir(exist_ok=True)
    (wo_dir / "WO-0099.yaml").symlink_to(evil_wo)
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "symlinked wo")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/sym-wo", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/sym-wo", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1


def test_base_ref_protects_existing_wo_from_hijack_and_mv_eviction(tmp_path: Path):
    repo = tmp_path / "repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    _write_wo(
        wo_dir, "WO-0002", station="S2", branch="factory/wave1-alignment-and-ci",
        owned_paths=["work_orders/WO-0002.yaml", "README.md"], author_session="wave1",
    )
    (repo / "README.md").write_text("# readme\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add WO-0002")

    # (a) Rewriting branch: inside WO-0002.yaml on feat/other fails both cwl and csg.
    _git_cmd(repo, "checkout", "-q", "-b", "feat/hijack", "main")
    wo2 = wo_dir / "WO-0002.yaml"
    wo2.write_text(
        wo2.read_text(encoding="utf-8").replace("factory/wave1-alignment-and-ci", "feat/hijack"),
        encoding="utf-8",
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "hijack WO-0002 branch")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/hijack", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/hijack", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1

    # (b) git mv WO-0002.yaml WO-0099.yaml + claiming old path in WO-0099.yaml fails both gates.
    _git_cmd(repo, "checkout", "-q", "-b", "feat/evict", "main")
    _git_cmd(repo, "mv", "work_orders/WO-0002.yaml", "work_orders/WO-0099.yaml")
    _write_wo(
        wo_dir, "WO-0099", station="S2", branch="feat/evict",
        owned_paths=["work_orders/WO-0002.yaml", "greg/other.py"], author_session="attacker",
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "evict WO-0002")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/evict", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/evict", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1

    # (c) Updating WO-0002.yaml on its own branch still passes cleanly.
    _git_cmd(repo, "checkout", "-q", "-b", "factory/wave1-alignment-and-ci", "main")
    _write_wo(
        wo_dir, "WO-0002", station="S3", branch="factory/wave1-alignment-and-ci",
        owned_paths=["work_orders/WO-0002.yaml", "README.md"],
        author_session="wave1", red_team_session="checker1",
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "advance WO-0002 to S3 on owning branch")
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "factory/wave1-alignment-and-ci", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 0
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "factory/wave1-alignment-and-ci", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S3",
    ]) == 0


def test_med4_med5_med6_low7_low8_hardening(tmp_path: Path):
    # MED 4: invalid paths ("." and "policy/sub/../consequence_gate.py") rejected at S1 and DONE in both cwl and csg.
    assert check_work_order_locks.matched_founder_only_paths(".") == list(check_work_order_locks.FOUNDER_ONLY_PATHS)
    assert "policy/consequence_gate.py" in check_work_order_locks.matched_founder_only_paths(
        "policy/sub/../consequence_gate.py"
    )
    for st in ("S1", "DONE"):
        for bad_op in (".", "policy/sub/../consequence_gate.py"):
            d = tmp_path / f"m4_{st}_{abs(hash(bad_op))}"
            d.mkdir()
            _write_wo(
                d, "WO-9301", station=st, authority_tier="Standard", owned_paths=[bad_op],
                author_session="a", red_team_session="b", verifier_session="c",
            )
            assert check_work_order_locks.validate_work_orders(d)[0]
            assert check_station_gate.validate_station_gates(d)

    # MED 5: normalized duplicate WO IDs collide in both cwl and csg.
    for idx, dup_id in enumerate(["wo-0002", "WO-0002 ", "WO-0002\u200b"]):
        d = tmp_path / f"m5_{idx}"
        d.mkdir()
        _write_wo(d, "WO-0002", station="S2", branch="feat/a", owned_paths=["greg/a.py"])
        _write_wo(d, "WO-0099", id=dup_id, station="S2", branch="feat/b", owned_paths=["greg/b.py"])
        cwl_errs, _ = check_work_order_locks.validate_work_orders(d)
        assert any("duplicate id" in e for e in cwl_errs)
        sc_errs, _, _ = check_work_order_locks.validate_new_work_order_self_cover(
            d, check_work_order_locks.load_work_orders(d), "work_orders/WO-0099.yaml",
            branch_clean="feat/b", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
        )
        assert any("duplicate id" in e for e in sc_errs)

    # MED 6: Constitutional S5 never unlocks a founder-only path at any floor; missing expires_utc fails too.
    d6 = tmp_path / "m6"
    d6.mkdir()
    _write_wo(
        d6, "WO-9401", station="S5", authority_tier="Constitutional", branch="feat/const",
        owned_paths=["policy/consequence_gate.py"],
        author_session="s-a", red_team_session="s-b", verifier_session="s-c",
    )
    for st in ("S5", "S6", "DONE"):
        assert any(
            "FOUNDER-ONLY PATH REFUSED" in e
            for e in check_station_gate.validate_diff_station_gates(
                d6, ["policy/consequence_gate.py"], branch="feat/const", min_station=st
            )
        )

    d6_nf = tmp_path / "m6_nf"
    d6_nf.mkdir()
    _write_wo(
        d6_nf, "WO-9402", station="S5", authority_tier="Constitutional", branch="feat/const-nf",
        owned_paths=["greg/const_non_founder.py"],
        author_session="s-a", red_team_session="s-b", verifier_session="s-c",
    )
    assert check_station_gate.validate_diff_station_gates(
        d6, ["policy/consequence_gate.py"], branch="feat/const", min_station="S5"
    )
    assert check_station_gate.validate_diff_station_gates(
        d6_nf, ["greg/const_non_founder.py"], branch="feat/const-nf", min_station="S6"
    )
    assert check_station_gate.validate_diff_station_gates(
        d6_nf, ["greg/const_non_founder.py"], branch="feat/const-nf", min_station="DONE"
    )

    p_no_exp = d6_nf / "WO-9402.yaml"
    data = yaml.safe_load(p_no_exp.read_text(encoding="utf-8"))
    del data["expires_utc"]
    p_no_exp.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    assert check_work_order_locks.main([
        "--dir", str(d6_nf), "--repo-root", str(tmp_path),
        "--changed-files", "greg/const_non_founder.py", "--branch", "feat/const-nf",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(d6_nf), "--repo-root", str(tmp_path),
        "--changed-files", "greg/const_non_founder.py", "--branch", "feat/const-nf", "--min-station", "S5",
    ]) == 1

    # LOW 7: invisible/blank fillers collapse and fail.
    for idx, filler in enumerate(["\u034f", "\u3164", "\u2800", "\u115f", "\u1160", "\uffa0"]):
        d7 = tmp_path / f"l7_{idx}"
        d7.mkdir()
        _write_wo(
            d7, "WO-9501", station="S6",
            author_session="builder-1", red_team_session=f"builder-1{filler}", verifier_session="other-3",
        )
        assert any("self-red-team" in e for e in check_station_gate.validate_station_gates(d7))
        _write_wo(
            d7, "WO-9501", station="S6",
            author_session=filler, red_team_session="rt", verifier_session="vf",
        )
        assert any("requires author_session" in e for e in check_station_gate.validate_station_gates(d7))

    # LOW 8: sync_fleet_contracts validates all target files before writing any.
    sdir = tmp_path / "sync_atomic"
    sdir.mkdir()
    agents_orig = "# Existing AGENTS\n"
    claude_bad = f"top\n{sync_fleet_contracts.BANNER_END}\nmid\n{sync_fleet_contracts.BANNER_START}\n"
    (sdir / "AGENTS.md").write_text(agents_orig, encoding="utf-8")
    (sdir / "CLAUDE.md").write_text(claude_bad, encoding="utf-8")
    with pytest.raises(ValueError):
        sync_fleet_contracts.sync_repo(sdir, "RAILSCOUT")
    assert (sdir / "AGENTS.md").read_text(encoding="utf-8") == agents_orig
    assert (sdir / "CLAUDE.md").read_text(encoding="utf-8") == claude_bad
    assert not (sdir / "GEMINI.md").exists()


def test_sync_fleet_contracts_rejects_symlinks_and_ruleset_caveat(tmp_path: Path):
    # Wording caveat for ruleset 30362853 (no "Permanently tag" overclaim).
    rendered = sync_fleet_contracts.render_contract("uniimente-kernel")
    assert "30362853" in rendered
    assert "Permanently tag" not in rendered

    # External symlink refused before touching any file or outside victim.
    ext_dir = tmp_path / "ext_case"
    ext_dir.mkdir()
    victim = tmp_path / "victim.md"
    victim.write_text("ORIGINAL VICTIM\n", encoding="utf-8")
    agents_orig = "# AGENTS\n"
    (ext_dir / "AGENTS.md").write_text(agents_orig, encoding="utf-8")
    (ext_dir / "GEMINI.md").symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        sync_fleet_contracts.sync_repo(ext_dir, "RAILSCOUT")
    assert victim.read_text(encoding="utf-8") == "ORIGINAL VICTIM\n"
    assert (ext_dir / "AGENTS.md").read_text(encoding="utf-8") == agents_orig
    assert not (ext_dir / "CLAUDE.md").exists()

    # Dangling external symlink refused without creating target.
    dang_dir = tmp_path / "dang_case"
    dang_dir.mkdir()
    dang_target = tmp_path / "must_not_exist.md"
    (dang_dir / "GEMINI.md").symlink_to(dang_target)
    with pytest.raises(ValueError, match="symlink"):
        sync_fleet_contracts.sync_repo(dang_dir, "RAILSCOUT")
    assert not dang_target.exists()
    assert not (dang_dir / "AGENTS.md").exists()

    # Internal symlink (GEMINI.md -> AGENTS.md) refused before writing AGENTS.md.
    int_dir = tmp_path / "int_case"
    int_dir.mkdir()
    (int_dir / "AGENTS.md").write_text(agents_orig, encoding="utf-8")
    (int_dir / "GEMINI.md").symlink_to(int_dir / "AGENTS.md")
    with pytest.raises(ValueError, match="symlink"):
        sync_fleet_contracts.sync_repo(int_dir, "RAILSCOUT")
    assert (int_dir / "AGENTS.md").read_text(encoding="utf-8") == agents_orig

    # Existing directory target refused atomically.
    dir_case = tmp_path / "dir_case"
    dir_case.mkdir()
    (dir_case / "GEMINI.md").mkdir()
    with pytest.raises(ValueError, match="regular file"):
        sync_fleet_contracts.sync_repo(dir_case, "RAILSCOUT")
    assert not (dir_case / "AGENTS.md").exists()

    # Symlinked intermediate parent directory refused.
    parent_case = tmp_path / "parent_case"
    parent_case.mkdir()
    out_sub = tmp_path / "out_sub"
    out_sub.mkdir()
    (parent_case / "sub").symlink_to(out_sub)
    with pytest.raises(ValueError, match="symlink parent"):
        sync_fleet_contracts.sync_repo(parent_case, "RAILSCOUT", filenames=("AGENTS.md", "sub/GEMINI.md"))
    assert not (parent_case / "AGENTS.md").exists()
    assert not (out_sub / "GEMINI.md").exists()

    # Unsafe target filenames rejected.
    for bad_fn in ("../escape.md", "/abs.md", "a\\b.md", "AGENTS.md "):
        with pytest.raises(ValueError):
            sync_fleet_contracts.sync_repo(parent_case, "RAILSCOUT", filenames=(bad_fn,))


def test_case_collision_hijack_of_base_work_order_refused(tmp_path: Path):
    assert check_work_order_locks.is_work_order_yaml_path("work_orders/wo-0002.yaml")
    assert check_work_order_locks.is_work_order_yaml_path("Work_Orders/WO-0002.YML")
    assert check_work_order_locks.path_covered_by("work_orders/wo-0002.yaml", "work_orders/WO-0002.yaml")
    assert check_work_order_locks.paths_overlap("work_orders/WO-0002.YAML", "work_orders/wo-0002.yaml")

    repo = tmp_path / "repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    _write_wo(
        wo_dir, "WO-0002", station="S2", branch="factory/wave1-alignment-and-ci",
        owned_paths=["work_orders/WO-0002.yaml", "README.md"], author_session="wave1",
    )
    (repo / "README.md").write_text("# readme\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "base WO-0002")

    # Attack: add WO-9999 claiming lowercase wo-0002.yaml + lowercase wo-0002.yaml claiming greg/evil.py.
    _git_cmd(repo, "checkout", "-q", "-b", "feat/case-hijack", "main")
    _write_wo(
        wo_dir, "WO-9999", station="S2", branch="feat/case-hijack",
        owned_paths=["work_orders/wo-0002.yaml"], author_session="attacker",
    )
    lower_wo = wo_dir / "wo-0002.yaml"
    _write_wo(
        wo_dir, "WO-0002-tmp", id="WO-0002", station="S2", branch="feat/case-hijack",
        owned_paths=["greg/evil.py"], author_session="attacker",
    )
    (wo_dir / "WO-0002-tmp.yaml").rename(lower_wo)
    (repo / "greg/evil.py").write_text("# evil\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "case collision hijack")

    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/case-hijack", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/case-hijack", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
    ]) == 1

    # Case-colliding base protection catches mismatch even on the owning branch itself.
    base_orders = check_work_order_locks.load_work_orders_from_git_ref(repo, "main")
    case_errs = check_work_order_locks.check_base_work_order_protection(
        base_orders, "work_orders/wo-0002.yaml",
        branch_clean="factory/wave1-alignment-and-ci",
        repo="dababiyoda/uniimente-kernel",
        now=datetime.now(timezone.utc),
    )
    assert any("CASE COLLISION" in e for e in case_errs)

    # Claiming lowercase work_orders/wo-0002.yaml alone collides with WO-0002.yaml lock.
    d_claim = tmp_path / "claim_case"
    d_claim.mkdir()
    _write_wo(d_claim, "WO-0002", station="S2", branch="b1", owned_paths=["work_orders/WO-0002.yaml"])
    _write_wo(d_claim, "WO-9999", station="S2", branch="b2", owned_paths=["work_orders/wo-0002.yaml"])
    errs_claim, _ = check_work_order_locks.validate_work_orders(d_claim)
    assert any("LOCK COLLISION" in e for e in errs_claim)


def test_raw_posix_path_spoofing_and_invalid_repo_paths_rejected(tmp_path: Path):
    for bad in (
        "/abs", "a\\b", "C:\\Windows", "C:/foo", "C:rel",
        "a//b", "greg/", "./a.py", "a/./b.py", "a/../b.py",
        " lead.py", "trail.py ", "a\nb.py", "a\rb.py", "a\tb.py", "a\x00b.py", "a\x7fb.py",
    ):
        assert check_work_order_locks.is_invalid_repo_path(bad), f"expected invalid: {bad!r}"

    assert not check_work_order_locks.path_covered_by("scripts\\allowed.py", "scripts/allowed.py")
    assert not check_work_order_locks.path_covered_by(" scripts/allowed.py", "scripts/allowed.py")
    assert not check_work_order_locks.path_covered_by("scripts/allowed.py\n", "scripts/allowed.py")

    # Invalid owned_paths rejected across S1..S6 and DONE in both cwl and csg.
    for st in ("S1", "S2", "S6", "DONE"):
        for idx, bad_op in enumerate(("a\\b", "/abs", "C:\\Windows")):
            d = tmp_path / f"bad_op_{st}_{idx}"
            d.mkdir()
            _write_wo(
                d, "WO-9601", station=st, owned_paths=[bad_op],
                author_session="alice", red_team_session="bob", verifier_session="carol",
            )
            assert check_work_order_locks.validate_work_orders(d)[0]
            assert check_station_gate.validate_station_gates(d)

    # All 5 spoofed POSIX filenames fail both cwl and csg in real git diffs and direct APIs.
    spoof_names = [
        "scripts\\allowed.py",
        " scripts/allowed.py",
        "scripts/allowed.py ",
        "scripts/allowed.py\n",
        "scripts/allowed.py\t",
    ]
    repo = tmp_path / "repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    (repo / "scripts").mkdir()
    _write_wo(
        wo_dir, "WO-0010", station="S2", branch="feat/raw",
        owned_paths=["scripts/allowed.py"], author_session="alice",
    )
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add WO-0010")

    for idx, fname in enumerate(spoof_names):
        br = f"feat/spoof-{idx}"
        _git_cmd(repo, "checkout", "-q", "-b", br, "main")
        (repo / fname).parent.mkdir(parents=True, exist_ok=True)
        (repo / fname).write_text("# spoof\n", encoding="utf-8")
        _git_cmd(repo, "add", "--", fname)
        _git_cmd(repo, "commit", "-q", "-m", f"add spoof {idx}")
        assert fname in check_work_order_locks.get_changed_files_from_git(repo, "main")
        assert check_work_order_locks.main([
            "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
            "--branch", "feat/raw", "--repo", "dababiyoda/uniimente-kernel",
        ]) == 1
        assert check_station_gate.main([
            "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
            "--branch", "feat/raw", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
        ]) == 1
        assert check_work_order_locks.validate_diff_coverage(wo_dir, [fname], branch="feat/raw")[0]
        assert check_station_gate.validate_diff_station_gates(wo_dir, [fname], branch="feat/raw", min_station="S2")


def test_duplicate_normalized_wo_id_sorting_before_target_blocked(tmp_path: Path):
    for idx, dup_id in enumerate(["WO-0002\u200b", "\uff37\uff2f-0002", "WO-0002\ufe0f", "WO-0002"]):
        repo = tmp_path / f"dup_{idx}"
        wo_dir = repo / "work_orders"
        wo_dir.mkdir(parents=True)
        _init_git_repo(repo)
        _write_wo(
            wo_dir, "WO-0002", station="S2", branch="feat/base",
            owned_paths=["greg/a.py"], author_session="alice",
        )
        _git_cmd(repo, "add", "-A")
        _git_cmd(repo, "commit", "-q", "-m", "base WO-0002")

        _git_cmd(repo, "checkout", "-q", "-b", "feat/dup", "main")
        _write_wo(
            wo_dir, "WO-0000", id=dup_id, station="S2", branch="feat/dup",
            owned_paths=["greg/b.py"], author_session="bob",
        )
        _git_cmd(repo, "add", "-A")
        _git_cmd(repo, "commit", "-q", "-m", "add WO-0000 dup")

        # Diff-only cwl and csg must both fail even when WO-0000 sorts before WO-0002.
        assert check_work_order_locks.main([
            "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
            "--branch", "feat/dup", "--repo", "dababiyoda/uniimente-kernel",
        ]) == 1
        assert check_station_gate.main([
            "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
            "--branch", "feat/dup", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
        ]) == 1
        # --verify-all must also fail in both cwl and csg.
        assert check_work_order_locks.main(["--dir", str(wo_dir), "--verify-all"]) == 1
        assert check_station_gate.main(["--dir", str(wo_dir), "--verify-all"]) == 1


def test_private_leaks_symlink_chain_bom_and_filename_canary(tmp_path: Path, capsys):
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    _init_git_repo(root)

    outside_clean = tmp_path / "outside_clean.txt"
    outside_clean.write_text("totally clean\n", encoding="utf-8")
    outside_secret = tmp_path / "outside_secret.txt"
    outside_secret.write_text("token=" + "ghp_" + "C1C2C3C4C5C6C7C8C9D0E1F2\n", encoding="utf-8")
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (outside_dir / "clean.txt").write_text("clean\n", encoding="utf-8")

    # Direct clean symlink, chained symlink, and symlinked parent dir all fail with escape error.
    (root / "docs/sym_clean.md").symlink_to(outside_clean)
    (root / "docs/sym2.md").symlink_to(outside_secret)
    (root / "docs/sym1.md").symlink_to(root / "docs/sym2.md")
    (root / "symdir").symlink_to(outside_dir)

    for rel in ("docs/sym_clean.md", "docs/sym1.md", "symdir/clean.txt"):
        findings = check_private_leaks.scan_paths(root, [rel])
        assert any("escapes repository root" in f for f in findings), (rel, findings)
        assert all("github_pat" not in f for f in findings)

    # Direct symlink supplied via --base-ref fails with escape error.
    _git_cmd(root, "checkout", "-q", "-b", "feat/sym-esc", "main")
    _git_cmd(root, "add", "docs/sym_clean.md")
    _git_cmd(root, "commit", "-q", "-m", "add escaping symlink")
    rc_sym = check_private_leaks.main(["--root", str(root), "--paths", "--base-ref", "main"])
    assert rc_sym == 1
    assert "escapes repository root" in capsys.readouterr().out

    # Clean up symlinks for BOM and filename-canary tests.
    (root / "docs/sym_clean.md").unlink()
    (root / "docs/sym1.md").unlink()
    (root / "docs/sym2.md").unlink()
    (root / "symdir").unlink()

    dl = tmp_path / "dl.txt"
    dl.write_text("^SYNTH_CANARY_TOKEN_XYZ\n", encoding="utf-8")

    # UTF-8 BOM-prefixed canary matches ^-anchored regex.
    bom_file = root / "bom_anchored.md"
    bom_file.write_bytes("\ufeffSYNTH_CANARY_TOKEN_XYZ\n".encode("utf-8"))
    rc_bom = check_private_leaks.main(["--root", str(root), "--paths", "bom_anchored.md", "--denylist-file", str(dl)])
    out_bom = capsys.readouterr().out
    assert rc_bom == 1
    assert "external_denylist_term[1]" in out_bom
    assert "SYNTH_CANARY_TOKEN_XYZ" not in out_bom
    bom_file.unlink()

    # Filename-only canary on rename and binary filename caught without echoing canary.
    _git_cmd(root, "checkout", "-q", "-b", "feat/rename-canary", "main")
    (root / "orig.md").write_text("harmless text\n", encoding="utf-8")
    _git_cmd(root, "add", "orig.md")
    _git_cmd(root, "commit", "-q", "-m", "add orig")
    _git_cmd(root, "checkout", "-q", "-b", "feat/rename-canary-2")
    _git_cmd(root, "mv", "orig.md", "SYNTH_CANARY_TOKEN_XYZ.md")
    (root / "SYNTH_CANARY_TOKEN_XYZ.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _git_cmd(root, "add", "-A")
    _git_cmd(root, "commit", "-q", "-m", "rename to canary")
    rc_ren = check_private_leaks.main([
        "--root", str(root), "--paths", "--base-ref", "feat/rename-canary", "--denylist-file", str(dl),
    ])
    out_ren = capsys.readouterr().out
    assert rc_ren == 1
    assert "external_denylist_term[1]" in out_ren
    assert "SYNTH_CANARY_TOKEN_XYZ" not in out_ren
    assert out_ren.count("external_denylist_term[1]") == 2

    # Secret pattern in filename caught without echoing secret.
    fake_tok = "ghp_" + "D1E2F3G4H5I6J7K8L9M0N1O2"
    tok_file = root / f"{fake_tok}.txt"
    tok_file.write_text("ok\n", encoding="utf-8")
    findings_tok = check_private_leaks.scan_paths(root, [tok_file.name])
    assert any("github_pat" in f for f in findings_tok)
    assert all(fake_tok not in f for f in findings_tok)


def test_strict_ascii_allowlists_repo_wo_id_and_session_id(tmp_path: Path):
    # _norm_repo and _norm_session collapse invisible/variation-selector/Mn/Zs/fullwidth variants.
    spoof_chars = ["\u200b", "\ufe0f", "\ufe0e", "\u180b", "\u180f", "\U000e0100", "\u00a0", "\u200a"]
    for ch in spoof_chars:
        assert check_work_order_locks._norm_repo(f"dababiyoda/uniimente{ch}-kernel") == "dababiyoda/uniimente-kernel"
        assert check_work_order_locks._norm_session(f"builder{ch}-1") == "builder-1"
        assert not check_work_order_locks.is_valid_repo_slug(f"dababiyoda/uniimente{ch}-kernel")
        assert not check_work_order_locks.is_valid_wo_id(f"WO-0002{ch}")
        assert not check_work_order_locks.is_valid_session_id(f"builder{ch}-1")
    # Combining acute (\u0301) is stripped on non-composable chars and rejected outright by ASCII allowlists.
    assert check_work_order_locks._norm_session("builder-1\u0301") == "builder-1"
    assert not check_work_order_locks.is_valid_session_id("builder-1\u0301")
    assert not check_work_order_locks.is_valid_repo_slug("dababiyoda/uniimente\u0301-kernel")
    assert not check_work_order_locks.is_valid_wo_id("WO-0002\u0301")
    # NFC/NFD equivalence still collapses for duplicate/self-review checks while failing ASCII allowlist.
    assert check_work_order_locks._norm_session("caf\u00e9") == check_work_order_locks._norm_session("cafe\u0301")

    assert not check_work_order_locks.is_valid_session_id("agent a")
    assert not check_work_order_locks.is_valid_session_id("\u0430lice")  # Cyrillic homoglyph
    assert not check_work_order_locks.is_valid_repo_slug("dababiyoda/uniimente-kernel\n")
    assert not check_work_order_locks.is_valid_wo_id("WO-0002\n")
    assert check_work_order_locks.is_valid_wo_id("WO-0003a")
    assert check_work_order_locks.is_valid_session_id("claude-code:session_01AbC")

    # Repo invisible-filler collision fails cwl --verify-all with both invalid repo and LOCK COLLISION.
    d_repo = tmp_path / "repo_spoof"
    d_repo.mkdir()
    _write_wo(d_repo, "WO-9701", station="S3", repo="dababiyoda/uniimente-kernel", owned_paths=["greg/a.py"],
              author_session="a", red_team_session="b")
    _write_wo(d_repo, "WO-9702", station="S3", repo="dababiyoda/uniimente\u200b-kernel", owned_paths=["greg/a.py"],
              author_session="c", red_team_session="d")
    r_errs, _ = check_work_order_locks.validate_work_orders(d_repo)
    assert any("invalid repo" in e for e in r_errs)
    assert any("LOCK COLLISION" in e for e in r_errs)
    assert check_station_gate.validate_station_gates(d_repo)
    assert check_work_order_locks.main(["--dir", str(d_repo), "--repo", "dababiyoda/uniimente\u200b-kernel"]) == 1
    assert check_station_gate.main(["--dir", str(d_repo), "--repo", "dababiyoda/uniimente\u200b-kernel"]) == 1

    # Standalone variation-selector session ID rejected in both cwl and csg even with no collision.
    d_vs = tmp_path / "vs_session"
    d_vs.mkdir()
    _write_wo(
        d_vs, "WO-9703", station="S6",
        author_session="alice", red_team_session="bob\ufe0f", verifier_session="carol",
    )
    assert any("invalid red_team_session" in e for e in check_work_order_locks.validate_work_orders(d_vs)[0])
    assert any("invalid red_team_session" in e for e in check_station_gate.validate_station_gates(d_vs))

    # Variation-selector spoof of author_session also triggers self-red-team collision.
    _write_wo(
        d_vs, "WO-9703", station="S6",
        author_session="alice", red_team_session="alice\U000e0100", verifier_session="carol",
    )
    csg_errs = check_station_gate.validate_station_gates(d_vs)
    assert any("invalid red_team_session" in e for e in csg_errs)
    assert any("self-red-team" in e for e in csg_errs)


def test_schema_field_types_and_non_emptiness_enforced(tmp_path: Path):
    bad_overrides = [
        {"title": ""},
        {"milestone": "   "},
        {"base_ref": ""},
        {"product_delta": ""},
        {"acceptance_commands": "bogus"},
        {"acceptance_commands": []},
        {"acceptance_commands": [""]},
        {"alchemy_checked": "bogus"},
        {"updated_utc": 12345},
    ]
    for idx, ov in enumerate(bad_overrides):
        d = tmp_path / f"schema_{idx}"
        d.mkdir()
        _write_wo(
            d, "WO-9801", station="S5", authority_tier="Constitutional", branch="feat/const",
            owned_paths=["greg/const_schema.py"],
            author_session="s-a", red_team_session="s-b", verifier_session="s-c",
            **ov,
        )
        assert check_work_order_locks.validate_work_orders(d)[0], f"expected cwl error for {ov}"
        assert check_work_order_locks.validate_diff_coverage(
            d, ["greg/const_schema.py"], branch="feat/const"
        )[0], f"expected cwl schema diff refusal for {ov}"
        assert check_station_gate.validate_diff_station_gates(
            d, ["greg/const_schema.py"], branch="feat/const", min_station="S5"
        ), f"expected csg schema diff refusal for {ov}"
        # Even with founder-only paths, the specific schema error is STILL emitted alongside refusal.
        d_fo = tmp_path / f"schema_fo_{idx}"
        d_fo.mkdir()
        _write_wo(
            d_fo, "WO-9801", station="S5", authority_tier="Constitutional", branch="feat/const",
            owned_paths=["policy/consequence_gate.py"],
            author_session="s-a", red_team_session="s-b", verifier_session="s-c",
            **ov,
        )
        cwl_fo_errs = check_work_order_locks.validate_diff_coverage(
            d_fo, ["policy/consequence_gate.py"], branch="feat/const"
        )[0]
        csg_fo_errs = check_station_gate.validate_diff_station_gates(
            d_fo, ["policy/consequence_gate.py"], branch="feat/const", min_station="S5"
        )
        field_key = next(iter(ov))
        assert any(field_key in e for e in cwl_fo_errs), (ov, cwl_fo_errs)
        assert any(field_key in e for e in csg_fo_errs), (ov, csg_fo_errs)
        assert any("FOUNDER-ONLY PATH REFUSED" in e for e in cwl_fo_errs)
        assert any("FOUNDER-ONLY PATH REFUSED" in e for e in csg_fo_errs)


def test_expired_s2_fails_closed_for_collisions_and_diff_cover(tmp_path: Path):
    past = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat()
    d = tmp_path / "exp_s2"
    d.mkdir()
    _write_wo(d, "WO-9901", station="S2", branch="feat/exp", owned_paths=["greg/exp.py"], expires_utc=past)

    # Expired S2 refuses covering diffs for its own branch on both cwl and csg.
    cwl_own, _ = check_work_order_locks.validate_diff_coverage(d, ["greg/exp.py"], branch="feat/exp")
    assert any("EXPIRED S2 WORK ORDER" in e for e in cwl_own)
    csg_own = check_station_gate.validate_diff_station_gates(d, ["greg/exp.py"], branch="feat/exp", min_station="S2")
    assert any("EXPIRED S2 WORK ORDER" in e for e in csg_own)

    # Expired S2 still blocks another branch (lock retained until explicitly released).
    cwl_other, _ = check_work_order_locks.validate_diff_coverage(d, ["greg/exp.py"], branch="feat/other")
    assert any("BRANCH LOCK COLLISION" in e for e in cwl_other)

    # Expired S2 in base_orders still blocks edits/evictions from another branch.
    base_orders = {"work_orders/WO-9901.yaml": yaml.safe_load((d / "WO-9901.yaml").read_text(encoding="utf-8"))}
    base_errs = check_work_order_locks.check_base_work_order_protection(
        base_orders, "work_orders/WO-9901.yaml",
        branch_clean="feat/other", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
    )
    assert any("BASE WORK ORDER LOCK COLLISION" in e for e in base_errs)

    # Newly added already-expired S2 WO fails self-cover.
    sc_errs, _, _ = check_work_order_locks.validate_new_work_order_self_cover(
        d, check_work_order_locks.load_work_orders(d), "work_orders/WO-9901.yaml",
        branch_clean="feat/exp", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
    )
    assert any("EXPIRED S2 WORK ORDER" in e for e in sc_errs)


def test_shadow_work_orders_dir_and_symlink_dir_refused(tmp_path: Path):
    # (a) Same-PR canonical work_orders/WO-9999.yaml + shadow WORK_ORDERS/WO-9999.yaml fails cwl & csg.
    repo = tmp_path / "shadow_repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    _write_wo(wo_dir, "WO-0002", station="S2", branch="feat/base", owned_paths=["greg/base.py"])
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "base WO-0002")

    _git_cmd(repo, "checkout", "-q", "-b", "feat/shadow", "main")
    _write_wo(
        wo_dir, "WO-9999", station="S5", branch="feat/shadow", owned_paths=["greg/ok.py"],
        author_session="alice", red_team_session="bob", verifier_session="carol",
    )
    (repo / "greg/ok.py").write_text("# ok\n", encoding="utf-8")
    shadow_dir = repo / "WORK_ORDERS"
    shadow_dir.mkdir()
    (shadow_dir / "WO-9999.yaml").write_text("id: WO-0002\nstation: S5\nowned_paths: [constitution]\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add shadow WORK_ORDERS dir")

    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/shadow", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_work_order_locks.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--verify-all", "--base-ref", "main",
        "--branch", "feat/shadow", "--repo", "dababiyoda/uniimente-kernel",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
        "--branch", "feat/shadow", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S5",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(wo_dir), "--repo-root", str(repo), "--verify-all", "--base-ref", "main",
        "--branch", "feat/shadow", "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S5",
    ]) == 1

    # Direct API refuses non-canonical parent/filename in self-cover even if shadow dir is not on disk.
    sc_errs, _, _ = check_work_order_locks.validate_new_work_order_self_cover(
        wo_dir, [], "Work_Orders/WO-9999.yaml",
        branch_clean="feat/shadow", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
    )
    assert any("canonical" in e for e in sc_errs)
    for bad_rel in ("work_orders/wo-9999.yaml", "work_orders/WO-9999.yml"):
        sc_bad, _, _ = check_work_order_locks.validate_new_work_order_self_cover(
            wo_dir, [], bad_rel,
            branch_clean="feat/shadow", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
        )
        assert any("canonical" in e for e in sc_bad)

    # (b) Shadow Work_Orders/WO-9999.yaml symlink also fails.
    (shadow_dir / "WO-9999.yaml").unlink()
    (shadow_dir / "WO-9999.yaml").symlink_to("../greg/old.py")
    with pytest.raises(ValueError, match="case-colliding Work Orders directory"):
        check_work_order_locks.load_work_orders(wo_dir, repo_root=repo)

    # Clean shadow dir and test API non-canonical diff path rejection (even without shadow dir on disk).
    (shadow_dir / "WO-9999.yaml").unlink()
    shadow_dir.rmdir()
    _write_wo(wo_dir, "WO-9998", station="S2", branch="feat/shadow", owned_paths=["work_orders/WO-9998.yaml"])
    assert any(
        "NON-CANONICAL" in e
        for e in check_work_order_locks.validate_diff_coverage(
            wo_dir, ["WORK_ORDERS/WO-9998.yaml"], branch="feat/shadow", repo_root=repo
        )[0]
    )
    assert any(
        "NON-CANONICAL" in e
        for e in check_station_gate.validate_diff_station_gates(
            wo_dir, ["WORK_ORDERS/WO-9998.yaml"], branch="feat/shadow", repo_root=repo, min_station="S2"
        )
    )
    assert any(
        "NON-CANONICAL" in e
        for e in check_work_order_locks.validate_diff_coverage(
            wo_dir, ["work_orders/wo-9998.yaml"], branch="feat/shadow", repo_root=repo
        )[0]
    )

    # (c) Case-colliding non-WO sibling files inside work_orders/ refused.
    (wo_dir / "README.md").write_text("a\n", encoding="utf-8")
    (wo_dir / "readme.md").write_text("b\n", encoding="utf-8")
    with pytest.raises(ValueError, match="case-colliding"):
        check_work_order_locks.load_work_orders(wo_dir, repo_root=repo)

    # (d) Symlinked work_orders/ dir pointing outside repo refused in cwl, csg, and git base-ref loader.
    ext_wo = tmp_path / "ext_wo"
    ext_wo.mkdir()
    _write_wo(
        ext_wo, "WO-0001", station="S5", branch="wo/evil", owned_paths=["evil.py"],
        author_session="alice", red_team_session="bob", verifier_session="carol",
    )
    sym_repo = tmp_path / "sym_wo_repo"
    sym_repo.mkdir()
    _init_git_repo(sym_repo)
    (sym_repo / "work_orders").symlink_to(ext_wo)
    _git_cmd(sym_repo, "add", "work_orders")
    _git_cmd(sym_repo, "commit", "-q", "-m", "symlink work_orders dir")
    _git_cmd(sym_repo, "checkout", "-q", "-b", "wo/evil")
    (sym_repo / "evil.py").write_text("# evil\n", encoding="utf-8")
    _git_cmd(sym_repo, "add", "evil.py")
    _git_cmd(sym_repo, "commit", "-q", "-m", "edit evil")

    with pytest.raises(ValueError, match="symlinked Work Order directory"):
        check_work_order_locks.load_work_orders(sym_repo / "work_orders", repo_root=sym_repo)
    with pytest.raises(RuntimeError, match="symlinked Work Orders directory"):
        check_work_order_locks.load_work_orders_from_git_ref(sym_repo, "HEAD~1")
    assert check_work_order_locks.main([
        "--dir", str(sym_repo / "work_orders"), "--repo-root", str(sym_repo),
        "--base-ref", "HEAD~1", "--branch", "wo/evil", "--verify-all",
    ]) == 1
    assert check_station_gate.main([
        "--dir", str(sym_repo / "work_orders"), "--repo-root", str(sym_repo),
        "--base-ref", "HEAD~1", "--branch", "wo/evil", "--min-station", "S5", "--verify-all",
    ]) == 1

    # (e) Pre-existing base_ref WORK_ORDERS/WO-0002.yaml caught by load_work_orders_from_git_ref.
    base_up_repo = tmp_path / "base_up_repo"
    (base_up_repo / "WORK_ORDERS").mkdir(parents=True)
    _init_git_repo(base_up_repo)
    _write_wo(base_up_repo / "WORK_ORDERS", "WO-0002", station="S2", branch="feat/base", owned_paths=["greg/old.py"])
    _git_cmd(base_up_repo, "add", "-A")
    _git_cmd(base_up_repo, "commit", "-q", "-m", "base uppercase WORK_ORDERS")
    with pytest.raises(RuntimeError, match="case-colliding Work Orders directory"):
        check_work_order_locks.load_work_orders_from_git_ref(base_up_repo, "HEAD")


def test_parse_utc_strict_rfc3339(tmp_path: Path):
    assert check_work_order_locks.parse_utc("2026-12-25T15:56:00Z") == datetime(2026, 12, 25, 15, 56, tzinfo=timezone.utc)
    assert check_work_order_locks.parse_utc("2026-12-25T17:56:00+02:00") == datetime(2026, 12, 25, 15, 56, tzinfo=timezone.utc)
    assert check_work_order_locks.parse_utc("2026-12-25T15:56:00.123456+00:00") is not None

    bad_dates = [
        "2099-01-01",
        "2099-12-25T12:00:00",
        "2099-01-01 12:00:00",
        "2099-W01-1",
        "20990101",
        "2099-01-01T12:00:00+24:00",
        "2099-01-01T12:00:00+00:60",
        "2026-02-30T00:00:00Z",
        "2099-01-01T00:00:00z",
        "\u0662\u0660\u0669\u0669-01-01T00:00:00Z",
    ]
    for bad in bad_dates:
        assert check_work_order_locks.parse_utc(bad) is None, f"expected None for {bad!r}"

    for idx, bad_exp in enumerate(("2099-01-01", "2099-12-25T12:00:00", "2099-W01-1", "20990101")):
        d = tmp_path / f"naive_{idx}"
        d.mkdir()
        _write_wo(d, "WO-9910", station="S2", branch="feat/n", owned_paths=["greg/n.py"], expires_utc=bad_exp)
        assert check_work_order_locks.validate_work_orders(d)[0]
        assert check_work_order_locks.validate_diff_coverage(d, ["greg/n.py"], branch="feat/n")[0]
        assert check_station_gate.validate_station_gates(d)
        assert check_station_gate.validate_diff_station_gates(d, ["greg/n.py"], branch="feat/n", min_station="S2")

    d_const = tmp_path / "naive_const"
    d_const.mkdir()
    _write_wo(
        d_const, "WO-9911", station="S5", authority_tier="Constitutional", branch="feat/c",
        owned_paths=["greg/const_ts.py"], author_session="a", red_team_session="b", verifier_session="c",
        updated_utc="2026-12-24", expires_utc="2099-01-01",
    )
    cwl_ts_errs = check_work_order_locks.validate_diff_coverage(d_const, ["greg/const_ts.py"], branch="feat/c")[0]
    assert any("updated_utc" in e for e in cwl_ts_errs)
    assert any("expires_utc" in e for e in cwl_ts_errs)

    d_const_fo = tmp_path / "naive_const_fo"
    d_const_fo.mkdir()
    _write_wo(
        d_const_fo, "WO-9911", station="S5", authority_tier="Constitutional", branch="feat/c",
        owned_paths=["constitution/a.ucl"], author_session="a", red_team_session="b", verifier_session="c",
        updated_utc="2026-12-24", expires_utc="2099-01-01",
    )
    cwl_fo_ts = check_work_order_locks.validate_diff_coverage(d_const_fo, ["constitution/a.ucl"], branch="feat/c")[0]
    assert any("updated_utc" in e for e in cwl_fo_ts)
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in cwl_fo_ts)


def test_invisible_text_fields_and_strict_branch_allowlist(tmp_path: Path):
    assert check_work_order_locks._is_nonempty_clean_str("Dec 24 - aligned cafe\u0301")
    for bad_txt in ("\u200b", "\ufeff", "\u180e", "\u2800", "\u3164", "\U000e0100", "Test\u200bWO", "\u0301", "\u00a0"):
        assert not check_work_order_locks._is_nonempty_clean_str(bad_txt), f"expected False for {bad_txt!r}"

    assert check_work_order_locks.is_valid_branch_name("factory/wave1-alignment-and-ci")
    assert check_work_order_locks.is_valid_branch_name("wo/WO-0001-fix")
    for bad_br in (
        "", "foo bar", "feat/wo-0002 ", "feat/\u200bx", "feat/caf\u00e9",
        "a..b", "a@{b", "a~b", "a^b", "a:b", "a?b", "a*b", "a[b", "a\\b",
        "/lead", "trail/", "a//b", "a/b.lock", ".hidden", "a/.b", "@",
    ):
        assert not check_work_order_locks.is_valid_branch_name(bad_br), f"expected invalid branch {bad_br!r}"

    d = tmp_path / "inv_const"
    d.mkdir()
    _write_wo(
        d, "WO-9920", station="S5", authority_tier="Constitutional", branch="feat/\u200bconst",
        title="\u200b", milestone="\u2800", base_ref="\u3164", product_delta="\ufeff",
        acceptance_commands=["\u180e"], alchemy_checked=["\U000e0100"],
        owned_paths=["greg/const_inv.py"], author_session="a", red_team_session="b", verifier_session="c",
    )
    inv_errs = check_work_order_locks.validate_work_orders(d)[0]
    assert any("title" in e for e in inv_errs)
    assert any("branch" in e for e in inv_errs)
    assert any("title" in e for e in check_work_order_locks.validate_diff_coverage(d, ["greg/const_inv.py"], branch="feat/\u200bconst")[0])
    assert any("title" in e for e in check_station_gate.validate_station_gates(d))

    d_sp = tmp_path / "br_space"
    d_sp.mkdir()
    _write_wo(d_sp, "WO-9921", station="S2", branch="feat/wo-0002 ", owned_paths=["greg/s.py"])
    assert check_work_order_locks.validate_work_orders(d_sp)[0]
    assert check_station_gate.validate_station_gates(d_sp)


def test_csg_standalone_and_cwl_diffonly_schema_parity(tmp_path: Path):
    # Invalid/lowercase authority_tier at S5..DONE with zero reviewers fails standalone csg.
    for idx, bad_tier in enumerate(("standard", "constitutional", "lightweight", "Bogus")):
        d = tmp_path / f"tier_{idx}"
        d.mkdir()
        _write_wo(
            d, "WO-9930", station="S5", authority_tier=bad_tier, branch="feat/t",
            owned_paths=["greg/t.py"], author_session="", red_team_session="", verifier_session="",
        )
        assert check_station_gate.validate_station_gates(d), f"expected csg error for tier={bad_tier!r}"
        assert check_station_gate.validate_diff_station_gates(d, ["greg/t.py"], branch="feat/t", min_station="S5")
        assert check_work_order_locks.validate_diff_coverage(d, ["greg/t.py"], branch="feat/t")[0]

    # Missing required fields fail standalone csg.
    for key in ("id", "repo", "title", "acceptance_commands", "owned_paths"):
        d = tmp_path / f"miss_{key}"
        d.mkdir()
        p = _write_wo(d, "WO-9931", station="S2", branch="feat/m", owned_paths=["greg/m.py"])
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        del data[key]
        p.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
        assert check_station_gate.validate_station_gates(d), f"expected csg error for missing {key}"

    # Null author_session at S2 and S3 fails standalone csg.
    for st in ("S2", "S3"):
        d = tmp_path / f"null_{st}"
        d.mkdir()
        _write_wo(d, "WO-9932", station=st, branch="feat/null", owned_paths=["greg/n.py"], author_session=None)
        assert check_station_gate.validate_station_gates(d)
        assert check_station_gate.validate_diff_station_gates(d, ["greg/n.py"], branch="feat/null", min_station="S2")

    # cwl diff-only (without --verify-all) rejects invalid covering WO schema fields.
    for idx, ov in enumerate(({"title": ""}, {"author_session": ""}, {"lane": "bogus"}, {"authority_tier": "bogus"})):
        d = tmp_path / f"diffonly_{idx}"
        d.mkdir()
        _write_wo(d, "WO-9933", station="S2", branch="feat/d", owned_paths=["greg/d.py"], **ov)
        assert check_work_order_locks.validate_diff_coverage(d, ["greg/d.py"], branch="feat/d")[0]

    # Unhashable YAML values fail cleanly without TypeError.
    d_unhash = tmp_path / "unhash"
    d_unhash.mkdir()
    _write_wo(d_unhash, "WO-9934", lane=["core"], station=["S2"], authority_tier=["Standard"])
    assert check_work_order_locks.validate_work_orders(d_unhash)[0]
    assert check_station_gate.validate_station_gates(d_unhash)


def test_duplicate_yaml_mapping_keys_rejected(tmp_path: Path):
    dup_yaml = (
        "id: WO-9999\n"
        "id: WO-0002\n"
        "station: S1\n"
        "station: S5\n"
        "owned_paths: [constitution]\n"
        "owned_paths: [greg/base.py]\n"
        "authority_tier: Constitutional\n"
        "authority_tier: Standard\n"
    )
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
        check_work_order_locks.load_yaml_unique(dup_yaml)
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
        check_work_order_locks.load_yaml_unique("outer:\n  a: 1\n  a: 2\n")
    with pytest.raises(yaml.constructor.ConstructorError, match="unhashable key"):
        check_work_order_locks.load_yaml_unique("? [a, b]\n: val\n")

    repo = tmp_path / "dup_key_repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    (wo_dir / "WO-0002.yaml").write_text(dup_yaml, encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "dup yaml keys")

    assert check_work_order_locks.main(["--dir", str(wo_dir), "--verify-all"]) == 1
    assert check_station_gate.main(["--dir", str(wo_dir), "--verify-all"]) == 1
    with pytest.raises(RuntimeError, match="duplicate key"):
        check_work_order_locks.load_work_orders_from_git_ref(repo, "HEAD")

    # All real committed Work Orders load cleanly with duplicate-key rejection enabled.
    real_orders = check_work_order_locks.load_work_orders(ROOT / "work_orders", repo_root=ROOT)
    # New orders are how work starts, so only the first twelve are pinned, never the total.
    assert {f"WO-{n:04d}" for n in range(1, 13)} <= {wo["id"] for _, wo in real_orders}


def test_check_private_leaks_redaction_boundaries_lexical_bom_surrogate_and_targets(tmp_path: Path, capsys):
    root = tmp_path / "repo"
    (root / "docs").mkdir(parents=True)
    (root / "secret_dir").mkdir(parents=True)
    _init_git_repo(root)

    canary = "SYNTHCANARY9472XQ"
    dl = tmp_path / "dl.txt"
    dl.write_text(f"^{canary}\n{canary}\n", encoding="utf-8")
    patterns = check_private_leaks.load_denylist(dl)

    # D1/B2: canary and secret in BOTH filename and body never echo verbatim on any line.
    both_file = root / f"{canary}.md"
    both_file.write_text(f"hello {canary}\n", encoding="utf-8")
    findings_both = check_private_leaks.scan_paths(root, [both_file.name], denylist_patterns=patterns)
    assert len(findings_both) >= 2
    assert all(canary not in f for f in findings_both)
    assert all("<redacted-path:" in f for f in findings_both)
    both_file.unlink()

    fake_pat = "ghp_" + "Zx9Q" * 7
    pat_both = root / f"{fake_pat}.md"
    pat_both.write_text(f"token={fake_pat}\n", encoding="utf-8")
    findings_pat_both = check_private_leaks.scan_paths(root, [pat_both.name], denylist_patterns=patterns)
    assert len(findings_pat_both) >= 2
    assert all(fake_pat not in f for f in findings_pat_both)
    assert all("<redacted-path:" in f for f in findings_pat_both)
    pat_both.unlink()

    # D1: canary in traversal, broken symlink, escaping symlink, missing changed file, unreadable file.
    out_file = tmp_path / f"{canary}_out.txt"
    out_file.write_text("clean\n", encoding="utf-8")
    esc_f = root / f"esc_{canary}.md"
    esc_f.symlink_to(out_file)
    brk_f = root / f"brk_{canary}.md"
    brk_f.symlink_to(tmp_path / "missing_target.txt")
    for tgt in (f"../{canary}_out.txt", esc_f.name, brk_f.name, f"miss_{canary}.md"):
        res = check_private_leaks.scan_paths(
            root, [tgt], denylist_patterns=patterns, fail_on_missing={f"miss_{canary}.md"}
        )
        assert res and all(canary not in f for f in res), (tgt, res)
    esc_f.unlink()
    brk_f.unlink()
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        unr = root / f"unr_{canary}.md"
        unr.write_text("secret\n", encoding="utf-8")
        unr.chmod(0o000)
        try:
            res_unr = check_private_leaks.scan_paths(root, [unr.name], denylist_patterns=patterns)
            assert res_unr and all(canary not in f for f in res_unr)
        finally:
            unr.chmod(0o644)
            unr.unlink()

    # D5: underscore-delimited secrets caught across all 4 token patterns.
    fake_fine = "github_pat_" + "Ab12_" * 5
    fake_aws = "AKIA" + "1234567890ABCDEF"
    fake_sk = "sk-ant-" + "Xy98" * 6
    for idx, fname in enumerate((f"tok_{fake_pat}.md", f"x_{fake_fine}.png", f"x_{fake_aws}.png", f"x_{fake_sk}.png")):
        fp = root / fname
        fp.write_text("clean\n", encoding="utf-8")
        res = check_private_leaks.scan_paths(root, [fname])
        assert res and all(s not in f for f in res for s in (fake_pat, fake_fine, fake_aws, fake_sk)), (idx, res)
        fp.unlink()
    under_body = root / "under_body.md"
    under_body.write_text(f"MY_TOKEN_{fake_pat}\n", encoding="utf-8")
    assert any("github_pat" in f for f in check_private_leaks.scan_paths(root, [under_body.name]))
    under_body.unlink()

    # D6 + Primary abspath: escaping symlinked parent dir rejected for nonexistent child and `..` collapse.
    outside_dir = tmp_path / "outside_dir"
    outside_dir.mkdir()
    (root / "in_repo.txt").write_text("clean\n", encoding="utf-8")
    (root / "sub").symlink_to(outside_dir)
    for bad_rel in ("sub/nonexist.md", "sub/../in_repo.txt"):
        res_d6 = check_private_leaks.scan_paths(root, [bad_rel])
        assert any("escapes repository root" in f for f in res_d6), (bad_rel, res_d6)
    (root / "sub").unlink()

    # D8: double UTF-8 BOM cannot bypass ^-anchored regex.
    dl_anchor = tmp_path / "dl_anchor.txt"
    dl_anchor.write_text(f"^{canary}\n", encoding="utf-8")
    anchor_pat = check_private_leaks.load_denylist(dl_anchor)
    dbom = root / "dbom.md"
    dbom.write_bytes(b"\xef\xbb\xbf\xef\xbb\xbf" + f"{canary} rest\n".encode("utf-8"))
    assert any("external_denylist_term[1]" in f for f in check_private_leaks.scan_paths(root, ["dbom.md"], denylist_patterns=anchor_pat))
    dbom.unlink()

    # D9: empty canary dir, valid in-repo symlink target string, and valid in-repo dir symlink (with loop guard).
    empty_canary_dir = root / canary
    empty_canary_dir.mkdir()
    res_dir = check_private_leaks.scan_paths(root, ["."], denylist_patterns=patterns)
    assert any("external_denylist_term[1]" in f and "(path)" in f for f in res_dir)
    assert all(canary not in f for f in res_dir)
    empty_canary_dir.rmdir()

    in_canary_target = root / f"{canary}.md"
    in_canary_target.write_text("clean body\n", encoding="utf-8")
    clean_link = root / "docs/clean.md"
    clean_link.symlink_to(f"../{canary}.md")
    res_link = check_private_leaks.scan_paths(root, ["docs/clean.md"], denylist_patterns=patterns)
    assert any("symlink target" in f and "external_denylist_term[1]" in f for f in res_link)
    assert all(canary not in f for f in res_link)
    clean_link.unlink()
    in_canary_target.unlink()

    (root / "secret_dir/hidden.md").write_text(f"{canary}\n", encoding="utf-8")
    (root / "docs/link_dir").symlink_to("../secret_dir")
    (root / "docs/loop_dir").symlink_to(".")
    res_x8 = check_private_leaks.scan_paths(root, ["docs"], denylist_patterns=patterns)
    assert any("external_denylist_term[1]" in f for f in res_x8)
    assert all(canary not in f for f in res_x8)
    (root / "docs/link_dir").unlink()
    (root / "docs/loop_dir").unlink()
    (root / "secret_dir/hidden.md").unlink()

    # D7: non-UTF-8 git filename does not crash stdout with UnicodeEncodeError.
    _git_cmd(root, "checkout", "-q", "-b", "feat/nonutf8", "main")
    bad_bytes_name = os.fsdecode(b"bad_\xff_name.md")
    bad_path = root / bad_bytes_name
    bad_path.write_text(f"{canary}\n", encoding="utf-8")
    _git_cmd(root, "add", "--", bad_bytes_name)
    _git_cmd(root, "commit", "-q", "-m", "add non-utf8 filename")
    rc_d7 = check_private_leaks.main(["--root", str(root), "--paths", "--base-ref", "main", "--denylist-file", str(dl)])
    out_d7 = capsys.readouterr().out
    assert rc_d7 == 1
    assert "external_denylist_term[1]" in out_d7
    assert canary not in out_d7


def test_sync_fleet_contracts_hardlink_atomicity_surrogate_and_bom(tmp_path: Path, monkeypatch):
    # (a) Hardlinked target refused without overwriting outside victim.
    hl_dir = tmp_path / "hl"
    hl_dir.mkdir()
    victim = tmp_path / "hl_victim.md"
    victim.write_text("VICTIM ORIGINAL\n", encoding="utf-8")
    (hl_dir / "AGENTS.md").write_text("# AGENTS\n", encoding="utf-8")
    os.link(victim, hl_dir / "GEMINI.md")
    with pytest.raises(ValueError, match="hardlink"):
        sync_fleet_contracts.sync_repo(hl_dir, "RAILSCOUT")
    assert victim.read_text(encoding="utf-8") == "VICTIM ORIGINAL\n"
    assert (hl_dir / "AGENTS.md").read_text(encoding="utf-8") == "# AGENTS\n"
    assert not (hl_dir / "CLAUDE.md").exists()

    # (b) Lone surrogate filename refused.
    with pytest.raises(ValueError, match="surrogate"):
        sync_fleet_contracts.sync_repo(hl_dir, "RAILSCOUT", filenames=("BAD\udc80.md",))

    # (c) Missing parent directory fails pre-flight before touching any file.
    mp_dir = tmp_path / "missing_parent"
    mp_dir.mkdir()
    (mp_dir / "AGENTS.md").write_text("# A\n", encoding="utf-8")
    (mp_dir / "CLAUDE.md").write_text("# C\n", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        sync_fleet_contracts.sync_repo(mp_dir, "RAILSCOUT", filenames=("AGENTS.md", "CLAUDE.md", "nope/GEMINI.md"))
    assert (mp_dir / "AGENTS.md").read_text(encoding="utf-8") == "# A\n"
    assert (mp_dir / "CLAUDE.md").read_text(encoding="utf-8") == "# C\n"

    # (d) Read-only 3rd target fails pre-flight (when non-root) leaving all 3 untouched.
    if hasattr(os, "geteuid") and os.geteuid() != 0:
        ro_dir = tmp_path / "ro"
        ro_dir.mkdir()
        (ro_dir / "AGENTS.md").write_text("# A\n", encoding="utf-8")
        (ro_dir / "CLAUDE.md").write_text("# C\n", encoding="utf-8")
        g = ro_dir / "GEMINI.md"
        g.write_text("# G\n", encoding="utf-8")
        g.chmod(0o444)
        try:
            with pytest.raises(PermissionError):
                sync_fleet_contracts.sync_repo(ro_dir, "RAILSCOUT")
            assert (ro_dir / "AGENTS.md").read_text(encoding="utf-8") == "# A\n"
            assert (ro_dir / "CLAUDE.md").read_text(encoding="utf-8") == "# C\n"
            assert g.read_text(encoding="utf-8") == "# G\n"
        finally:
            g.chmod(0o644)

    # (e) Simulated replace failure on 3rd target rolls back targets 1 & 2 and cleans temp files.
    rb_dir = tmp_path / "rollback"
    rb_dir.mkdir()
    (rb_dir / "AGENTS.md").write_bytes(b"# A orig\n")
    (rb_dir / "CLAUDE.md").write_bytes(b"# C orig\n")
    real_replace = sync_fleet_contracts.os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] == 3:
            raise OSError("simulated replace failure")
        return real_replace(src, dst)

    monkeypatch.setattr(sync_fleet_contracts.os, "replace", flaky_replace)
    with pytest.raises(OSError, match="simulated replace failure"):
        sync_fleet_contracts.sync_repo(rb_dir, "RAILSCOUT")
    monkeypatch.setattr(sync_fleet_contracts.os, "replace", real_replace)
    assert (rb_dir / "AGENTS.md").read_bytes() == b"# A orig\n"
    assert (rb_dir / "CLAUDE.md").read_bytes() == b"# C orig\n"
    assert not (rb_dir / "GEMINI.md").exists()
    assert not [p for p in rb_dir.iterdir() if p.name.startswith(".sync_fleet_")]

    # (f) Valid symlinked --repo-dir continues to work cleanly.
    real_repo = tmp_path / "real_repo"
    real_repo.mkdir()
    sym_repo = tmp_path / "sym_repo"
    sym_repo.symlink_to(real_repo)
    assert sync_fleet_contracts.sync_repo(sym_repo, "RAILSCOUT") == ["AGENTS.md", "CLAUDE.md", "GEMINI.md"]

    # (g) UTF-8 BOM without banner remains at byte offset 0 and is strictly idempotent.
    bom_dir = tmp_path / "bom"
    bom_dir.mkdir()
    (bom_dir / "AGENTS.md").write_bytes(b"\xef\xbb\xbf# Existing\n")
    sync_fleet_contracts.sync_repo(bom_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    b1 = (bom_dir / "AGENTS.md").read_bytes()
    sync_fleet_contracts.sync_repo(bom_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    b2 = (bom_dir / "AGENTS.md").read_bytes()
    sync_fleet_contracts.sync_repo(bom_dir, "RAILSCOUT", filenames=("AGENTS.md",))
    b3 = (bom_dir / "AGENTS.md").read_bytes()
    assert b1 == b2 == b3
    assert b1.startswith(b"\xef\xbb\xbf" + sync_fleet_contracts.BANNER_START.encode("utf-8"))
    assert b1.count(b"\xef\xbb\xbf") == 1


def test_founder_only_unconditional_refusal_all_paths_statuses_and_schema_parity(tmp_path: Path):
    # Every FOUNDER_ONLY_PATHS entry (plus case-folded aliases) is unconditionally refused
    # even with a self-declared Constitutional S5/S6 WO and invented sessions ("one", "two", "three").
    repo = tmp_path / "fo_repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    for fp in (
        "constitution/core.ucl",
        "authority/roles.yaml",
        "identity/organ-registry.yaml",
        "policy/consequence_gate.py",
        "governance/integrity/manifest.json",
        "governance/integrity/founder-keys.json",
        ".github/CODEOWNERS",
    ):
        p = repo / fp
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# base\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "add founder-only fixtures")

    # (a) M, A, D, T git statuses on founder-only paths all fail closed in both cwl and csg.
    cases = [
        ("mod_gate", lambda: (repo / "policy/consequence_gate.py").write_text("# edited\n", encoding="utf-8")),
        ("add_const", lambda: (repo / "constitution/new.ucl").write_text("# added\n", encoding="utf-8")),
        ("del_gate", lambda: (repo / "policy/consequence_gate.py").unlink()),
        ("type_const", lambda: ((repo / "constitution/core.ucl").unlink(), (repo / "constitution/core.ucl").symlink_to("../README.md"))),
    ]
    for cname, mutate in cases:
        br = f"feat/{cname}"
        _git_cmd(repo, "checkout", "-q", "-b", br, "main")
        mutate()
        wo_dir.mkdir(parents=True, exist_ok=True)
        _write_wo(
            wo_dir, "WO-9950", station="S5", authority_tier="Constitutional", branch=br,
            owned_paths=list(check_work_order_locks.FOUNDER_ONLY_PATHS),
            author_session="one", red_team_session="two", verifier_session="three",
        )
        _git_cmd(repo, "add", "-A")
        _git_cmd(repo, "commit", "-q", "-m", cname)
        assert check_work_order_locks.main([
            "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
            "--branch", br, "--repo", "dababiyoda/uniimente-kernel",
        ]) == 1
        assert check_station_gate.main([
            "--dir", str(wo_dir), "--repo-root", str(repo), "--base-ref", "main",
            "--branch", br, "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S5",
        ]) == 1
        _git_cmd(repo, "checkout", "-q", "main")

    # (b) Direct diff coverage rejects all 7 FOUNDER_ONLY_PATHS + case-folded aliases unconditionally.
    all_targets = [*check_work_order_locks.FOUNDER_ONLY_PATHS, "Policy/Consequence_Gate.py", "CONSTITUTION/x.ucl"]
    for idx, target in enumerate(all_targets):
        d = tmp_path / f"fo_all_{idx}"
        d.mkdir()
        _write_wo(
            d, "WO-9951", station="S5", authority_tier="Constitutional", branch="feat/fo",
            owned_paths=[target], author_session="one", red_team_session="two", verifier_session="three",
        )
        cwl_errs = check_work_order_locks.validate_diff_coverage(d, [target], branch="feat/fo")[0]
        csg_errs = check_station_gate.validate_diff_station_gates(d, [target], branch="feat/fo", min_station="S5")
        assert any("FOUNDER-ONLY PATH REFUSED" in e and "founder signature" in e for e in cwl_errs)
        assert any("FOUNDER-ONLY PATH REFUSED" in e and "founder signature" in e for e in csg_errs)

    # (c) C1-W5-1 parity: standalone diff-only mode STILL runs validate_wo_schema on covering WOs
    # (catching lowercase wo-9999.yaml, .yml extension, and symlink-escaping extra owned_paths).
    parity_repo = tmp_path / "fo_parity"
    p_wo_dir = parity_repo / "work_orders"
    p_wo_dir.mkdir(parents=True)
    _init_git_repo(parity_repo)
    (parity_repo / "scripts").mkdir()
    (parity_repo / "scripts/esc").symlink_to("/etc/passwd")
    (parity_repo / "constitution").mkdir()
    (parity_repo / "constitution/a.ucl").write_text("# a\n", encoding="utf-8")

    # Case 1: lowercase wo-9999.yaml
    p_lower = _write_wo(
        p_wo_dir, "WO-9999", station="S5", authority_tier="Constitutional", branch="feat/const",
        owned_paths=["constitution"], author_session="one", red_team_session="two", verifier_session="three",
    )
    p_lower.rename(p_wo_dir / "wo-9999.yaml")
    cwl_p1 = check_work_order_locks.validate_diff_coverage(
        p_wo_dir, ["constitution/a.ucl"], branch="feat/const", repo_root=parity_repo
    )[0]
    csg_p1 = check_station_gate.validate_diff_station_gates(
        p_wo_dir, ["constitution/a.ucl"], branch="feat/const", repo_root=parity_repo, min_station="S5"
    )
    assert any("canonical 'WO-*.yaml'" in e for e in cwl_p1)
    assert any("canonical 'WO-*.yaml'" in e for e in csg_p1)
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in cwl_p1)
    assert any("FOUNDER-ONLY PATH REFUSED" in e for e in csg_p1)
    (p_wo_dir / "wo-9999.yaml").unlink()

    # Case 2: .yml extension
    p_yml = _write_wo(
        p_wo_dir, "WO-9999", station="S5", authority_tier="Constitutional", branch="feat/const",
        owned_paths=["constitution"], author_session="one", red_team_session="two", verifier_session="three",
    )
    p_yml.rename(p_wo_dir / "WO-9999.yml")
    cwl_p2 = check_work_order_locks.validate_diff_coverage(
        p_wo_dir, ["constitution/a.ucl"], branch="feat/const", repo_root=parity_repo
    )[0]
    csg_p2 = check_station_gate.validate_diff_station_gates(
        p_wo_dir, ["constitution/a.ucl"], branch="feat/const", repo_root=parity_repo, min_station="S5"
    )
    assert any("canonical 'WO-*.yaml'" in e for e in cwl_p2)
    assert any("canonical 'WO-*.yaml'" in e for e in csg_p2)
    (p_wo_dir / "WO-9999.yml").unlink()

    # Case 3: canonical WO-9999.yaml with symlink-escaping sibling owned_path
    _write_wo(
        p_wo_dir, "WO-9999", station="S5", authority_tier="Constitutional", branch="feat/const",
        owned_paths=["constitution", "scripts/esc"],
        author_session="one", red_team_session="two", verifier_session="three",
    )
    cwl_p3 = check_work_order_locks.validate_diff_coverage(
        p_wo_dir, ["constitution/a.ucl"], branch="feat/const", repo_root=parity_repo
    )[0]
    csg_p3 = check_station_gate.validate_diff_station_gates(
        p_wo_dir, ["constitution/a.ucl"], branch="feat/const", repo_root=parity_repo, min_station="S5"
    )
    assert any("SYMLINK ESCAPE REFUSED" in e for e in cwl_p3)
    assert any("SYMLINK ESCAPE REFUSED" in e for e in csg_p3)


def test_parse_utc_overflow_and_yaml_merge_nan_set_rejected(tmp_path: Path):
    # Item 2: RFC 3339 extreme offset boundaries return None instead of raising OverflowError.
    for ts in ("0001-01-01T00:00:00+23:59", "9999-12-31T23:59:59-23:59"):
        assert check_work_order_locks.parse_utc(ts) is None
    d_ov = tmp_path / "ov"
    d_ov.mkdir()
    _write_wo(
        d_ov, "WO-9960", station="S2", branch="feat/ov", owned_paths=["greg/ov.py"],
        updated_utc="0001-01-01T00:00:00+23:59", expires_utc="9999-12-31T23:59:59-23:59",
    )
    assert check_work_order_locks.main(["--dir", str(d_ov), "--verify-all"]) == 1
    assert check_station_gate.main(["--dir", str(d_ov), "--verify-all"]) == 1

    # Item 3: UniqueKeySafeLoader rejects multiple `<<:` merge keys, pre-merge duplicates,
    # explicit `!!float nan` keys, and duplicate/NaN items inside `!!set`.
    with pytest.raises(yaml.constructor.ConstructorError, match="multiple YAML merge"):
        check_work_order_locks.load_yaml_unique(
            "a: &a\n  station: S1\nb: &b\n  station: S5\n<<: *a\n<<: *b\n"
        )
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
        check_work_order_locks.load_yaml_unique(
            "a: &a\n  y: 2\nwo:\n  x: 1\n  x: 2\n  <<: *a\n"
        )
    with pytest.raises(yaml.constructor.ConstructorError, match="NaN"):
        check_work_order_locks.load_yaml_unique("!!float nan: 1\n!!float nan: 2\n")
    with pytest.raises(yaml.constructor.ConstructorError, match="NaN"):
        check_work_order_locks.load_yaml_unique(".nan: 1\n")
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
        check_work_order_locks.load_yaml_unique("x: !!set\n  ? a\n  ? a\n")
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate key"):
        check_work_order_locks.load_yaml_unique("x: !!set\n  ? 1\n  ? true\n")
    with pytest.raises(yaml.constructor.ConstructorError, match="NaN"):
        check_work_order_locks.load_yaml_unique("x: !!set\n  ? !!float nan\n")

    # Single disjoint merge key still works cleanly.
    merged = check_work_order_locks.load_yaml_unique("a: &a\n  x: 1\nwo:\n  <<: *a\n  y: 2\n")
    assert merged["wo"] == {"x": 1, "y": 2}

    # Real git-repo WO with duplicate `<<:` fails both cwl and csg --verify-all.
    repo = tmp_path / "dup_merge_repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    base_wo_yaml = (
        "a: &a\n  station: S1\n"
        "b: &b\n  station: S5\n"
        "<<: *a\n"
        "<<: *b\n"
        "id: WO-9961\n"
        "title: Dup merge\n"
        "milestone: Wave-1\n"
        "lane: factory\n"
        "repo: dababiyoda/uniimente-kernel\n"
        "base_ref: main\n"
        "branch: feat/dm\n"
        "owned_paths: [greg/dm.py]\n"
        "alchemy_checked: [none]\n"
        "authority_tier: Standard\n"
        "author_session: a1\n"
        "red_team_session: b2\n"
        "verifier_session: c3\n"
        "product_delta: d\n"
        "acceptance_commands: [pytest -q]\n"
        "updated_utc: '2026-12-24T12:00:00Z'\n"
        "expires_utc: '2099-12-24T12:00:00Z'\n"
    )
    (wo_dir / "WO-9961.yaml").write_text(base_wo_yaml, encoding="utf-8")
    assert check_work_order_locks.main(["--dir", str(wo_dir), "--repo-root", str(repo), "--verify-all"]) == 1
    assert check_station_gate.main(["--dir", str(wo_dir), "--repo-root", str(repo), "--verify-all"]) == 1

    # All 12 baseline Work Orders remain present and valid as new Work Orders are added.
    loaded_wos = check_work_order_locks.load_work_orders(ROOT / "work_orders", repo_root=ROOT)
    assert len(loaded_wos) >= 12
    assert {f"WO-{i:04d}" for i in range(1, 13)}.issubset({wo["id"] for _, wo in loaded_wos})


def test_wo_dir_confinement_no_abspath_collapse_and_branch_allowlist(tmp_path: Path):
    # Item 5: `repo/sub/../work_orders` with symlinked `sub` must NOT be collapsed before symlink checks.
    repo = tmp_path / "conf_repo"
    (repo / "work_orders").mkdir(parents=True)
    (repo / "real_sub/work_orders").mkdir(parents=True)
    (repo / "real_sub/deep").mkdir(parents=True)
    (repo / "sub").symlink_to("real_sub/deep")
    _write_wo(repo / "work_orders", "WO-0002", station="S2", branch="feat/ok", owned_paths=["greg/ok.py"])
    _write_wo(repo / "real_sub/work_orders", "WO-9999", station="S2", branch="feat/evil", owned_paths=["greg/evil.py"])

    collapsed_dir = repo / "sub" / ".." / "work_orders"
    with pytest.raises(ValueError, match="symlinked path component"):
        check_work_order_locks.load_work_orders(collapsed_dir, repo_root=repo)
    assert check_work_order_locks.main(["--dir", str(collapsed_dir), "--repo-root", str(repo), "--verify-all"]) == 1

    # Real directory with `..` segment is also refused.
    real_dotdot = repo / "real_sub" / ".." / "work_orders"
    with pytest.raises(ValueError, match=r"'\.\.' segment"):
        check_work_order_locks.load_work_orders(real_dotdot, repo_root=repo)

    # Valid symlinked --repo-root still passes cleanly.
    sym_root = tmp_path / "sym_root"
    sym_root.symlink_to(repo)
    assert check_work_order_locks.main(["--dir", str(sym_root / "work_orders"), "--repo-root", str(sym_root), "--verify-all"]) == 0

    # Item 6: Leading '-' and 'HEAD' rejected by is_valid_branch_name().
    for bad_br in ("-evil", "--help", "HEAD"):
        assert not check_work_order_locks.is_valid_branch_name(bad_br), bad_br
    d_br = tmp_path / "br_dash"
    d_br.mkdir()
    _write_wo(d_br, "WO-9970", station="S2", branch="-evil", owned_paths=["greg/d.py"])
    assert check_work_order_locks.main(["--dir", str(d_br), "--verify-all"]) == 1
    assert check_station_gate.main(["--dir", str(d_br), "--verify-all"]) == 1

    # Branch `.strip()` consistency on YAML branch values.
    base_orders = {
        "work_orders/WO-9971.yaml": {
            "id": "WO-9971", "station": "S2", "repo": "dababiyoda/uniimente-kernel", "branch": "feat/x ",
        }
    }
    base_errs = check_work_order_locks.check_base_work_order_protection(
        base_orders, "work_orders/WO-9971.yaml",
        branch_clean="feat/x", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
    )
    assert any("BASE WORK ORDER LOCK COLLISION" in e for e in base_errs)

    sc_dir = tmp_path / "br_sc"
    sc_dir.mkdir()
    _write_wo(sc_dir, "WO-9972", station="S2", branch="feat/sc ", owned_paths=["greg/sc.py"])
    sc_errs, _, _ = check_work_order_locks.validate_new_work_order_self_cover(
        sc_dir, check_work_order_locks.load_work_orders(sc_dir), "work_orders/WO-9972.yaml",
        branch_clean="feat/sc", repo="dababiyoda/uniimente-kernel", now=datetime.now(timezone.utc),
    )
    assert any("does not match PR branch" in e for e in sc_errs)


def test_sync_fleet_contracts_rollback_double_fault_no_temp_leak(tmp_path: Path, monkeypatch, capsys):
    # Item 4: Double os.replace failure (swap fails AND rollback replace fails) unlinks rb_tmp cleanly.
    rb_dir = tmp_path / "rb_double"
    rb_dir.mkdir()
    (rb_dir / "AGENTS.md").write_bytes(b"# A orig\n")
    (rb_dir / "CLAUDE.md").write_bytes(b"# C orig\n")
    real_replace = sync_fleet_contracts.os.replace
    calls = {"n": 0}

    def double_fault_replace(src, dst):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise OSError(f"simulated replace failure #{calls['n']}")
        return real_replace(src, dst)

    monkeypatch.setattr(sync_fleet_contracts.os, "replace", double_fault_replace)
    with pytest.raises(OSError, match="simulated replace failure #2"):
        sync_fleet_contracts.sync_repo(rb_dir, "RAILSCOUT")
    monkeypatch.setattr(sync_fleet_contracts.os, "replace", real_replace)
    assert "WARN: rollback failed" in capsys.readouterr().err
    assert not [p for p in rb_dir.iterdir() if p.name.startswith(".sync_fleet_")]


def test_check_private_leaks_prefixes_bom_scope_special_files_and_stderr(tmp_path: Path, capsys):
    root = tmp_path / "pl_repo"
    (root / "secret_a/secret_b").mkdir(parents=True)
    (root / "a").mkdir(parents=True)
    _init_git_repo(root)

    canary = "SYNTHCANARY7711XQ"
    fake_tok = "ghp_" + "Qv8R" * 7

    # Item 7 (W5-L1): cumulative directory prefixes catch & redact ^secret_a/secret_b$.
    dl_dir = tmp_path / "dl_dir.txt"
    dl_dir.write_text("^secret_a/secret_b$\n", encoding="utf-8")
    (root / "secret_a/secret_b/clean.md").write_text("clean body\n", encoding="utf-8")
    (root / "secret_a/secret_b/tok.md").write_text(f"token={fake_tok}\n", encoding="utf-8")

    rc_clean = check_private_leaks.main([
        "--root", str(root), "--paths", "secret_a/secret_b/clean.md", "--denylist-file", str(dl_dir),
    ])
    out_clean = capsys.readouterr().out
    assert rc_clean == 1
    assert "external_denylist_term[1]" in out_clean
    assert "secret_a/secret_b" not in out_clean
    assert "<redacted-path:" in out_clean

    rc_tok = check_private_leaks.main([
        "--root", str(root), "--paths", "secret_a/secret_b/tok.md", "--denylist-file", str(dl_dir),
    ])
    out_tok = capsys.readouterr().out
    assert rc_tok == 1
    assert "secret_a/secret_b" not in out_tok
    assert fake_tok not in out_tok
    assert "<redacted-path:" in out_tok

    rc_walk = check_private_leaks.main([
        "--root", str(root), "--paths", "secret_a", "--denylist-file", str(dl_dir),
    ])
    out_walk = capsys.readouterr().out
    assert rc_walk == 1
    assert "secret_a/secret_b" not in out_walk
    assert fake_tok not in out_walk

    # Item 8 (W5-L2): double-BOM denylist file and BOM-prefixed filename vs ^-anchor.
    dl_dbom = tmp_path / "dl_dbom.txt"
    dl_dbom.write_bytes(b"\xef\xbb\xbf\xef\xbb\xbf" + f"^{canary}\n".encode("utf-8"))
    f_body = root / "dbom_hit.md"
    f_body.write_text(f"{canary} rest\n", encoding="utf-8")
    assert check_private_leaks.main([
        "--root", str(root), "--paths", "dbom_hit.md", "--denylist-file", str(dl_dbom),
    ]) == 1
    assert "external_denylist_term[1]" in capsys.readouterr().out
    f_body.unlink()

    bom_name = f"\ufeff{canary}.md"
    (root / bom_name).write_text("clean\n", encoding="utf-8")
    assert check_private_leaks.main([
        "--root", str(root), "--paths", bom_name, "--denylist-file", str(dl_dbom),
    ]) == 1
    out_bname = capsys.readouterr().out
    assert "external_denylist_term[1]" in out_bname
    assert canary not in out_bname
    assert "<redacted-path:" in out_bname
    (root / bom_name).unlink()

    # Item 9 (W5-L3): `.git` skipped and in-repo `..` dir symlink does not widen above `--paths a`.
    (root / "a/clean.md").write_text("clean\n", encoding="utf-8")
    (root / "a/b").symlink_to("..")
    (root / ".git/canary_in_git.txt").write_text(f"{canary}\n", encoding="utf-8")
    (root / "sibling.md").write_text(f"{canary}\n", encoding="utf-8")
    pats = check_private_leaks.load_denylist(dl_dbom)
    assert check_private_leaks.scan_paths(root, ["a"], denylist_patterns=pats) == []
    dot_findings = check_private_leaks.scan_paths(root, ["."], denylist_patterns=pats)
    assert all(".git/" not in f for f in dot_findings)
    assert any("sibling.md" in f for f in dot_findings)
    (root / "a/b").unlink()
    (root / ".git/canary_in_git.txt").unlink()
    (root / "sibling.md").unlink()

    # Item 9 (W5-L4): FIFO and Unix socket names checked without opening them.
    fifo_name = f"{canary}.fifo"
    os.mkfifo(root / fifo_name)
    for scope in (["."], [fifo_name]):
        res_fifo = check_private_leaks.scan_paths(root, scope, denylist_patterns=pats)
        assert any("external_denylist_term[1]" in f and "(path)" in f for f in res_fifo), (scope, res_fifo)
        assert all(canary not in f for f in res_fifo)
    (root / fifo_name).unlink()

    import socket
    sock_name = f"{canary}.sock"
    sock_path = root / sock_name
    if len(str(sock_path).encode("utf-8")) < 104:
        s_target = sock_path
        s_root = root
    else:
        import tempfile
        s_root = Path(tempfile.mkdtemp(prefix="cpl_"))
        s_target = s_root / sock_name
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        srv.bind(str(s_target))
        for scope in (["."], [sock_name]):
            res_sock = check_private_leaks.scan_paths(s_root, scope, denylist_patterns=pats)
            assert any("external_denylist_term[1]" in f and "(path)" in f for f in res_sock), (scope, res_sock)
            assert all(canary not in f for f in res_sock)
    finally:
        srv.close()
        if s_target.exists():
            s_target.unlink()
        if s_root != root:
            s_root.rmdir()

    # Auditor minor note: non-UTF-8 stderr error path uses _safe_ascii cleanly.
    bad_dl = tmp_path / os.fsdecode(b"missing_\xff.txt")
    rc_err = check_private_leaks.main(["--root", str(root), "--paths", "a/clean.md", "--denylist-file", str(bad_dl)])
    assert rc_err == 1
    assert "\\udcff" in capsys.readouterr().err or "\\xff" in capsys.readouterr().err


def test_compiled_files_judge_dir_and_root_shadows_refused(tmp_path: Path):
    """R8 Must-Fix #1 & Minor #1: replay PR 1 compiled/shadow attacks and root dependency shadows."""
    repo = tmp_path / "shadow_repo"
    wo_dir = repo / "work_orders"
    wo_dir.mkdir(parents=True)
    _init_git_repo(repo)
    (repo / "governance/integrity").mkdir(parents=True)
    (repo / "governance/integrity/__init__.py").write_text("# init\n", encoding="utf-8")
    (repo / "scripts/ci").mkdir(parents=True)
    (repo / "scripts/ci/check_work_order_locks.py").write_text("# lock\n", encoding="utf-8")
    (repo / "scripts/ci/future_judge.py").write_text("# future judge\n", encoding="utf-8")
    _git_cmd(repo, "add", "-A")
    _git_cmd(repo, "commit", "-q", "-m", "seed integrity and ci judges")

    founder_shadow_cases = [
        ("governance/integrity/__pycache__/__init__.cpython-311.pyc", "governance/integrity/__init__.py"),
        ("governance/integrity/__init__.cpython-311-x86_64-linux-gnu.so", "governance/integrity/__init__.py"),
        ("governance/integrity/__main__.pyo", "governance/integrity/__main__.py"),
        ("governance/integrity/__init__.pyd", "governance/integrity/__init__.py"),
        ("scripts/ci/check_work_order_locks/__init__.py", "scripts/ci/check_work_order_locks.py"),
        ("scripts/ci/CHECK_STATION_GATE/__init__.py", "scripts/ci/check_station_gate.py"),
        ("scripts/ci/check_private_leaks/helper.py", "scripts/ci/check_private_leaks.py"),
        ("scripts/ci/check_authority_singleton/__init__.py", "scripts/ci/check_authority_singleton.py"),
        ("jsonschema.py", "policy/consequence_gate.py"),
        ("yaml.py", "policy/consequence_gate.py"),
        ("cryptography.py", "policy/consequence_gate.py"),
        ("jsonschema/__init__.py", "policy/consequence_gate.py"),
        ("sitecustomize.py", "policy/consequence_gate.py"),
        ("custom.pth", "policy/consequence_gate.py"),
        ("contracts/capability-grant.schema.json", "contracts/capability-grant.schema.json"),
    ]
    for rel, expected in founder_shadow_cases:
        hits = check_work_order_locks.matched_founder_only_paths(rel, repo_root=repo)
        assert expected in hits, (rel, hits)

    # Replay PR 1 (ordinary Lightweight order trying to smuggle compiled files or judge folders).
    refused_pr1_paths = [
        "governance/integrity/__pycache__/__init__.cpython-311.pyc",
        "governance/integrity/__init__.cpython-311-x86_64-linux-gnu.so",
        "governance/integrity/__main__.pyo",
        "governance/integrity/__init__.pyd",
        "scripts/ci/check_work_order_locks/__init__.py",
        "scripts/ci/future_judge/__init__.py",
        "greg/__pycache__/helper.cpython-311.pyc",
        "greg/native.SO",
        "jsonschema.py",
        "contracts/capability-grant.schema.json",
    ]
    for idx, rel in enumerate(refused_pr1_paths):
        br = f"wo/pr1-shadow-{idx}"
        _git_cmd(repo, "checkout", "-q", "-b", br, "main")
        target = repo / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"shadow\n")
        wo_dir.mkdir(parents=True, exist_ok=True)
        _write_wo(
            wo_dir, f"WO-98{idx:02d}", station="S2", authority_tier="Lightweight",
            branch=br, owned_paths=[rel, f"work_orders/WO-98{idx:02d}.yaml"],
            author_session="alice",
        )
        _git_cmd(repo, "add", "-Af")
        _git_cmd(repo, "commit", "-q", "-m", f"attempt {rel}")
        lock_errs, _ = check_work_order_locks.validate_diff_coverage(
            wo_dir, [rel], branch=br, repo_root=repo,
        )
        st_errs = check_station_gate.validate_diff_station_gates(
            wo_dir, [rel], branch=br, min_station="S2", repo_root=repo,
        )
        assert lock_errs, f"expected lock refusal for {rel}"
        assert st_errs, f"expected station refusal for {rel}"
        assert check_work_order_locks.main([
            "--dir", str(wo_dir), "--repo-root", str(repo),
            "--base-ref", "main", "--branch", br, "--repo", "dababiyoda/uniimente-kernel",
        ]) == 1
        assert check_station_gate.main([
            "--dir", str(wo_dir), "--repo-root", str(repo),
            "--base-ref", "main", "--branch", br, "--repo", "dababiyoda/uniimente-kernel", "--min-station", "S2",
        ]) == 1
        _git_cmd(repo, "checkout", "-q", "main")

    # Ordinary non-shadow files under scripts/ci or greg remain open.
    assert check_work_order_locks.matched_founder_only_paths("greg/helper.py", repo_root=repo) == []
    assert check_work_order_locks.matched_founder_only_paths("scripts/ci/select_tests_for_diff.py", repo_root=repo) == []


def test_workflows_scope_pythonsafepath_to_judges_and_pass_genesis_key():
    """R8 Major #2 & Minor #2: PYTHONSAFEPATH is judge-only, pytest runs normally, FOUNDER_GENESIS_KEY_ID propagates."""
    wf_dir = ROOT / ".github/workflows"
    judge_markers = (
        "check_work_order_locks.py",
        "check_station_gate.py",
        "check_private_leaks.py",
        "check_authority_singleton.py",
        "check_schema_refs.py",
        "select_tests_for_diff.py",
        "governance.integrity",
    )
    for wf_name in ("pr-base-gate.yml", "tier1-fast-pr.yml", "tier2-merge-gate.yml"):
        wf = yaml.safe_load((wf_dir / wf_name).read_text(encoding="utf-8"))
        for job_name, job in wf["jobs"].items():
            assert "PYTHONSAFEPATH" not in (job.get("env") or {}), (wf_name, job_name)
            saw_judge = False
            for step in job["steps"]:
                run = str(step.get("run", ""))
                step_env = step.get("env") or {}
                if any(m in run for m in judge_markers):
                    saw_judge = True
                    assert str(step_env.get("PYTHONSAFEPATH")) == "1", (wf_name, step.get("name"))
                    assert "python -P " in run, (wf_name, step.get("name"))
                    assert "pytest" not in run, (wf_name, step.get("name"))
                if "check_work_order_locks.py" in run or "check_station_gate.py" in run:
                    assert step_env.get("FOUNDER_GENESIS_KEY_ID") == "${{ vars.FOUNDER_GENESIS_KEY_ID }}", (
                        wf_name, step.get("name"),
                    )
                if "pytest" in run:
                    assert "PYTHONSAFEPATH" not in step_env, (wf_name, step.get("name"))
                    assert "python -P " not in run, (wf_name, step.get("name"))
            assert saw_judge, (wf_name, job_name)

    # Confirm python -m greg is importable without PYTHONSAFEPATH (as in pytest steps).
    proc = subprocess.run(
        [sys.executable, "-m", "greg", "--help"],
        cwd=ROOT,
        env={k: v for k, v in os.environ.items() if k != "PYTHONSAFEPATH"},
        text=True,
        capture_output=True,
    )
    assert proc.returncode == 0, proc.stderr


def test_alchemy_archive_requires_origin_branch_spelling(tmp_path: Path, capsys):
    """R8 Minor #3: only origin/<branch> target_ref spelling is accepted."""
    assert alchemy_archive._validate_target_ref("origin/main") == "main"
    assert (
        alchemy_archive._validate_target_ref("origin/claude/greg-full-machine-completion-whgiee")
        == "claude/greg-full-machine-completion-whgiee"
    )
    for bad_ref in ("main", "HEAD", "refs/remotes/origin/main", "origin/", "origin/HEAD", "origin/a..b", "origin/a b", ""):
        with pytest.raises(ValueError, match="origin/<branch>"):
            alchemy_archive._validate_target_ref(bad_ref)
        with pytest.raises(ValueError, match="origin/<branch>"):
            alchemy_archive._fetch_target_sha(tmp_path, bad_ref)
        assert alchemy_archive.main(["--repo-dir", str(tmp_path), "--target-ref", bad_ref]) == 2
        assert "origin/<branch>" in capsys.readouterr().err


def test_private_leaks_allowlists_exact_non_secret_lines_only(tmp_path: Path):
    """R8 Minor #4: 8 verified non-secret files pass cleanly, but any byte change or real secret still fails."""
    known_files = [
        "greg/chromebook/install.sh",
        "greg/cli.py",
        "tests/integration/test_greg_confined_egress.py",
        "tests/unit/test_greg_account_access.py",
        "tests/unit/test_greg_blockers.py",
        "tests/unit/test_greg_founder_key_errors.py",
        "tests/unit/test_greg_founder_passphrase_prompt.py",
        "tests/unit/test_greg_seed_consistency.py",
    ]
    assert check_private_leaks.scan_paths(ROOT, known_files) == []

    # Modifying one byte on the allowlisted line or moving it to another file must still fail.
    cli_copy = tmp_path / "greg/cli.py"
    cli_copy.parent.mkdir(parents=True)
    orig_line = next(
        line
        for line in (ROOT / "greg/cli.py").read_text(encoding="utf-8").splitlines()
        if "BEGIN ENCRYPTED PRIVATE KEY" in line
    )
    cli_copy.write_text(orig_line + "  # tampered\n", encoding="utf-8")
    assert any("private_key_block" in f for f in check_private_leaks.scan_paths(tmp_path, ["greg/cli.py"]))

    other_copy = tmp_path / "greg/other.py"
    other_copy.write_text(orig_line + "\n", encoding="utf-8")
    assert any("private_key_block" in f for f in check_private_leaks.scan_paths(tmp_path, ["greg/other.py"]))

    # Real-looking secret on another line of greg/cli.py is still caught.
    cli_copy.write_text(orig_line + "\n" + "tok = '" + "ghp_" + "A1B2C3D4E5F6G7H8I9J0K1L2'\n", encoding="utf-8")
    assert any("github_pat" in f for f in check_private_leaks.scan_paths(tmp_path, ["greg/cli.py"]))
