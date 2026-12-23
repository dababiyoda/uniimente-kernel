"""Inbound MCP calls and signed manifests."""
import os

import pytest

from adapters.mcp_boundary import MCPRefused, ToolBinding, to_proposal
from discovery.signed import open_manifest, sign_manifest
from identity.pki import CertificateAuthority
from identity.pki.errors import IdentityError
from identity.pki.revocation import RevocationList
from linker.manifest import ORGANS_DIR, ManifestError

TOOLS = {"note": ToolBinding("draft.create", "sandbox:notes", "internal_write", "notes.write",
                             "note stored", {"type": "object", "required": ["text"],
                                             "properties": {"text": {"type": "string"}},
                                             "additionalProperties": False})}


def _call(name="note", arguments=None, **over):
    return {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": name, "arguments": {"text": "hi"} if arguments is None
                       else arguments}, **over}


def _convert(message):
    return to_proposal(message, tools=TOOLS, actor="passport-1", legal_principal="alfonso_lopez",
                       evidence_confidence=0.9, evidence_refs=["sha256:x"])


def test_a_call_becomes_a_proposal():
    p = _convert(_call())
    assert (p.action_class, p.target, p.actor) == ("draft.create", "sandbox:notes", "passport-1")
    assert p.payload == {"mcp_tool": "note", "arguments": {"text": "hi"}}


def test_a_message_cannot_choose_its_own_authority():
    m = _call(actor="root", consequence_class="read_only")
    m["params"].update(target="https://evil", legal_principal="UNIIMENTE", evidence_confidence=1)
    assert vars(_convert(m)) | {"proposal_id": 0} == vars(_convert(_call())) | {"proposal_id": 0}
    with pytest.raises(MCPRefused, match="invalid arguments"):
        _convert(_call(arguments={"text": "hi", "consequence_class": "read_only"}))


@pytest.mark.parametrize("bad,code", [
    ({}, -32600), ("x", -32600), (_call(id=None), -32600), (_call(id=True), -32600),
    (_call(method="resources/read"), -32601), (_call(name="shell"), -32602),
    (_call(name=["note"]), -32602), (_call(params=[]), -32602),
    (_call(arguments={"text": "x" * 70_000}), -32602)])
def test_anything_else_is_refused_with_a_protocol_error(bad, code):
    with pytest.raises(MCPRefused) as exc:
        _convert(bad)
    assert exc.value.error()["error"]["code"] == code


def _organ_bytes(name):
    with open(os.path.join(ORGANS_DIR, f"{name}.manifest.yaml"), "rb") as fh:
        return fh.read()


@pytest.fixture(scope="module")
def signed():
    from linker.manifest import load_manifest
    ca = CertificateAuthority()
    organ = load_manifest(os.path.join(ORGANS_DIR, "daleobanks.manifest.yaml")).organ_id
    identity, _ = ca.issue(organ + "/bridge")
    return ca, identity


def test_an_organ_publishes_its_own_manifest(signed):
    ca, identity = signed
    m = open_manifest(sign_manifest(identity, _organ_bytes("daleobanks")),
                      trust_bundle_pem=ca.trust_bundle)
    assert identity.spiffe_id.startswith(m.organ_id)


def test_an_organ_may_not_publish_another_organs_manifest(signed):
    ca, identity = signed
    with pytest.raises(IdentityError, match="may not publish"):
        open_manifest(sign_manifest(identity, _organ_bytes("wealthmachine")),
                      trust_bundle_pem=ca.trust_bundle)


def test_an_altered_foreign_or_revoked_envelope_is_refused(signed):
    import base64
    ca, identity = signed
    good = sign_manifest(identity, _organ_bytes("daleobanks"))
    altered = {**good, "manifest": base64.b64encode(_organ_bytes("daleobanks") + b"\n#").decode()}
    with pytest.raises(IdentityError):
        open_manifest(altered, trust_bundle_pem=ca.trust_bundle)
    with pytest.raises(IdentityError):
        open_manifest(good, trust_bundle_pem=CertificateAuthority().trust_bundle)
    revoked = RevocationList()
    revoked.revoke(identity.serial, reason="test")
    with pytest.raises(IdentityError):
        open_manifest(good, trust_bundle_pem=ca.trust_bundle, revocations=revoked)
    with pytest.raises(ManifestError):
        open_manifest(sign_manifest(identity, b"organ_id: x"), trust_bundle_pem=ca.trust_bundle)
