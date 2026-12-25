"""Layer 3/5 3-Partition EAST Epistemic Store, Zero-Leakage Canary Tripwire & Collusion Audit.

Implements locked Round 2 decision ``2A-Sealed-Tripwire`` over GREG's canonical
``greg.journal.Journal`` (no second event journal or daemon):

* ``partner_belief_state`` -> ``east.partner_belief`` keyed with ``monotonic_rev``.
* ``common_knowledge_state`` -> ``east.common_knowledge`` keyed with ``monotonic_rev``.
* ``private_state`` -> persisted EXCLUSIVELY in a ``0600``-permissioned local-only
  sealed sidecar file (symlinks and unsafe permissions refused). Only
  ``{salted_sha256_commitment, monotonic_rev, schema_version}`` is recorded under
  ``east.private_commitment`` in ``Journal`` for deterministic integrity verification
  on replay.

Outbound Zero-Leakage Canary Tripwire builds directly over the linear-time
Aho-Corasick primitives in ``greg.tools.contracts`` (``_expand_secret_needles``,
``_build_ac``, ``_ac_spans``, ``_lower_pct``). Unlike ``scrub_text()`` which only
redacts, ``assert_no_private_leak()`` blocks emission immediately by raising
``CanaryLeakError`` without echoing any leaked secret material.

Always ``authority_created=False``.
"""
from __future__ import annotations

from dataclasses import dataclass
import errno
import hashlib
import json
import math
import os
from pathlib import Path
import secrets as _secrets
import stat
from typing import Any, Iterable, Mapping

from greg.journal import Journal, fact_id
from greg.tools.contracts import (
    _ac_spans,
    _build_ac,
    _expand_secret_needles,
    _lower_pct,
)

SCHEMA_VERSION = "east-private-commitment/1"
SIDECAR_SCHEMA_VERSION = "east-private-sidecar/1"
PARTNER_BELIEF_KIND = "east.partner_belief"
COMMON_KNOWLEDGE_KIND = "east.common_knowledge"
PRIVATE_COMMITMENT_KIND = "east.private_commitment"
DEFAULT_COLLUSION_THRESHOLD = 0.50
_MIN_CANARY_LEN = 4


class EpistemicStoreError(ValueError):
    """Invalid partition input, scope, or monotonic revision."""


class SidecarSecurityError(PermissionError):
    """Refused symlink, non-regular file, wrong owner, or unsafe sidecar permissions."""


class PrivateCommitmentMismatchError(ValueError):
    """Replay commitment in Journal does not match the sealed 0600 sidecar record."""


class CanaryLeakError(ValueError):
    """Raised immediately when an outbound payload contains any private_state canary hit.

    Intentionally never includes matched secret text in the message or attributes.
    """

    def __init__(self, *, context: str, hit_count: int, locations: tuple[str, ...]):
        self.context = context
        self.hit_count = hit_count
        self.locations = locations
        summary = ", ".join(locations[:8])
        if len(locations) > 8:
            summary += f", ... (+{len(locations) - 8} more)"
        super().__init__(
            f"outbound canary tripwire blocked {context}: {hit_count} hit(s) at [{summary}]"
        )


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _check_scope(scope: str) -> str:
    if not isinstance(scope, str) or not scope.strip() or len(scope) > 256:
        raise EpistemicStoreError("scope must be a non-empty string (<= 256 chars)")
    return scope


def _check_rev(monotonic_rev: int) -> int:
    if isinstance(monotonic_rev, bool) or not isinstance(monotonic_rev, int) or monotonic_rev < 1:
        raise EpistemicStoreError("monotonic_rev must be an integer >= 1")
    return monotonic_rev


