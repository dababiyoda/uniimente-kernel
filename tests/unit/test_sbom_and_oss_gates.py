"""Tests for WS4.1/WS4.2 enterprise OSS gates, lockfile, SBOM generator, and founder merge queue."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_sbom_module():
    spec = importlib.util.spec_from_file_location("generate_sbom", ROOT / "scripts" / "generate_sbom.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_requirements_lock_has_exact_pins_and_optional_header():
    lock = ROOT / "requirements.lock"
    assert lock.is_file()
    text = lock.read_text(encoding="utf-8")
    for opt in ("requirements-cognition.txt", "requirements-cortex.txt", "requirements-research-line.txt"):
        assert opt in text
    pins = [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert len(pins) >= 50
    pin_re = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9._+!-]+$")
    for pin in pins:
        assert pin_re.match(pin), f"invalid lockfile pin: {pin!r}"


def test_sbom_generator_cyclonedx_and_spdx_deterministic_and_tamper_checked(tmp_path: Path):
    sbom = _load_sbom_module()
    lock = ROOT / "requirements.lock"

    cdx_1 = sbom.render_sbom(sbom.generate_sbom(fmt="cyclonedx", requirements=lock))
    cdx_2 = sbom.render_sbom(sbom.generate_sbom(fmt="cyclonedx", requirements=lock))
    assert cdx_1 == cdx_2
    cdx_doc = json.loads(cdx_1)
    assert cdx_doc["bomFormat"] == "CycloneDX"
    assert cdx_doc["specVersion"] == "1.5"
    assert len(cdx_doc["components"]) >= 50
    assert all(c["purl"].startswith("pkg:pypi/") for c in cdx_doc["components"])

    spdx_1 = sbom.render_sbom(sbom.generate_sbom(fmt="spdx", requirements=lock))
    spdx_2 = sbom.render_sbom(sbom.generate_sbom(fmt="spdx", requirements=lock))
    assert spdx_1 == spdx_2
    spdx_doc = json.loads(spdx_1)
    assert spdx_doc["spdxVersion"] == "SPDX-2.3"
    assert spdx_doc["dataLicense"] == "CC0-1.0"
    assert len(spdx_doc["packages"]) == len(cdx_doc["components"]) + 1

    out_path = tmp_path / "sbom.cdx.json"
    out_path.write_text(cdx_1, encoding="utf-8")
    ok = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_sbom.py"), "--requirements", str(lock), "--format", "cyclonedx", "--output", str(out_path), "--check"],
        capture_output=True,
        text=True,
    )
    assert ok.returncode == 0, ok.stderr

    # Negative control: tampered SBOM must fail --check.
    out_path.write_text(cdx_1 + "\n", encoding="utf-8")
    bad = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_sbom.py"), "--requirements", str(lock), "--format", "cyclonedx", "--output", str(out_path), "--check"],
        capture_output=True,
        text=True,
    )
    assert bad.returncode != 0


def test_oss_documents_codeowners_staging_and_schema_coverage():
    assert (ROOT / "SECURITY.md").is_file()
    assert (ROOT / "CHANGELOG.md").is_file()
    contrib = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert "AGENTS.md#canonical-reading-order" in contrib

    # .github/CODEOWNERS MUST NOT be committed in a Draft PR (FOUNDER_ONLY_PATHS).
    assert not (ROOT / ".github" / "CODEOWNERS").exists()
    proposed = (ROOT / "docs" / "collaboration" / "CODEOWNERS.proposed").read_text(encoding="utf-8")
    for required_path in (
        "/constitution/",
        "/authority/",
        "/identity/",
        "/policy/consequence_gate.py",
        "/governance/integrity/",
        "/.github/",
        "/AGENTS.md",
        "/CLAUDE.md",
        "/GEMINI.md",
    ):
        assert required_path in proposed
    assert "@dababiyoda" in proposed

    api_doc = (ROOT / "docs" / "API_AND_SCHEMAS.md").read_text(encoding="utf-8")
    schemas = sorted(p.name for p in (ROOT / "contracts").glob("*.schema.json"))
    assert len(schemas) == 28
    for schema_name in schemas:
        assert schema_name in api_doc, f"{schema_name} missing from docs/API_AND_SCHEMAS.md"

    docs_readme = (ROOT / "docs" / "README.md").read_text(encoding="utf-8")
    assert "API_AND_SCHEMAS.md" in docs_readme

    sop = (ROOT / "docs" / "collaboration" / "PRODUCTION_LINE_SOP.md").read_text(encoding="utf-8")
    assert "#539" in sop
    assert "does not yet cover `refs/tags/archive/lineage/*`" in sop


def test_founder_merge_queue_guards_and_dry_run_content():
    script = ROOT / "scripts" / "founder_merge_queue.sh"
    assert subprocess.run(["bash", "-n", str(script)], capture_output=True).returncode == 0

    dry = subprocess.run(["bash", str(script), "--dry-run"], capture_output=True, text=True)
    assert dry.returncode == 0, dry.stderr
    for needle in (
        "584",
        "8013119170",
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        "if tunnel:",
        "DALEOBANKS #112",
        "WMI #53",
        "ahead_by: 13, behind_by: 1017",
        "30362853",
        "30362870",
        "30362859",
        "30362871",
        "CODEOWNERS.proposed",
        "#539",
        "v1.0.0",
        "LIVE=true",
        "build-your-own-x",
    ):
        assert needle in dry.stdout, f"missing {needle!r} in founder_merge_queue.sh output"

    for env_override in ({"LIVE": "true"}, {"TARGET_PR": "584"}, {"TARGET_PR": "182"}, {"TARGET_BRANCH": "main"}):
        proc = subprocess.run(
            ["bash", str(script), "--dry-run"],
            capture_output=True,
            text=True,
            env={**__import__("os").environ, **env_override},
        )
        assert proc.returncode != 0, f"expected refusal for {env_override}"
