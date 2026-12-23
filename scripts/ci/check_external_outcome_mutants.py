#!/usr/bin/env python3
"""An external act that was started and never answered stays unknown: each rule that keeps it so must fail its test.

Mutates scratch copies only. Usage: ``python scripts/ci/check_external_outcome_mutants.py``.
"""
from __future__ import annotations

from mutation_harness import run

TESTS = "tests/unit/test_greg_external_outcome_unknown.py"
GATEWAY, TOOLS = "foundry/systems/mcp_gateway.py", "greg/mcp_tools.py"
REMOTE, BRIDGE = "greg/mcp_remote.py", "greg/daleobanks_bridge.py"

MUTANTS = [
    (GATEWAY, "a called tool is not marked", '            progress["unknown"] = True\n', ''),
    (GATEWAY, "a refusal before the tool ran reads as unknown",
     'progress["unknown"] = exc.code not in (INVALID_PARAMS, METHOD_NOT_FOUND)', 'progress["unknown"] = True'),
    (GATEWAY, "a lost connection reads as a refusal",
     'progress["unknown"] = exc.code not in (INVALID_PARAMS, METHOD_NOT_FOUND)', 'progress["unknown"] = False'),
    (GATEWAY, "a failure the tool reports reads as unknown", '                progress["unknown"] = False\n', ''),
    (GATEWAY, "a second provider repeats a tool that may have acted",
     'if commits and progress.get("unknown"):', 'if False:'),
    (GATEWAY, "an unknown outcome is reported as not executed",
     'if run.state == "reconciliation_required" else', 'if False else'),
    (REMOTE, "the remote client does not say it", '"unknown": bool(progress.get("unknown")),', '"unknown": False,'),
    (TOOLS, "an installed tool's crash is a refusal",
     'OutcomeUnknown if acts and progress.get("unknown") else CapabilityError', 'CapabilityError'),
    (TOOLS, "a read-only call's crash is unknown", 'if acts and progress.get("unknown") else',
     'if progress.get("unknown") else'),
    (TOOLS, "an answer too long to keep is a refusal", 'raise (OutcomeUnknown if acts else CapabilityError)',
     'raise (CapabilityError)'),
    (TOOLS, "a remote timeout is a refusal", 'raise OutcomeUnknown(f"MCP server {server}: no answer',
     'raise CapabilityError(f"MCP server {server}: no answer'),
    (TOOLS, "a silent remote client is a refusal", 'raise OutcomeUnknown(f"MCP server {server}: GREG\'s client failed',
     'raise CapabilityError(f"MCP server {server}: GREG\'s client failed'),
    (TOOLS, "a remote error that does not say is a refusal", 'answer.get("unknown", True)', 'answer.get("unknown")'),
    (TOOLS, "a remote answer too long to keep is a refusal",
     '        raise OutcomeUnknown("the server\'s answer exceeds', '        raise CapabilityError("the server\'s answer exceeds'),
    (BRIDGE, "a publish that was asked for and crashed is a refusal",
     'OutcomeUnknown if ASKED in (proc.stderr or "") else CapabilityError', 'CapabilityError'),
    (BRIDGE, "a publish that was asked for and answered garbage is a refusal",
     'raise failure("DALEOBANKS produced unreadable', 'raise CapabilityError("DALEOBANKS produced unreadable'),
    (BRIDGE, "a publish that failed before it was asked for is unknown",
     'OutcomeUnknown if ASKED in (proc.stderr or "") else CapabilityError', 'OutcomeUnknown'),
]


if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="external-outcome-mutants-"))