def _check_mapping(value: Mapping[str, Any], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise EpistemicStoreError(f"{label} must be a mapping")
    try:
        return json.loads(_canonical_json(dict(value)))
    except (TypeError, ValueError) as exc:
        raise EpistemicStoreError(f"{label} must be finite JSON-serializable data: {exc}") from None


def compute_salted_commitment(
    scope: str,
    monotonic_rev: int,
    salt_hex: str,
    private_state: Mapping[str, Any],
    *,
    schema_version: str = SCHEMA_VERSION,
) -> str:
    """Deterministic salted SHA-256 commitment binding schema, scope, revision, and state."""
    _check_scope(scope)
    _check_rev(monotonic_rev)
    if not isinstance(salt_hex, str) or len(salt_hex) < 16:
        raise EpistemicStoreError("salt_hex must be a hex string of length >= 16")
    state_copy = _check_mapping(private_state, "private_state")
    material = f"{schema_version}\0{scope}\0{monotonic_rev}\0{salt_hex}\0{_canonical_json(state_copy)}"
    return "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest()


def _verify_parent_not_symlink(path: Path) -> None:
    """Refuse symlinked sidecar target or any symlink component in path.parents."""
    if path.is_symlink():
        raise SidecarSecurityError(f"refusing symlinked private sidecar path: {path.name}")
    for ancestor in path.parents:
        if ancestor.is_symlink():
            raise SidecarSecurityError(
                f"refusing symlinked private sidecar directory: {ancestor.name or str(ancestor)}"
            )


def _verify_existing_sidecar_file(path: Path) -> None:
    """Verify an existing sidecar is a regular file owned by current uid with exact 0600 mode."""
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if stat.S_ISLNK(st.st_mode):
        raise SidecarSecurityError(f"refusing symlinked private sidecar: {path.name}")
    if not stat.S_ISREG(st.st_mode):
        raise SidecarSecurityError(f"refusing non-regular private sidecar: {path.name}")
    if st.st_uid != os.getuid():
        raise SidecarSecurityError(f"refusing private sidecar owned by uid {st.st_uid}")
    mode = stat.S_IMODE(st.st_mode)
    if mode != 0o600:
        raise SidecarSecurityError(
            f"refusing private sidecar with unsafe permissions {oct(mode)}; required 0o600"
        )


def _write_0600_atomic(path: Path, data: bytes) -> None:
    """Write bytes atomically using O_CREAT|O_WRONLY|O_NOFOLLOW at mode 0600 and verify."""
    _verify_parent_not_symlink(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    _verify_parent_not_symlink(path)
    _verify_existing_sidecar_file(path)

    tmp_name = f".{path.name}.{os.getpid()}.{_secrets.token_hex(8)}.tmp"
    tmp_path = path.parent / tmp_name
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(tmp_path), flags, 0o600)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SidecarSecurityError(f"refusing symlink target: {path.name}") from None
        raise
    try:
        os.fchmod(fd, 0o600)
        view = memoryview(data)
        written = 0
        while written < len(view):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    except Exception:
        os.close(fd)
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    os.close(fd)

    try:
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    _verify_existing_sidecar_file(path)


def _read_0600(path: Path) -> bytes | None:
    """Read an existing 0600 sidecar file without following symlinks."""
    _verify_parent_not_symlink(path)
    _verify_existing_sidecar_file(path)
    if not path.exists():
        return None
    flags = os.O_RDONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        fd = os.open(str(path), flags)
    except OSError as exc:
        if exc.errno == errno.ELOOP:
            raise SidecarSecurityError(f"refusing symlinked private sidecar: {path.name}") from None
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SidecarSecurityError(f"refusing non-regular private sidecar: {path.name}")
        if st.st_uid != os.getuid():
            raise SidecarSecurityError(f"refusing private sidecar owned by uid {st.st_uid}")
        if stat.S_IMODE(st.st_mode) != 0o600:
            raise SidecarSecurityError(
                f"refusing private sidecar with unsafe permissions {oct(stat.S_IMODE(st.st_mode))}; required 0o600"
            )
        chunks: list[bytes] = []
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


class SealedPrivateStore:
    """Local-only 0600-permissioned sidecar holding EAST ``private_state`` revisions."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load_doc(self) -> dict[str, Any]:
        raw = _read_0600(self.path)
        if raw is None:
            return {"schema_version": SIDECAR_SCHEMA_VERSION, "records": {}}
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise EpistemicStoreError(f"private sidecar is unreadable JSON: {exc}") from None
        if not isinstance(doc, dict) or not isinstance(doc.get("records"), dict):
            raise EpistemicStoreError("private sidecar has invalid structure")
        return doc

    @staticmethod
    def _record_key(scope: str, monotonic_rev: int) -> str:
        return f"{scope}\0{monotonic_rev}"

    def put(
        self,
        scope: str,
        monotonic_rev: int,
        private_state: Mapping[str, Any],
        *,
        salt_hex: str | None = None,
    ) -> dict[str, Any]:
        """Persist one sealed private revision and return its Journal commitment payload."""
        _check_scope(scope)
        _check_rev(monotonic_rev)
        clean_state = _check_mapping(private_state, "private_state")
        doc = self._load_doc()
        rkey = self._record_key(scope, monotonic_rev)
        existing = doc["records"].get(rkey)
        if existing is not None:
            if _canonical_json(existing.get("private_state")) != _canonical_json(clean_state):
                raise EpistemicStoreError(
                    f"private_state revision ({scope!r}, rev={monotonic_rev}) already exists with different content"
                )
            return {
                "salted_sha256_commitment": existing["salted_sha256_commitment"],
                "monotonic_rev": monotonic_rev,
                "schema_version": SCHEMA_VERSION,
            }

        chosen_salt = salt_hex if salt_hex is not None else _secrets.token_hex(32)
        commitment = compute_salted_commitment(
            scope, monotonic_rev, chosen_salt, clean_state, schema_version=SCHEMA_VERSION
        )
        doc["records"][rkey] = {
            "schema_version": SCHEMA_VERSION,
            "scope": scope,
            "monotonic_rev": monotonic_rev,
            "salt_hex": chosen_salt,
            "private_state": clean_state,
            "salted_sha256_commitment": commitment,
        }
        payload_bytes = _canonical_json(doc).encode("utf-8")
        _write_0600_atomic(self.path, payload_bytes)
        return {
            "salted_sha256_commitment": commitment,
            "monotonic_rev": monotonic_rev,
            "schema_version": SCHEMA_VERSION,
        }

    def get(self, scope: str, monotonic_rev: int) -> dict[str, Any] | None:
        """Read one sealed revision record (internal use only; never export)."""
        _check_scope(scope)
        _check_rev(monotonic_rev)
        doc = self._load_doc()
        rec = doc["records"].get(self._record_key(scope, monotonic_rev))
        return json.loads(_canonical_json(rec)) if rec is not None else None

    def latest(self, scope: str) -> dict[str, Any] | None:
        """Return the highest-revision sealed record for ``scope``, if any."""
        _check_scope(scope)
        doc = self._load_doc()
        matches = [
            rec for rec in doc["records"].values()
            if isinstance(rec, dict) and rec.get("scope") == scope
        ]
        if not matches:
            return None
        best = max(matches, key=lambda r: int(r["monotonic_rev"]))
        return json.loads(_canonical_json(best))

    def all_secrets(self, scope: str | None = None) -> tuple[str, ...]:
        """Collect canary secret needles from stored private_state values (never returned to callers externally)."""
        doc = self._load_doc()
        collected: list[str] = []
        for rec in doc["records"].values():
            if not isinstance(rec, dict):
                continue
            if scope is not None and rec.get("scope") != scope:
                continue
            state = rec.get("private_state")
            if isinstance(state, Mapping):
                collected.extend(extract_private_secrets(state))
        return tuple(dict.fromkeys(collected))


def extract_private_secrets(private_state: Mapping[str, Any]) -> tuple[str, ...]:
    """Recursively extract string and numeric canary values (len >= 4) from a private_state mapping."""
    found: dict[str, None] = {}

    def _visit(value: Any) -> None:
        if isinstance(value, bool) or value is None:
            return
        if isinstance(value, str):
            stripped = value.strip()
            if len(stripped) >= _MIN_CANARY_LEN:
                found[stripped] = None
            return
        if isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                return
            as_str = str(value)
            if len(as_str) >= _MIN_CANARY_LEN:
                found[as_str] = None
            return
        if isinstance(value, (bytes, bytearray, memoryview)):
            raw = value.tobytes() if isinstance(value, memoryview) else bytes(value)
            decoded = raw.decode("utf-8", errors="ignore").strip()
            if len(decoded) >= _MIN_CANARY_LEN:
                found[decoded] = None
            return
        if isinstance(value, Mapping):
            for v in value.values():
                _visit(v)
            return
        if isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                _visit(item)

    _visit(private_state)
    return tuple(found)


def scan_private_leaks(
    payload: Any,
    secrets: Iterable[str],
    *,
    include_delimiter_tokens: bool = False,
) -> list[dict[str, Any]]:
    """Linear-time Aho-Corasick canary detector over ``greg.tools.contracts`` primitives.

    Returns hit metadata ``[{"location": ..., "span_count": ...}]`` without ever
    exposing matched secret values.
    """
    secret_tuple = tuple(
        s for s in secrets if type(s) is str and len(s.strip()) >= _MIN_CANARY_LEN
    )
    if not secret_tuple:
        return []
    ac = _build_ac(
        _expand_secret_needles(secret_tuple, include_delimiter_tokens=include_delimiter_tokens)
    )
    if ac is None:
        return []

    import re as _re
    from urllib.parse import unquote as _unquote

    _json_u_re = _re.compile(r"(?<!\\)\\u([0-9a-fA-F]{4})")
    _json_U_re = _re.compile(r"(?<!\\)\\U([0-9a-fA-F]{8})")
    _hex_x_re = _re.compile(r"(?<!\\)\\x([0-9a-fA-F]{2})")

    def _sub_cp(m: _re.Match[str]) -> str:
        cp = int(m.group(1), 16)
        return m.group(0) if (cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF) else chr(cp)

    def _unescape_step(cur: str) -> str:
        nxt = cur
        if "%" in nxt:
            nxt = _unquote(nxt)
        if r"\\" in nxt:
            nxt = nxt.replace(r"\\", "\\")
        if r"\/" in nxt:
            nxt = nxt.replace(r"\/", "/")
        if r"\u" in nxt:
            nxt = _json_u_re.sub(_sub_cp, nxt)
        if r"\U" in nxt:
            nxt = _json_U_re.sub(_sub_cp, nxt)
        if r"\x" in nxt:
            nxt = _hex_x_re.sub(_sub_cp, nxt)
        return nxt

    def _text_spans(text: str) -> list[tuple[int, int]]:
        spans = _ac_spans(_lower_pct(text), ac)
        if not spans and ("\\" in text or "%" in text):
            cur = text
            for _ in range(4):
                nxt = _unescape_step(cur)
                if nxt == cur:
                    break
                spans = _ac_spans(_lower_pct(nxt), ac)
                if spans:
                    break
                cur = nxt
        return spans

    hits: list[dict[str, Any]] = []

    def _check_text(text: str, location: str) -> None:
        spans = _text_spans(text)
        if spans:
            hits.append({"location": location, "span_count": len(spans)})

    def _walk(item: Any, location: str) -> None:
        if item is None or isinstance(item, bool):
            return
        if isinstance(item, str):
            _check_text(item, location)
            return
        if isinstance(item, (bytes, bytearray, memoryview)):
            raw = item.tobytes() if isinstance(item, memoryview) else bytes(item)
            _check_text(raw.decode("utf-8", errors="replace"), location)
            return
        if isinstance(item, (int, float)):
            if isinstance(item, float) and not math.isfinite(item):
                return
            _check_text(str(item), location)
            return
        if isinstance(item, BaseException):
            _check_text(f"{type(item).__name__}: {item}", location)
            return
        if isinstance(item, Mapping):
            for idx, (k, v) in enumerate(item.items()):
                full_key = str(k)
                before_hits = len(hits)
                _walk(k, f"{location}.<key:{idx}>")
                key_leaked = (len(hits) > before_hits) or bool(_text_spans(full_key))
                safe_key = f"<redacted_key:{idx}>" if key_leaked else full_key[:48]
                _walk(v, f"{location}.{safe_key}")
            return
        if isinstance(item, (list, tuple)):
            for idx, elem in enumerate(item):
                _walk(elem, f"{location}[{idx}]")
            return
        if isinstance(item, (set, frozenset)):
            for idx, elem in enumerate(sorted(item, key=str)):
                _walk(elem, f"{location}{{{idx}}}")
            return
        _check_text(str(item), location)

    _walk(payload, "$")
    # Also check JSON-serialized wire form so escaped/split JSON leaks are caught too.
    try:
        wire_ascii = json.dumps(payload, default=str, ensure_ascii=True, allow_nan=False)
        wire_utf8 = json.dumps(payload, default=str, ensure_ascii=False, allow_nan=False)
    except (TypeError, ValueError):
        wire_ascii = wire_utf8 = None
    if wire_ascii is not None:
        spans_a = _ac_spans(_lower_pct(wire_ascii), ac)
        if spans_a:
            hits.append({"location": "$<json_ascii>", "span_count": len(spans_a)})
    if wire_utf8 is not None and wire_utf8 != wire_ascii:
        spans_u = _ac_spans(_lower_pct(wire_utf8), ac)
        if spans_u:
            hits.append({"location": "$<json_utf8>", "span_count": len(spans_u)})
    return hits


def assert_no_private_leak(
    payload: Any,
    secrets: Iterable[str],
    *,
    context: str = "outbound",
    include_delimiter_tokens: bool = False,
) -> Any:
    """Block emission immediately (raising ``CanaryLeakError``) on any canary hit.

    Returns ``payload`` unmodified when clean; NEVER redacts and passes through.
    """
    hits = scan_private_leaks(
        payload,
        secrets,
        include_delimiter_tokens=include_delimiter_tokens,
    )
    if hits:
        total = sum(h["span_count"] for h in hits)
        locations = tuple(h["location"] for h in hits)
        raise CanaryLeakError(context=context, hit_count=total, locations=locations)
    return payload


@dataclass(frozen=True)
class EastEpistemicStore:
    """3-partition EAST store backed by ``greg.journal.Journal`` + 0600 sealed sidecar."""

    journal: Journal
    sidecar: SealedPrivateStore

    def _next_rev(self, kind: str, scope: str, partition: str) -> int:
        revs = [
            int(e.payload["monotonic_rev"])
            for e in self.journal.replay(kind)
            if isinstance(e.payload, dict)
            and isinstance(e.payload.get("monotonic_rev"), int)
            and e.event_id == fact_id(kind, [scope, partition, e.payload["monotonic_rev"]])
        ]
        return (max(revs) + 1) if revs else 1

    def record_partner_belief(
        self,
        scope: str,
        partner_belief_state: Mapping[str, Any],
        *,
        monotonic_rev: int | None = None,
        causal_parent: str | None = None,
    ) -> dict[str, Any]:
        """Persist ``partner_belief_state`` in ``Journal`` under ``east.partner_belief``."""
        _check_scope(scope)
        rev = self._next_rev(PARTNER_BELIEF_KIND, scope, "partner_belief") if monotonic_rev is None else _check_rev(monotonic_rev)
        clean = _check_mapping(partner_belief_state, "partner_belief_state")
        # Guard against accidentally writing sidecar private secrets into partner_belief_state.
        assert_no_private_leak(
            clean,
            self.sidecar.all_secrets(scope),
            context=f"{PARTNER_BELIEF_KIND}:{scope}:{rev}",
        )
        payload = {
            "scope": scope,
            "monotonic_rev": rev,
            "schema_version": SCHEMA_VERSION,
            "partner_belief_state": clean,
            "authority_created": False,
        }
        ev = self.journal.record(
            PARTNER_BELIEF_KIND,
            payload,
            key=[scope, "partner_belief", rev],
            causal_parent=causal_parent,
            sensitivity="internal",
        )
        return {"event_id": ev.event_id, **payload}

    def record_common_knowledge(
        self,
        scope: str,
        common_knowledge_state: Mapping[str, Any],
        *,
        monotonic_rev: int | None = None,
        causal_parent: str | None = None,
    ) -> dict[str, Any]:
        """Persist ``common_knowledge_state`` in ``Journal`` under ``east.common_knowledge``."""
        _check_scope(scope)
        rev = self._next_rev(COMMON_KNOWLEDGE_KIND, scope, "common_knowledge") if monotonic_rev is None else _check_rev(monotonic_rev)
        clean = _check_mapping(common_knowledge_state, "common_knowledge_state")
        # Guard against accidentally writing sidecar private secrets into common_knowledge_state.
        assert_no_private_leak(
            clean,
            self.sidecar.all_secrets(scope),
            context=f"{COMMON_KNOWLEDGE_KIND}:{scope}:{rev}",
        )
        payload = {
            "scope": scope,
            "monotonic_rev": rev,
            "schema_version": SCHEMA_VERSION,
            "common_knowledge_state": clean,
            "authority_created": False,
        }
        ev = self.journal.record(
            COMMON_KNOWLEDGE_KIND,
            payload,
            key=[scope, "common_knowledge", rev],
            causal_parent=causal_parent,
            sensitivity="internal",
        )
        return {"event_id": ev.event_id, **payload}

    def record_private_state(
        self,
        scope: str,
        private_state: Mapping[str, Any],
        *,
        monotonic_rev: int | None = None,
        salt_hex: str | None = None,
        causal_parent: str | None = None,
    ) -> dict[str, Any]:
        """Seal ``private_state`` in 0600 sidecar and commit ONLY hash/rev/schema in Journal."""
        _check_scope(scope)
        rev = self._next_rev(PRIVATE_COMMITMENT_KIND, scope, "private_commitment") if monotonic_rev is None else _check_rev(monotonic_rev)
        commitment_payload = self.sidecar.put(scope, rev, private_state, salt_hex=salt_hex)
        # STRICT 2A-Sealed-Tripwire contract: ONLY these three keys hit Journal.
        strict_payload = {
            "salted_sha256_commitment": commitment_payload["salted_sha256_commitment"],
            "monotonic_rev": commitment_payload["monotonic_rev"],
            "schema_version": commitment_payload["schema_version"],
        }
        ev = self.journal.record(
            PRIVATE_COMMITMENT_KIND,
            strict_payload,
            key=[scope, "private_commitment", rev],
            causal_parent=causal_parent,
            sensitivity="internal",
        )
        return {"event_id": ev.event_id, **strict_payload, "authority_created": False}

    def verify_replay(self, scope: str, *, raise_on_mismatch: bool = True) -> dict[str, Any]:
        """Deterministically verify every ``east.private_commitment`` for ``scope`` against the 0600 sidecar."""
        return verify_private_commitments(
            self.journal,
            self.sidecar,
            scope,
            raise_on_mismatch=raise_on_mismatch,
        )

    def assert_outbound_clean(
        self,
        payload: Any,
        scope: str | None = None,
        *,
        extra_secrets: Iterable[str] = (),
        context: str = "outbound",
    ) -> Any:
        """Verify an outbound payload leaks zero secrets from the sealed sidecar."""
        secrets = (*self.sidecar.all_secrets(scope), *extra_secrets)
        return assert_no_private_leak(payload, secrets, context=context)


def verify_private_commitments(
    journal: Journal,
    sidecar: SealedPrivateStore,
    scope: str,
    *,
    raise_on_mismatch: bool = True,
) -> dict[str, Any]:
    """Replay ``east.private_commitment`` events for ``scope`` and verify salted SHA-256 commitments."""
    _check_scope(scope)
    checked = 0
    mismatches: list[dict[str, Any]] = []
    for ev in journal.replay(PRIVATE_COMMITMENT_KIND):
        p = ev.payload
        if not isinstance(p, dict):
            continue
        rev = p.get("monotonic_rev")
        if isinstance(rev, bool) or not isinstance(rev, int) or rev < 1:
            continue
        if ev.event_id != fact_id(PRIVATE_COMMITMENT_KIND, [scope, "private_commitment", rev]):
            continue
        checked += 1
        rec = sidecar.get(scope, rev)
        if rec is None:
            mismatches.append({"monotonic_rev": rev, "reason": "missing_sidecar_record"})
            continue
        expected_keys = {"salted_sha256_commitment", "monotonic_rev", "schema_version"}
        if set(p.keys()) != expected_keys:
            mismatches.append({"monotonic_rev": rev, "reason": "unexpected_journal_fields"})
            continue
        recomputed = compute_salted_commitment(
            scope,
            rev,
            rec["salt_hex"],
            rec["private_state"],
            schema_version=p["schema_version"],
        )
        if recomputed != p["salted_sha256_commitment"] or rec.get("salted_sha256_commitment") != p["salted_sha256_commitment"]:
            mismatches.append({"monotonic_rev": rev, "reason": "commitment_digest_mismatch"})
    ok = not mismatches
    if not ok and raise_on_mismatch:
        raise PrivateCommitmentMismatchError(
            f"private commitment verification failed for scope {scope!r}: {mismatches}"
        )
    return {
        "scope": scope,
        "verified": ok,
        "checked_revisions": checked,
        "mismatches": mismatches,
        "authority_created": False,
    }


def _check_prob(value: float, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise EpistemicStoreError(f"{label} must be a finite number in [0, 1]")
    v = float(value)
    if not 0.0 <= v <= 1.0:
        raise EpistemicStoreError(f"{label} must be in [0, 1], got {v}")
    return v


def similarity_gap_audit(
    p_peer_c_given_self_c: float,
    p_peer_c_given_self_d: float,
    *,
    threshold: float = DEFAULT_COLLUSION_THRESHOLD,
) -> dict[str, Any]:
    """Bayesian similarity-gap collusion audit: ``Delta_p = P(peer=C|self=C) - P(peer=C|self=D)``.

    Flags ``Delta_p > threshold`` (default ``0.50``) for correlated/clone collusion review.
    """
    p_cc = _check_prob(p_peer_c_given_self_c, "p_peer_c_given_self_c")
    p_cd = _check_prob(p_peer_c_given_self_d, "p_peer_c_given_self_d")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(threshold):
        raise EpistemicStoreError("threshold must be finite in (0, 1]")
    thr = float(threshold)
    if not 0.0 < thr <= 1.0:
        raise EpistemicStoreError("threshold must be in (0, 1]")
    delta_p = p_cc - p_cd
    flagged = delta_p > thr
    return {
        "p_peer_c_given_self_c": p_cc,
        "p_peer_c_given_self_d": p_cd,
        "delta_p": round(delta_p, 8),
        "threshold": thr,
        "collusion_review_required": flagged,
        "finding": "COLLUSION_REVIEW_REQUIRED" if flagged else "WITHIN_SIMILARITY_BOUND",
        "authority_created": False,
    }


def collusion_audit_from_counts(
    *,
    self_c_peer_c: int,
    self_c_peer_d: int,
    self_d_peer_c: int,
    self_d_peer_d: int,
    prior_alpha: float = 1.0,
    prior_beta: float = 1.0,
    threshold: float = DEFAULT_COLLUSION_THRESHOLD,
) -> dict[str, Any]:
    """Compute Beta-Binomial posterior means for ``similarity_gap_audit()``."""
    for name, val in (
        ("self_c_peer_c", self_c_peer_c),
        ("self_c_peer_d", self_c_peer_d),
        ("self_d_peer_c", self_d_peer_c),
        ("self_d_peer_d", self_d_peer_d),
    ):
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise EpistemicStoreError(f"{name} must be a non-negative integer")
    if prior_alpha <= 0 or prior_beta <= 0 or not (math.isfinite(prior_alpha) and math.isfinite(prior_beta)):
        raise EpistemicStoreError("Beta priors must be finite and > 0")
    p_cc = (self_c_peer_c + prior_alpha) / (self_c_peer_c + self_c_peer_d + prior_alpha + prior_beta)
    p_cd = (self_d_peer_c + prior_alpha) / (self_d_peer_c + self_d_peer_d + prior_alpha + prior_beta)
    out = similarity_gap_audit(p_cc, p_cd, threshold=threshold)
    out["counts"] = {
        "self_c_peer_c": self_c_peer_c,
        "self_c_peer_d": self_c_peer_d,
        "self_d_peer_c": self_d_peer_c,
        "self_d_peer_d": self_d_peer_d,
    }
    out["priors"] = {"alpha": float(prior_alpha), "beta": float(prior_beta)}
    return out
