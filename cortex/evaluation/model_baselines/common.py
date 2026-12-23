"""Freeze, pinned-model identity and model probe shared by the two model-gated evaluations.

A freeze has two parts. ``inputs`` (items, instrument code, rule, pinned model) must be byte-identical at the run or
the held-out partition is refused. ``system`` (every other repository file the run can import) is the code under
test: it may move while no held-out outcome exists, so the run records which of its files changed since the freeze.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Mapping

from provenance.digests import sha256_file, sha256_json, utc_now_z

from ..closure import ROOT, code_closure

HERE = Path(__file__).resolve().parent
# Read from the registries on 2026-12-23: the manifest from registry.ollama.ai (its license layer hashes to
# ``license_sha256`` and greg.licensing reads that text as Apache-2.0), the image index from Docker Hub.
PINS = {
    "model": "qwen2.5:7b",
    "manifest_sha256": "845dbda0ea48ed749caafd9e6037047aa19acfcfd82e704d7ca97d631a0b697e",
    "license": "Apache-2.0",
    "license_sha256": "832dd9e00a68dd83b3c3fb9f5588dad7dcf337a0db50f7d9483f310cd292e92e",
    "runtime": "ollama 0.40.25",
    "runtime_image": "docker.io/ollama/ollama@sha256:d77166071334b4e4f1047054cbf9492e444b2d34dcd4b4dea571ef3aeeed896d",
    "context_length": 8192, "max_tokens": 1024, "timeout_seconds": 300.0,
}
EVIDENCE = ROOT / "docs" / "evidence" / "greg-model-baselines"


class Refused(RuntimeError):
    """The evaluation may not run or may not be read as evidence; the message is the exact reason."""


def model_identity(models_dir: str | None = None) -> dict:
    """The installed model's manifest digest and license, read from the local store. Refused unless it is the pin."""
    from greg.licensing import ollama_model
    found = ollama_model(PINS["model"], models_dir)
    if found is None:
        raise Refused(f"{PINS['model']} is in no Ollama store this process can read (OLLAMA_MODELS), so neither its "
                      "digest nor its license is known")
    digest = found["subject"].get("manifest_sha256")
    if digest != PINS["manifest_sha256"]:
        raise Refused(f"{PINS['model']} has manifest {digest}, not the pinned {PINS['manifest_sha256']}")
    if found["held"]:
        raise Refused(f"{PINS['model']} is held by GREG's license reader: {found['reason']}")
    return {"model": PINS["model"], "manifest_sha256": digest, "license_verdict": found["verdict"],
            "weights": found["subject"]["weights"]}


def model_or_reason(client: Any = None) -> tuple[Any | None, dict | None, str | None]:
    """(client, identity, None), or (None, None, the exact reason no pinned local model can be used)."""
    from egregore.local_model import LocalModelClient, LocalModelConfig
    try:
        client = client or LocalModelClient(LocalModelConfig.from_env())
        for key in ("model", "max_tokens", "timeout_seconds"):   # a clipped or hurried model is not the baseline
            if getattr(client.config, key) != PINS[key]:
                raise Refused(f"the client's {key} is {getattr(client.config, key)!r}, not the pinned {PINS[key]!r}")
        identity = model_identity()
        client.complete("Return {\"ok\": true} as JSON.", "{}")
        return client, identity, None
    except (OSError, ValueError, Refused) as exc:   # ContractError is a ValueError; URLError and timeouts are OSError
        return None, None, f"{type(exc).__name__}: {exc}"


def files(paths) -> dict[str, str]:
    return {p: sha256_file(ROOT / p) for p in sorted(paths)}


def system_files(entry_points, instrument) -> dict[str, str]:
    return files(set(code_closure(entry_points, packages=("greg/cognition",))) - set(instrument))


def write_freeze(path: Path, schema: str, inputs: Mapping, system: Mapping) -> str:
    if path.exists():
        raise Refused(f"refusing to overwrite {path.name}: a changed instrument is a new version with fresh items")
    path.write_text(json.dumps({"schema": schema, "frozen_at": utc_now_z(), "inputs": inputs, "system": system},
                               indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return sha256_file(path)


def check_freeze(path: Path, inputs: Mapping, system: Mapping) -> dict:
    """The freeze binding for a held-out run. Refused when any frozen input differs."""
    if not path.exists():
        raise Refused(f"held-out refused: no freeze {path.name}")
    frozen = json.loads(path.read_text(encoding="utf-8"))
    if sha256_json(frozen["inputs"]) != sha256_json(inputs):
        changed = sorted(k for k in set(inputs) | set(frozen["inputs"]) if frozen["inputs"].get(k) != inputs.get(k))
        raise Refused(f"held-out refused: frozen inputs changed: {changed}")
    moved = sorted(p for p in set(system) | set(frozen["system"]) if frozen["system"].get(p) != system.get(p))
    return {"freeze_sha256": sha256_file(path), "frozen_at": frozen["frozen_at"], "system_changed_since_freeze": moved}


def refuse_second_look(freeze_sha256: str, folder: Path | None = None) -> None:
    """One look: a committed result of this freeze that reached a verdict closes the held-out partition."""
    for path in sorted((folder or EVIDENCE).rglob("*result*.json")):
        found = json.loads(path.read_text(encoding="utf-8"))
        if (found.get("freeze") or {}).get("freeze_sha256") == freeze_sha256 and \
                (found.get("verdict") or {}).get("verdict") != "NOT_RUN":
            raise Refused(f"held-out refused: {path.name} already holds this freeze's one look")


def provenance() -> dict:
    """Where a run happened. A GitHub run id lets a reader find every other dispatch of the same freeze."""
    return {"run_at": utc_now_z(), "github_run_id": os.getenv("GITHUB_RUN_ID"),
            "github_run_attempt": os.getenv("GITHUB_RUN_ATTEMPT"), "commit": os.getenv("GITHUB_SHA")}


def write_json(path: str | Path, value: Any) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(value, indent=1, sort_keys=True, default=str) + "\n", encoding="utf-8")
