"""Inbound MCP `tools/call` -> kernel Proposal (#28). Data in, proposal out.

An MCP client is an outside party. What it sends can fill `payload` and nothing
else: action class, target, consequence class, capability, evidence and identity
come from a table the kernel holds. Executing the proposal is the Consequence
Gate's decision, with a grant this module cannot issue.

This is the boundary only. There is no MCP server or client here and no socket;
exposing one is an external surface and needs its own authorization.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from policy.engine import Proposal

__all__ = ["ToolBinding", "MCPRefused", "to_proposal"]

MAX_ARGUMENT_BYTES = 64_000


class MCPRefused(ValueError):
    """Not a call the kernel offers. `error()` is the JSON-RPC reply."""

    def __init__(self, message: str, *, request_id=None, code: int = -32602):
        super().__init__(message)
        self.request_id, self.code = request_id, code

    def error(self) -> dict:
        return {"jsonrpc": "2.0", "id": self.request_id,
                "error": {"code": self.code, "message": str(self)}}


@dataclass(frozen=True)
class ToolBinding:
    """What one tool name means to the kernel. Written by an operator."""
    action_class: str
    target: str
    consequence_class: str
    requested_capability: str
    expected_outcome: str
    input_schema: dict
    estimated_cost_usd: float = 0.0


def to_proposal(message: dict, *, tools: dict[str, ToolBinding], actor: str,
                legal_principal: str, evidence_confidence: float,
                evidence_refs: list[str]) -> Proposal:
    """`actor` is the passport of the authenticated session, never the message's
    claim. Raises `MCPRefused` for anything that is not a bound tool call."""
    import jsonschema

    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        raise MCPRefused("not a JSON-RPC 2.0 request", code=-32600)
    rid = message.get("id")
    if isinstance(rid, bool) or not isinstance(rid, (str, int)):
        raise MCPRefused("a tools/call request needs an id", code=-32600)
    if message.get("method") != "tools/call":
        raise MCPRefused("only tools/call is accepted", request_id=rid, code=-32601)
    params = message.get("params")
    if not isinstance(params, dict):
        raise MCPRefused("params must be an object", request_id=rid)
    name, arguments = params.get("name"), params.get("arguments", {})
    binding = tools.get(name) if isinstance(name, str) else None
    if binding is None:
        raise MCPRefused(f"Unknown tool: {str(name)[:80]}", request_id=rid)
    try:
        size = len(json.dumps(arguments, allow_nan=False).encode())
        jsonschema.Draft202012Validator(binding.input_schema).validate(arguments)
    except (ValueError, TypeError, jsonschema.ValidationError) as exc:
        raise MCPRefused(f"invalid arguments for {name}: "
                         f"{getattr(exc, 'message', exc)}", request_id=rid) from None
    if not isinstance(arguments, dict) or size > MAX_ARGUMENT_BYTES:
        raise MCPRefused(f"arguments for {name} must be an object of at most "
                         f"{MAX_ARGUMENT_BYTES} bytes", request_id=rid)
    return Proposal(
        actor=actor, legal_principal=legal_principal, action_class=binding.action_class,
        objective=f"mcp.{name}", payload={"mcp_tool": name, "arguments": arguments},
        target=binding.target, consequence_class=binding.consequence_class,
        evidence_confidence=evidence_confidence, evidence_refs=list(evidence_refs),
        estimated_cost_usd=binding.estimated_cost_usd,
        requested_capability=binding.requested_capability,
        expected_outcome=binding.expected_outcome)
