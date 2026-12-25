#!/usr/bin/env python3
"""Deterministic pure-stdlib SBOM generator (CycloneDX 1.5 JSON & SPDX 2.3 JSON).

Supports offline parsing of ``requirements.lock`` (or reading installed distributions
via ``importlib.metadata`` when ``--requirements`` is omitted). Enriches license
metadata from installed package ``METADATA`` when available locally without making
any network calls.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import importlib.metadata as importlib_metadata
import json
from pathlib import Path
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from provenance.digests import sha256_json  # noqa: E402

DEFAULT_LOCK = ROOT / "requirements.lock"
DEFAULT_PROJECT_NAME = "uniimente-kernel"
DEFAULT_PROJECT_VERSION = "1.0.0-rc1"

_PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([A-Za-z0-9._+!-]+)\s*(?:;.*)?$")


@dataclass(frozen=True)
class PackageEntry:
    name: str
    normalized_name: str
    version: str
    license_id: str | None = None

    @property
    def purl(self) -> str:
        return f"pkg:pypi/{self.normalized_name}@{self.version}"


def _normalize_name(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _installed_licenses() -> dict[str, str]:
    found: dict[str, str] = {}
    for dist in importlib_metadata.distributions():
        raw_name = dist.metadata.get("Name") or getattr(dist, "name", "")
        if not raw_name:
            continue
        lic = (dist.metadata.get("License-Expression") or dist.metadata.get("License") or "").strip()
        if lic and "\n" not in lic and len(lic) <= 64 and lic.upper() not in ("UNKNOWN", "NONE"):
            found[_normalize_name(raw_name)] = lic
    return found


def load_packages_from_lock(lock_path: Path) -> list[PackageEntry]:
    if not lock_path.is_file():
        raise FileNotFoundError(f"requirements lockfile not found: {lock_path}")
    lic_map = _installed_licenses()
    seen: dict[str, PackageEntry] = {}
    for lineno, raw_line in enumerate(lock_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        match = _PIN_RE.match(line)
        if not match:
            raise ValueError(f"{lock_path}:{lineno}: expected exact 'name==version' pin, got {line!r}")
        name, version = match.group(1), match.group(2)
        norm = _normalize_name(name)
        seen[norm] = PackageEntry(
            name=name,
            normalized_name=norm,
            version=version,
            license_id=lic_map.get(norm),
        )
    return [seen[k] for k in sorted(seen)]


def load_packages_from_env() -> list[PackageEntry]:
    seen: dict[str, PackageEntry] = {}
    lic_map = _installed_licenses()
    for dist in importlib_metadata.distributions():
        name = dist.metadata.get("Name") or getattr(dist, "name", "")
        if not name:
            continue
        norm = _normalize_name(name)
        seen[norm] = PackageEntry(
            name=name,
            normalized_name=norm,
            version=dist.version,
            license_id=lic_map.get(norm),
        )
    return [seen[k] for k in sorted(seen)]


def _content_digest(packages: list[PackageEntry], project_name: str, project_version: str) -> str:
    payload = {
        "project": project_name,
        "version": project_version,
        "packages": [{"name": p.normalized_name, "version": p.version} for p in packages],
    }
    return sha256_json(payload).removeprefix("sha256:")


def build_cyclonedx(
    packages: list[PackageEntry],
    *,
    project_name: str = DEFAULT_PROJECT_NAME,
    project_version: str = DEFAULT_PROJECT_VERSION,
) -> dict[str, Any]:
    digest = _content_digest(packages, project_name, project_version)
    serial = (
        f"urn:uuid:{digest[0:8]}-{digest[8:12]}-5{digest[13:16]}-"
        f"{'8' + digest[17:20]}-{digest[20:32]}"
    )
    components: list[dict[str, Any]] = []
    for pkg in packages:
        comp: dict[str, Any] = {
            "type": "library",
            "bom-ref": pkg.purl,
            "name": pkg.name,
            "version": pkg.version,
            "purl": pkg.purl,
        }
        if pkg.license_id:
            comp["licenses"] = [{"license": {"name": pkg.license_id}}]
        components.append(comp)
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "serialNumber": serial,
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "name": project_name,
                "version": project_version,
            },
            "properties": [
                {"name": "uniimente:content_sha256", "value": digest},
                {"name": "uniimente:generator", "value": "scripts/generate_sbom.py"},
            ],
        },
        "components": components,
    }


def build_spdx(
    packages: list[PackageEntry],
    *,
    project_name: str = DEFAULT_PROJECT_NAME,
    project_version: str = DEFAULT_PROJECT_VERSION,
) -> dict[str, Any]:
    digest = _content_digest(packages, project_name, project_version)
    doc_spdx_id = "SPDXRef-DOCUMENT"
    root_spdx_id = "SPDXRef-Package-root"
    spdx_packages: list[dict[str, Any]] = [
        {
            "SPDXID": root_spdx_id,
            "name": project_name,
            "versionInfo": project_version,
            "downloadLocation": "NOASSERTION",
            "filesAnalyzed": False,
        }
    ]
    relationships: list[dict[str, str]] = [
        {
            "spdxElementId": doc_spdx_id,
            "relationshipType": "DESCRIBES",
            "relatedSpdxElement": root_spdx_id,
        }
    ]
    for pkg in packages:
        safe_id = re.sub(r"[^A-Za-z0-9.-]", "-", f"{pkg.normalized_name}-{pkg.version}")
        spdx_id = f"SPDXRef-Package-{safe_id}"
        spdx_packages.append(
            {
                "SPDXID": spdx_id,
                "name": pkg.name,
                "versionInfo": pkg.version,
                "downloadLocation": "NOASSERTION",
                "filesAnalyzed": False,
                "licenseDeclared": pkg.license_id or "NOASSERTION",
                "externalRefs": [
                    {
                        "referenceCategory": "PACKAGE-MANAGER",
                        "referenceType": "purl",
                        "referenceLocator": pkg.purl,
                    }
                ],
            }
        )
        relationships.append(
            {
                "spdxElementId": root_spdx_id,
                "relationshipType": "DEPENDS_ON",
                "relatedSpdxElement": spdx_id,
            }
        )
    return {
        "spdxVersion": "SPDX-2.3",
        "dataLicense": "CC0-1.0",
        "SPDXID": doc_spdx_id,
        "name": f"{project_name}-{project_version}",
        "documentNamespace": f"https://uniimente.internal/spdx/{project_name}/{project_version}/{digest}",
        "creationInfo": {
            "creators": ["Tool: scripts/generate_sbom.py"],
            "created": "2026-12-24T00:00:00Z",
        },
        "packages": spdx_packages,
        "relationships": relationships,
    }


def render_sbom(doc: dict[str, Any]) -> str:
    return json.dumps(doc, indent=2, sort_keys=True) + "\n"


def generate_sbom(
    *,
    fmt: str = "cyclonedx",
    requirements: Path | None = None,
    project_name: str = DEFAULT_PROJECT_NAME,
    project_version: str = DEFAULT_PROJECT_VERSION,
) -> dict[str, Any]:
    packages = load_packages_from_lock(requirements) if requirements is not None else load_packages_from_env()
    if fmt == "cyclonedx":
        return build_cyclonedx(packages, project_name=project_name, project_version=project_version)
    if fmt == "spdx":
        return build_spdx(packages, project_name=project_name, project_version=project_version)
    raise ValueError(f"unsupported SBOM format {fmt!r}; expected 'cyclonedx' or 'spdx'")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--format", choices=("cyclonedx", "spdx"), default="cyclonedx")
    parser.add_argument("--requirements", type=Path, default=None, help="Offline requirements.lock path")
    parser.add_argument("--output", type=Path, default=None, help="Write SBOM JSON to file")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate deterministic SBOM generation; if --output exists, require byte-exact match",
    )
    parser.add_argument("--project-name", default=DEFAULT_PROJECT_NAME)
    parser.add_argument("--project-version", default=DEFAULT_PROJECT_VERSION)
    args = parser.parse_args(argv)

    req_path = args.requirements if args.requirements is not None else (DEFAULT_LOCK if DEFAULT_LOCK.is_file() else None)
    doc = generate_sbom(
        fmt=args.format,
        requirements=req_path,
        project_name=args.project_name,
        project_version=args.project_version,
    )
    rendered = render_sbom(doc)

    if args.check:
        if args.output is not None:
            if not args.output.is_file():
                print(f"ERROR: SBOM output missing: {args.output}", file=sys.stderr)
                return 1
            existing = args.output.read_text(encoding="utf-8")
            if existing != rendered:
                print(f"ERROR: SBOM drift detected in {args.output}", file=sys.stderr)
                return 1
        # Verify structural validity deterministically against a fresh regeneration.
        second = render_sbom(
            generate_sbom(
                fmt=args.format,
                requirements=req_path,
                project_name=args.project_name,
                project_version=args.project_version,
            )
        )
        if rendered != second:
            print("ERROR: non-deterministic SBOM output", file=sys.stderr)
            return 1
        count = len(doc["components"]) if args.format == "cyclonedx" else len(doc["packages"]) - 1
        if count <= 0:
            print("ERROR: SBOM contains zero packages", file=sys.stderr)
            return 1
        print(f"OK: {args.format} SBOM valid and deterministic ({count} packages).")
        return 0

    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered, encoding="utf-8")
        return 0
    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
