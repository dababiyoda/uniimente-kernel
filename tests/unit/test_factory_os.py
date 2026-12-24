"""Unit tests for the Git-native 6-Station Factory OS scripts."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
import json
from pathlib import Path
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
    errors, warnings = check_work_order_locks.validate_work_orders(tmp_path)
    assert errors == []
    assert any("EXPIRED" in w and "WO-1003" in w for w in warnings)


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

    bad2 = tmp_path / "scope.md"
    bad2.write_text("Target venture: " + "IV" + "IO-NEMT\n", encoding="utf-8")
    findings2 = check_private_leaks.scan_paths(tmp_path, ["scope.md"])
    assert any("excluded_personal_venture" in f for f in findings2)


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
            return subprocess.CompletedProcess(["git", *args], 0, "deadbeef\trefs/tags/ok\n", "")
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
        if args[:2] == ("ls-remote", "--tags"):
            return subprocess.CompletedProcess(["git", *args], 0, f"{sha_166}\trefs/tags/ok\n", "")
        return subprocess.CompletedProcess(["git", *args], 0, "", "")

    gh_calls: list[list[str]] = []

    def fake_run(cmd, check=True, capture_output=True, text=True):
        gh_calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(alchemy_archive, "_git", fake_git)
    monkeypatch.setattr(alchemy_archive.subprocess, "run", fake_run)

    assert alchemy_archive.main([
        "--repo-dir", str(tmp_path),
        "--catalog", str(catalog_path),
        "--apply-tags",
        "--close-prs",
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


def test_private_leak_guard_scripts_clean_and_regex_matches_in_memory():
    assert check_private_leaks.scan_paths(ROOT, ["scripts"]) == []
    synthetic = "Excluded personal term: " + "OB" + "IV" + "IO"
    assert any(rx.search(synthetic) for label, rx in check_private_leaks.PRIVATE_SCOPE_TERMS if label == "excluded_personal_venture")

