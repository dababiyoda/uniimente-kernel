"""GREG's face (developer mode): one command, one persistent institution.

    greg init --read-root ~/Projects          create this computer's body
    greg founder keygen --key ~/.greg-founder.pem   (on Alfonso's own device)
    greg founder enroll --pubkey HEX          trust-on-first-use enrollment
    greg founder public --key K               print the public half of your key (writes no body state)
    greg mission submit mission.json --key K  signed goal -> inbox; the body runs it
    greg status | greg decisions | greg morning
    greg intake --source feed://ops --channel ops < note.txt   untrusted data for the running body (never a command)
    greg decide REQUEST_ID approve|reject --key K
    greg critique EVENT_ID --verdict reject --evidence-type founder_judgment --text ... --key K
    greg pause|resume|stop --key K            (or: greg stop --local, touching STOP)
    greg run                                  the host loop (normally started by the supervisor)
    greg service install --platform macos|linux|supervisord [--remote]
    greg body designate --key K                   founder signs the intended first body (and, with a
                                                  passphrase-protected key, the founder-tier attestation)
    greg founder attest --key K                   founder-tier attestation alone (e.g. after key rotation)
    greg founder rotate --key OLD --new-key NEW   the enrolled key signs its replacement by a protected key
    greg device enroll --pubkey HEX --label phone --key K   delegate a narrow key to a phone
    greg device revoke KEY_ID --key K [--suspected-compromise]   end a delegation; what the key approved and
                                                    was not yet used authorizes nothing more (the flag also opens
                                                    a retrospective review of everything it signed; with the flag,
                                                    a key already revoked gets the review of that revocation)
    greg device reviews                             read-only: revocations, what each voided, the reviews
    greg node enroll NODE_ID --pubkey HEX --cone CONE.json --key K   admit a node's own key (founder-signed)
    greg node revoke NODE_ID --key K | greg node list   end a node's enrollment; read-only node states
    greg serve                                   loopback remote channel for the phone
    greg anchor configure --tsa-url URL --roots ROOTS.pem --key K   timestamp the ledger head externally
    greg anchor export --roots R.pem --out W.json   witness bundle kept OUTSIDE GREG
    greg anchor verify --witness W.json --roots R.pem   rewrite/rollback of witnessed history exits 3
    greg gravity authorize --from-mission M --key K   a persistent goal derived from a signed mission
    greg gravity authorize --from-mission M --print-only > g.json; greg gravity authorize g.json --key K
    greg gravity authorize g.json --supersedes GOAL --key K   replace an admitted goal (the old one is kept)
    greg gravity goals | greg gravity evidence GOAL   read-only; greg gravity control GOAL --kind stop_pushing --value true --key K
    greg people list | greg people show NAME      read-only: one record per person, joined across missions
    greg people declare|consent|withdraw|replied|erase NAME ... --key K   one signed act about them; contacts no one
    greg cathedral [--days N | --since T] [--body [HOME]]   read-only: git activity against founder-tier outcomes
    greg kill-conditions                      read-only: the self_authorization kill condition against this ledger
    greg --home COPY black-start [--out N.json]   read-only recovery core over a copied home; signs nothing
    greg compute status                       read-only: pressure, the sustained bottleneck, COMPUTE asks, step time
    greg compute benchmark --out B.json       a fixed workload in a scratch directory; writes B.json only
    greg compute verify --before A.json --after B.json   did the change measurably help

The CLI never opens the ledger as a writer while the body runs: commands are
signed files dropped into the body inbox, so any interface can close at any time.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import getpass
import json
from urllib.parse import urlsplit
import os
from pathlib import Path
import sys
import time

from greg import derivatives, service
from greg.body import (Body, BodyError, Layout, init_body, morning_projection, observe, send_signed,
                       status)
from greg.founder import FounderAuthError, generate_founder_key, load_founder_key, public_bytes
from greg.presentation import FOUNDER_FACING_NAME as NAME
from greg.tribunal import mark_reviewed, morning_report
from provenance.ledger import WriterConflict


def _replace_with(target: Path, text: str, mode: int = 0o644) -> None:
    """Replace ``target`` with ``text`` through a temporary file in its directory that nobody else could have
    planted: mkstemp gives a fresh name with O_EXCL, so no symlink or existing file there is followed or clobbered,
    and the file has ``mode`` (never wider than its owner while written) before it is renamed over ``target``. A
    failure removes the temporary file and leaves ``target`` as it was (review of #238)."""
    import tempfile
    target = Path(target)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        data = text.encode()
        while data:
            data = data[os.write(fd, data):]
        os.fchmod(fd, mode)
        os.close(fd)
        fd = -1
        os.replace(name, target)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass
        raise

DEFAULT_HOME = os.environ.get("GREG_HOME", str(Path.home() / ".uniimente" / "greg"))


NO_EMPTY_PASSPHRASE = ("an empty passphrase is refused: it would leave your founder key unprotected, and an "
                       "unprotected key never reaches the founder tier. Type a passphrase, or pass --no-passphrase "
                       "for a test key")


def _passphrase(args, *, confirm: bool = False) -> bytes | None:
    """The founder key passphrase: from GREG_FOUNDER_PASSPHRASE (tests and scripts; empty means none), None for
    --no-passphrase, otherwise typed at a hidden prompt. A typed empty answer never means "no passphrase" (that is
    --no-passphrase), and ``confirm`` (keygen) asks twice: a typo there would lock the founder out of their own key."""
    env = os.environ.get("GREG_FOUNDER_PASSPHRASE")
    if env is not None:
        return env.encode() or None
    if getattr(args, "no_passphrase", False):
        return None
    for _ in range(3):
        typed = getpass.getpass("founder key passphrase: ")
        # Whitespace alone is as weak as nothing: refused when a new key is made (``confirm``). A key already made
        # with one still opens, so signing never locks out its own founder.
        if not typed or (confirm and not typed.strip()):
            print(f"greg: {NO_EMPTY_PASSPHRASE}", file=sys.stderr)
            continue
        if confirm and getpass.getpass("founder key passphrase, again: ") != typed:
            print("greg: the two passphrases differ; nothing was written. Type it again", file=sys.stderr)
            continue
        return typed.encode()
    raise BodyError("no usable passphrase after three tries; nothing was written or signed")


def _load_key(path, passphrase: bytes | None):
    """The founder key, or one plain line (never a traceback) when it cannot be opened: a wrong passphrase, a file
    that is missing, unreadable or not a key, or a key in a form this library cannot read."""
    try:
        return load_founder_key(Path(path).expanduser(), passphrase)
    except FounderAuthError as exc:        # a key readable by others, or not Ed25519
        raise BodyError(str(exc)) from None
    except OSError as exc:                 # missing, a directory, unreadable
        raise BodyError(f"the founder key {path} cannot be read ({exc.strerror or type(exc).__name__}); "
                        "nothing was signed") from None
    except TypeError:                      # cryptography: a password for a plain key, or none for an encrypted one
        if passphrase is None:
            raise BodyError(f"the founder key {path} is passphrase-protected; run without --no-passphrase and type "
                            "its passphrase") from None
        raise BodyError(f"the founder key {path} is not passphrase-protected; pass --no-passphrase to use it "
                        "(it never reaches the founder tier)") from None
    except ValueError as exc:
        # Decided by what the file is and what was asked, never by the library's wording. A wrong passphrase on an
        # encrypted key usually fails its padding check ("Incorrect password"), but about one wrong passphrase in 250
        # leaves valid padding over garbage, and the library then says only "Could not deserialize key data": the same
        # wrong passphrase, which a match on "password" let through as a traceback (#299 job 9; 4,288 of 1,080,000
        # wrong passphrases over 9 keys, cryptography 50.0.2). A file that is not an encrypted key is never called a
        # wrong passphrase: that would send the founder to the recovery steps that move a good key aside.
        if passphrase is not None and _protected(str(path)):
            raise BodyError(f"incorrect passphrase for the founder key {path} (or the key file is damaged); nothing "
                            "was signed (greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")") from None
        raise BodyError(f"the founder key {path} could not be read as a PEM private key ({str(exc)[:160]}); nothing "
                        "was signed") from None


def _known_handles() -> set:
    """Credential handles something in GREG declares; a typo must not store an unused secret."""
    from greg.capabilities import BUILTINS
    return {h for manifest, _ in BUILTINS.values() for h in manifest.credentials} | {"anthropic_api_key",
                                                                                    "openai_api_key"}


def mcp_handle(name: str) -> bool:
    """A handle the founder names for an MCP server's credential; a mission's mcp.act releases it by this name."""
    from greg.mcp_tools import HANDLE
    return bool(HANDLE.fullmatch(name))


def _secret_value(name: str) -> str:
    """From a hidden prompt, or piped stdin; never from the command line (shell history, ps)."""
    value = getpass.getpass(f"value for {name} (hidden): ") if sys.stdin.isatty() else sys.stdin.readline()
    value = value.strip()
    if not value:
        raise BodyError("no value given; nothing stored")
    return value


def _shown_bounds(broker, name: str) -> dict:
    from greg.capabilities import CapabilityError
    try:
        return broker.bounds(name)
    except CapabilityError as exc:
        return {"refused": str(exc)}


def _secret_bounds(args) -> dict:
    """The hosts and expiry given with ``greg secret set``, checked before the value is asked for."""
    from greg.capabilities import CapabilityError, _expiry
    from greg.mcp_tools import HOST
    hosts = [h.lower() for h in args.host] if args.host else None
    if hosts and not mcp_handle(args.name):
        raise BodyError(f"--host is for mcp:<name> credentials; GREG sends {args.name} only to its own service")
    if hosts == ["any"]:
        hosts = []
    elif hosts and not all(HOST.fullmatch(h) for h in hosts):
        raise BodyError("--host must be an exact host name (no scheme, port or wildcard), or 'any' alone to unbind")
    if args.expires:
        try:
            when = _expiry(args.expires)
        except CapabilityError as exc:
            raise BodyError(f"--expires: {exc}") from None
        if when <= datetime.now(timezone.utc):
            raise BodyError(f"--expires {args.expires} is already past; nothing stored")
    return {"hosts": hosts, "expires_at": args.expires}


def _secret_file(path: str) -> str:
    """A whole credential file (64 KiB at most, text); its contents never reach the command line or the output."""
    try:
        with Path(path).expanduser().open("rb") as fh:
            data = fh.read(64 * 1024 + 1)       # never more than the ceiling plus one byte, whatever the source is
    except OSError as exc:
        raise BodyError(f"cannot read {path}: {exc.strerror}") from None
    if not data.strip() or len(data) > 64 * 1024:
        raise BodyError("a credential file is non-empty text of at most 64 KiB; nothing stored")
    try:
        return data.decode()
    except UnicodeDecodeError:
        raise BodyError("a credential file must be text (UTF-8); nothing stored") from None


# Where greg/chromebook/install.sh writes the founder key. Named in every refusal; never used silently:
# a signing command signs only with the key file it names (--key), kept from the candidate over #168 1dfef4e1.
DEFAULT_FOUNDER_KEY = "~/.greg-founder.pem"


def _key_file(args, kind: str | None) -> str:
    """The founder key file a signing command names, or a plain refusal (never a traceback)."""
    what = f"signing {kind}" if kind else "this command"
    if not getattr(args, "key", None):
        raise BodyError(f"{what} needs your founder key: add --key {DEFAULT_FOUNDER_KEY}"
                        + (" (or --print-only to review it unsigned)" if hasattr(args, "print_only") else ""))
    if not Path(args.key).expanduser().is_file():
        raise BodyError(f"no founder key file at {args.key}; the installer creates {DEFAULT_FOUNDER_KEY}")
    return str(Path(args.key).expanduser())


def _drop(home: str, kind: str, body: dict, args) -> Path:
    key = _load_key(_key_file(args, kind), _passphrase(args))
    return send_signed(home, key, kind, body, ttl=timedelta(hours=getattr(args, "ttl_hours", 24)))


def _venture_figures(home: str, args) -> str:
    """``greg treasury cash|cohorts|market`` read; ``cash-set`` signs one declaration into the inbox."""
    from greg import venture_figures as figures
    try:
        if args.treasury_cmd == "cash-set":
            body = figures.validate_cash(json.loads(Path(args.file).read_text(encoding="utf-8")))
            return str(_drop(home, "VENTURE_CASH", body, args))
        if args.treasury_cmd == "market":
            data = figures.read_market(Path(args.file).resolve(), Path(args.source_root).resolve(),
                                       today=figures._today())
        else:
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                data = figures.cash_flow(journal, args.venture) if args.treasury_cmd == "cash" else \
                    figures.cohorts(journal, args.venture, period=args.period)
    except (ValueError, OSError) as exc:
        raise BodyError(str(exc)) from None
    return json.dumps(data, indent=1, default=str)


def _sha256_of(path: str) -> str:
    import hashlib
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as exc:
        raise BodyError(f"cannot read {path}: {exc.strerror}") from None


def _known_person(home: str, spec: dict) -> None:
    """Say, before a new mission is signed, what this body already holds about the person it names."""
    from greg import people
    person = people.person_of(spec)
    if person is None or not Layout(home).ledger.exists():
        return
    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
        known = people.record(journal, person, datetime.now(timezone.utc))
    if known is not None:
        print("already on record: " + json.dumps(known), file=sys.stderr)


def _people(home: str, args) -> str:
    from greg import people
    now = datetime.now(timezone.utc)
    if args.people_cmd in ("list", "show"):
        with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
            data = {"people": people.records(journal, now)} if args.people_cmd == "list" else \
                people.record(journal, people.person_id(args.person), now)
        if data is None:
            raise BodyError(f"nothing is on record for {people.person_id(args.person)}")
        return json.dumps(data, indent=1)
    body = {"person": people.person_id(args.person), "act": args.people_cmd}
    if args.people_cmd == "declare":
        body["roles"] = args.role
        if args.terms:
            body["terms_sha256"] = _sha256_of(args.terms)
        for item in args.expertise:
            field, *rest = item.split("=", 1)
            path, _, until = (rest[0] if rest else "").rpartition("@")
            if not (field and path and until):
                raise BodyError("name each expertise as --expertise FIELD=EVIDENCE_FILE@UNTIL")
            body.setdefault("expertise", []).append({"field": field, "evidence_sha256": _sha256_of(path), "until": until})
    elif args.people_cmd == "consent":
        body.update(evidence_sha256=_sha256_of(args.evidence), until=args.until)
    elif args.people_cmd == "replied":
        body["mission_id"] = args.mission
    try:
        people.validate(body, now)
    except people.PeopleError as exc:
        raise BodyError(str(exc)) from None
    return str(_drop(home, "PERSON_RECORD", body, args))


def _grant(home: str, args):
    """The CAPABILITY_GRANT body, each capability bound to the digest of the manifest this body holds for it."""
    from greg import method_grant
    from greg.cognition.cortex import registry_view
    from greg.journal import iso
    if Layout(home).ledger.exists():
        with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
            registry = registry_view(journal)
    else:
        registry = registry_view()
    caps = list(dict.fromkeys(args.capability))
    if getattr(args, "for_requests", None):
        found = method_grant.suggest(registry, _requests(args.for_requests), args.data_class)["methods_to_review"]
        caps += [c for c in found if c not in caps]
    if args.withheld_read_only:
        caps += [cid for cid, m in sorted(registry.manifests.items()) if registry.state[cid] != "ATTACHED"
                 and method_grant.eligibility(m, registry.state[cid], args.data_class) is None and cid not in caps]
    unknown = [c for c in caps if c not in registry.manifests]
    if not caps or unknown:
        raise BodyError(f"name registered capabilities to grant (unknown: {unknown})" if unknown
                        else "name at least one capability, or --withheld-read-only")
    refused = [w for c in caps if (w := method_grant.eligibility(registry.manifests[c], registry.state[c],
                                                                 args.data_class))]
    if refused:
        raise BodyError("not grantable: " + "; ".join(refused))
    start = datetime.now(timezone.utc)
    body = {"grant_id": args.id, "capabilities": {c: registry.manifests[c].digest() for c in caps},
            "data_classes": sorted(set(args.data_class)), "not_before": iso(start),
            "expires_at": iso(start + timedelta(days=args.days)), "max_uses": args.max_uses, "purpose": args.purpose}
    if args.print_only:
        return json.dumps(body, indent=2, sort_keys=True)
    return _drop(home, "CAPABILITY_GRANT", body, args)


def _requests(path) -> list:
    """Sample compile requests from a file: one JSON object or a list of them."""
    data = json.loads(Path(path).read_text())
    return data if isinstance(data, list) else [data]


def _grant_suggest(home: str, args) -> str:
    """Read-only preview of the methods a grant should name for these sample requests; records nothing."""
    from greg import method_grant
    from greg.cognition.cortex import registry_view
    if Layout(home).ledger.exists():
        with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
            registry = registry_view(journal)
    else:
        registry = registry_view()
    return json.dumps(method_grant.suggest(registry, _requests(args.requests), args.data_class), indent=2,
                      sort_keys=True)


def _json_or_text(value):
    if value is None:
        return None
    try:
        return json.loads(value)
    except ValueError:
        return value


def _goal_id(home: str, prefix: str) -> str:
    from egregore.goals import GoalRegistry
    if not Layout(home).ledger.exists():
        raise BodyError("this body has no ledger yet")
    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
        matches = [g for g in GoalRegistry(ledger=journal.ledger, quarantine_unhydratable=True).goals()
                   if g == prefix or g.startswith(prefix)]
    if len(matches) != 1:
        raise BodyError(f"no single goal matches {prefix!r} ({len(matches)} match)")
    return matches[0]


def _gravity_action(home: str, args) -> None:
    """``greg gravity goals | authorize | control | evidence``: read-only views, or signed founder commands
    dropped into the inbox. Nothing here opens the ledger as a writer."""
    from greg import goal_gravity
    from greg.missions import MissionError
    if args.action in ("goals", "evidence"):
        if not Layout(home).ledger.exists():
            raise BodyError("this body has no ledger yet")
        with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
            try:
                data = (goal_gravity.projection(journal) if args.action == "goals"
                        else goal_gravity.evidence(journal, args.target or ""))
            except MissionError as exc:
                raise BodyError(str(exc)) from exc
        print(json.dumps(data, indent=1, default=str))
        return
    if args.action == "authorize":
        notes = {}
        if args.from_mission:
            from greg.capabilities import BUILTINS
            if not Layout(home).ledger.exists():
                raise BodyError("this body has no ledger yet")
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                try:   # only a registration a verified founder MISSION signs, for exactly that spec
                    spec = goal_gravity.signed_mission_spec(journal, args.from_mission)
                except MissionError as exc:
                    raise BodyError(f"no signed mission {args.from_mission} on this body: {exc}") from exc
            derived = goal_gravity.goal_from_mission(spec, {mf.capability_id: mf for mf, _ in BUILTINS.values()})
            body = derived.pop("goal_command")
            notes = derived
        elif args.target:
            body = json.loads(Path(args.target).read_text())
            if isinstance(body, dict) and body.get("kind") == "GOAL" and isinstance(body.get("body"), dict):
                body = body["body"]                     # the reviewed output of --print-only, as printed
            elif isinstance(body, dict):
                body = body.get("goal_command", body)
        else:
            raise BodyError("authorize needs a GOAL JSON file or --from-mission MISSION_ID")
        if args.supersedes:
            if not isinstance(body, dict) or not isinstance(body.get("goal"), dict):
                raise BodyError("--supersedes needs a GOAL body with a 'goal' object")
            body = {**body, "goal": {**body["goal"], "supersedes": _goal_id(home, args.supersedes)}}
        if args.print_only:
            print(json.dumps({"kind": "GOAL", "body": body, **notes}, indent=1))
            return
        if not args.key:
            raise BodyError("authorize needs --key to sign, or --print-only to review first")
        print(json.dumps({"dropped": str(_drop(home, "GOAL", body, args)), **notes}, indent=1))
        return
    if not args.target or not args.kind:
        raise BodyError("control needs a goal id and --kind")
    if args.kind not in goal_gravity.CONTROL_KINDS:
        raise BodyError(f"--kind must be one of {', '.join(goal_gravity.CONTROL_KINDS)}")
    if not args.key:
        raise BodyError("control needs --key (a delegated phone key may only narrow a goal)")
    body = {"goal_id": _goal_id(home, args.target), "kind": args.kind, "reason": args.reason or args.kind}
    if args.value is not None:
        body["value"] = _json_or_text(args.value)
    print(_drop(home, "GOAL_CONTROL", body, args))


NO_FOUNDER_TIER = ("the founder tier needs a passphrase-protected founder key: a --no-passphrase key is for tests "
                   "and rehearsals, and its closures never move the founder's path (greg path)")


def _drop_attested(home: str, kind: str, body: dict, args, *, require: bool = False) -> list:
    """Sign ``kind`` and, when the key file is passphrase-encrypted, a FOUNDER_TIER attestation with it.

    Loading succeeds with a passphrase only for an encrypted PKCS8 file, so the attestation states a
    fact this process just checked; it grants nothing (greg/metrics.py founder_tier). An unprotected
    key signs ``kind`` alone, or is refused when ``require`` (``greg founder attest``).
    """
    from greg.founder import FOUNDER_TIER_BODY
    keyfile = _key_file(args, kind or "FOUNDER_TIER")
    passphrase = _passphrase(args)
    if passphrase is None and require:
        raise BodyError(NO_FOUNDER_TIER)
    key = _load_key(keyfile, passphrase)
    ttl = timedelta(hours=getattr(args, "ttl_hours", 24))
    dropped = [send_signed(home, key, kind, body, ttl=ttl)] if kind else []
    if passphrase is not None:
        dropped.append(send_signed(home, key, "FOUNDER_TIER", dict(FOUNDER_TIER_BODY), ttl=ttl))
    return dropped


def _protected(path: str) -> bool:
    try:
        return Path(path).expanduser().read_text().startswith("-----BEGIN ENCRYPTED PRIVATE KEY-----")
    except (OSError, UnicodeDecodeError):
        return False


def _rotate(home: str, args) -> Path:
    """The way out of an enrolled key that never reaches the founder tier (an unprotected one, the state the C1
    defect left behind): the enrolled key signs ROTATE_FOUNDER_KEY naming a new passphrase-protected key, which is
    proven to open before anything is signed. Nothing moves until the running body accepts the signed file."""
    old_file = _key_file(args, "ROTATE_FOUNDER_KEY")
    new_file = _key_file(argparse.Namespace(key=args.new_key), "ROTATE_FOUNDER_KEY")
    if not _protected(new_file):
        raise BodyError(f"the new key {args.new_key} is not passphrase-protected; create one with "
                        f"greg founder keygen --key {args.new_key} (nothing was signed)")
    if Path(new_file).resolve() == Path(old_file).resolve():
        raise BodyError("--new-key names the enrolled key itself; nothing was signed")
    if _protected(old_file):
        print(f"passphrase for the enrolled key {args.key}:", file=sys.stderr)
        old = _load_key(old_file, _passphrase(args))
    else:
        old = _load_key(old_file, None)
    print(f"passphrase for the new key {args.new_key}:", file=sys.stderr)
    new = _load_key(new_file, _passphrase(args))
    return send_signed(home, old, "ROTATE_FOUNDER_KEY", {"new_public_key": public_bytes(new.public_key()).hex()},
                       ttl=timedelta(hours=args.ttl_hours))


def _slot_value(declared: dict, assignment: str):
    name, sep, raw = assignment.partition("=")
    if not sep or name not in declared:
        raise BodyError(f"--set takes SLOT=VALUE for one of {sorted(declared)}; got {assignment!r}")
    kind = declared[name]["type"]
    try:
        value = {"integer": int, "number": float, "string": str}.get(kind, lambda v: {"true": True, "false": False}[v])(raw)
    except (KeyError, ValueError):
        raise BodyError(f"slot {name} takes a {kind}; got {raw!r}") from None
    return name, value


def _sop(home: str, args) -> dict:
    """``greg sop``: reads retained history; ratify and run only drop founder-signed commands."""
    from greg import sop
    from greg.planner import authority_summary
    from greg.capabilities import BUILTINS
    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
        proposals = {e.payload["procedure_id"]: e.payload for e in journal.replay("sop.proposed")}
        accepted = sop.ratified(journal)
        measured = {p["procedure_id"]: p for p in sop.trend(journal)["procedures"]}
        waiting = sop.awaiting_ratification(journal)
    if args.sop_cmd in ("list", "trend"):
        if args.sop_cmd == "trend":
            return {"procedures": list(measured.values())}
        return {"awaiting_ratification": waiting,
                "ratified": [{"procedure_id": pid, "steps": r["record"]["steps"],
                              "slots": sorted(r["record"].get("workflow", {}).get("slots", {})),
                              "pre_approved": [s["action_id"] for s in r["record"].get("pre_approved_steps", [])],
                              "compounding": measured.get(pid, {}).get("compounding", False),
                              **({"why_not": measured[pid]["why_not"]} if measured.get(pid, {}).get("why_not") else {})}
                             for pid, r in accepted.items()]}
    pid = args.procedure_id
    if pid not in proposals:
        raise BodyError(f"no SOP {pid}; known: {sorted(proposals)}")
    if args.sop_cmd == "show":
        return {"proposal": proposals[pid], "ratified": accepted.get(pid, {}).get("record"),
                "trend": measured.get(pid)}
    if args.sop_cmd == "ratify":
        if pid in accepted:
            raise BodyError(f"{pid} is already ratified")
        body = {"procedure_id": pid, **({"pre_approve": args.pre_approve} if args.pre_approve else {})}
        offered = {s["action_id"] for s in proposals[pid].get("pre_approvable", [])}
        if set(args.pre_approve) - offered:
            raise BodyError(f"only these steps can be pre-approved: {sorted(offered)}")
        return {"dropped": str(_drop(home, "SOP_RATIFY", body, args))}
    if pid not in accepted:
        raise BodyError(f"{pid} is not ratified; ratify it first (greg sop ratify {pid})")
    record = accepted[pid]["record"]
    declared = record.get("workflow", {}).get("slots", {})
    try:
        spec = sop.instantiate(record, dict(_slot_value(declared, a) for a in args.set),
                               horizon_days=args.horizon_days, venture=args.venture)
    except sop.SopError as exc:
        raise BodyError(str(exc)) from None
    summary = authority_summary(spec, [{"capability_id": cid, "consequence_class": m.consequence_class}
                                       for cid, (m, _) in BUILTINS.items()])
    if args.print_only:
        return {"mission": spec, "signing_lets_greg": summary}
    return {"dropped": str(_drop(home, "MISSION", spec, args)), "signing_lets_greg": summary}


def _model_builder(secrets, config, egress=None):
    """Builder factory for ``run --builder models``: every reachable model route behind one router (behind the body's
    #26 relay when confined egress is on)."""
    from greg.builders import BuildError, ModelBuilder
    from greg.models import ModelRouter, available_routes
    routes, unavailable = available_routes(secrets, config=config.get("models"), egress=egress)
    if not routes:
        raise BuildError(f"no model route is available: {unavailable}")
    return ModelBuilder(ModelRouter(routes))


def bundle_verify(root: Path | None = None) -> dict:
    """Read-only (S26-A): does the code this command runs from still match the verified bundle it was installed from?

    A release made by `install.sh --make-bundle` carries BUNDLE.json (commit, branch) and BUNDLE-SHA256SUMS (one
    sha256 per file). This recomputes every listed digest and lists files that changed, went missing or appeared.
    A source checkout carries neither file and reports packaged: false. It writes nothing and grants nothing."""
    import hashlib
    root = Path(root or Path(__file__).resolve().parents[1])
    sums, meta = root / "BUNDLE-SHA256SUMS", root / "BUNDLE.json"
    if not sums.is_file() or not meta.is_file():
        return {"packaged": False, "root": str(root), "verified": False,
                "why": "running from a source checkout, not from a verified bundle (install.sh --bundle)"}
    listed, changed, missing = {}, [], []
    for line in sums.read_text().splitlines():
        digest, sep, name = line.partition("  ")
        if not sep or len(digest) != 64:
            return {"packaged": True, "root": str(root), "verified": False, "why": f"malformed manifest line: {line[:120]}"}
        listed[name] = digest
    for name, digest in listed.items():
        path = root / name
        if path.is_symlink() or not path.is_file():
            missing.append(name)
        elif hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            changed.append(name)
    present = {str(f.relative_to(root)) for f in root.rglob("*")
               if (f.is_symlink() or not f.is_dir()) and "__pycache__" not in f.relative_to(root).parts}
    unlisted = sorted(present - set(listed) - {"BUNDLE-SHA256SUMS"})
    info = json.loads(meta.read_text())
    return {"packaged": True, "root": str(root), "commit": info.get("commit"), "branch": info.get("branch"),
            "dirty": info.get("dirty"), "files": len(listed), "changed": sorted(changed), "missing": sorted(missing),
            "unlisted": unlisted, "verified": not (changed or missing or unlisted)}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="greg", description=f"{NAME}: persistent personal agentic operating layer")
    p.add_argument("--home", default=DEFAULT_HOME)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("init"); s.add_argument("--read-root", action="append", default=[])
    s.add_argument("--deliver-root", help="founder-visible folder for deliverables (default: <home>/deliveries)")
    s.add_argument("--local-model", help="opt in to an already installed Ollama model for the one GREG router")
    s.add_argument("--confined-egress", action="store_true",
                   help="run network capabilities as confined components behind the #26 egress relay (Linux)")
    s.add_argument("--worker-confinement", choices=("required", "supervised"), default="required",
                   help="required (default): refuse a worker the bubblewrap envelope cannot confine. supervised: run "
                        "it under process supervision instead; its filesystem and network are NOT confined")
    f = sub.add_parser("founder"); fs = f.add_subparsers(dest="founder_cmd", required=True)
    k = fs.add_parser("keygen"); k.add_argument("--key", required=True); k.add_argument("--no-passphrase", action="store_true")
    fp = fs.add_parser("public", help="read the public half of your founder key; writes no body state")
    fp.add_argument("--key", required=True); fp.add_argument("--no-passphrase", action="store_true")
    e = fs.add_parser("enroll"); e.add_argument("--pubkey", required=True)
    at = fs.add_parser("attest", help="sign a founder-tier attestation from a passphrase-protected key (grants nothing)")
    at.add_argument("--key", required=True); at.add_argument("--no-passphrase", action="store_true")
    at.add_argument("--ttl-hours", type=int, default=24)
    ro = fs.add_parser("rotate", help="the enrolled founder key signs its replacement by a passphrase-protected key")
    ro.add_argument("--key", required=True, help="the currently enrolled key (protected or not)")
    ro.add_argument("--new-key", required=True, help="the new, passphrase-protected key (greg founder keygen)")
    ro.add_argument("--ttl-hours", type=int, default=24)
    b = sub.add_parser("body", help="founder designation of the first physical execution body")
    bs = b.add_subparsers(dest="body_cmd", required=True)
    bd = bs.add_parser("designate"); bd.add_argument("--key", required=True)
    bd.add_argument("--no-passphrase", action="store_true"); bd.add_argument("--ttl-hours", type=int, default=24)
    ms = sub.add_parser("model", help="founder-signed cognition route swap on the one body ledger")
    mss = ms.add_subparsers(dest="model_cmd", required=True)
    select = mss.add_parser("set"); select.add_argument("--route", action="append", default=[],
                                                        choices=["ollama", "anthropic", "openai", "claude-code"])
    select.add_argument("--local-model"); select.add_argument("--off", action="store_true")
    select.add_argument("--key", required=True); select.add_argument("--no-passphrase", action="store_true")
    cs = sub.add_parser("cognition", help="typed cognitive capabilities on the existing GREG mission path")
    css = cs.add_subparsers(dest="cognition_cmd", required=True)
    css.add_parser("inventory")
    css.add_parser("knowledge")
    css.add_parser("genomes", help="every intelligence GREG can or intends to recruit: layer, admission, evidence")
    ca = css.add_parser("advantage", help="historical read-only view (#155): candidate interventions at a control map's bottlenecks; the canonical generator is the Foundry (greg gravity)")
    ca.add_argument("--map", required=True, help="institutional-leverage map JSON (nodes, links)")
    ca.add_argument("--outcome", required=True, help="outcome node id")
    ca.add_argument("--objective", required=True)
    css.add_parser("destinations", help="founder destinations compiled to effects, with buildability and backcast")
    pk = css.add_parser("package", help="read-only: selective-disclosure evidence package from retained receipts")
    pk.add_argument("--mission", help="package every cognitive receipt this mission retained")
    pk.add_argument("--receipt", action="append", default=[], help="a receipt's ledger hash (repeatable)")
    pk.add_argument("--recipient", required=True, help="the actor the package is for")
    pk.add_argument("--purpose", required=True)
    pk.add_argument("--remedy", help="what you are asking the recipient to do (recorded as a request)")
    pk.add_argument("--action-ref", help="ledger hash of GREG's record of an authorized action, if any")
    pk.add_argument("--reveal", action="append", default=[], help="receipt field to reveal beyond the default summary")
    pk.add_argument("--withhold", action="append", default=[], help="summary field to withhold")
    pk.add_argument("--decoys", type=int, default=2)
    pk.add_argument("--out", required=True, help="directory for holder.json (keep) and presentation.json (share)")
    vp = css.add_parser("verify-package", help="recipient side: check a presentation without any GREG state")
    vp.add_argument("presentation")
    ch = css.add_parser("challenges", help="read-only: per committed claim of a package, who contested it and on "
                                          "what grounds, and which claims no recorded response contests")
    ch.add_argument("holder", help="the package's holder.json")
    css.add_parser("calibration", help="read-only: forecast calibration from realized values bound to receipts, "
                                       "and forecasts/construction objectives still awaiting a realization")
    css.add_parser("review", help="read-only: settled outcomes that contradict each other on one input, and methods "
                                  "whose evidence is thin or absent")
    cm = css.add_parser("mission")
    cm.add_argument("--request", required=True, help="bounded cognition request JSON")
    cm.add_argument("--id", required=True, help="durable mission identity")
    cm.add_argument("--field", default="abstention_state")
    cm.add_argument("--equals", default="NONE", help="expected JSON value (or a plain string)")
    cm.add_argument("--key"); cm.add_argument("--no-passphrase", action="store_true")
    cm.add_argument("--print-only", action="store_true")

    gr = sub.add_parser("grant", help="sign one bounded, revocable grant over reviewed read-only methods")
    gr.add_argument("--id", required=True, help="a name for the grant (never reused)")
    gr.add_argument("--capability", action="append", default=[], help="a capability id (repeat)")
    gr.add_argument("--withheld-read-only", action="store_true",
                    help="propose every withheld method the grant rules admit (review it with --print-only)")
    gr.add_argument("--for-requests", help="name the methods the compiler would use for these sample requests "
                    "(a JSON file: one request or a list; see grant-suggest)")
    gr.add_argument("--data-class", action="append", default=[])
    gr.add_argument("--days", type=float, default=7.0)
    gr.add_argument("--max-uses", type=int, default=500)
    gr.add_argument("--purpose", required=True)
    gr.add_argument("--print-only", action="store_true", help="print the exact body that would be signed")
    gr.add_argument("--key"); gr.add_argument("--no-passphrase", action="store_true")
    gr.add_argument("--ttl-hours", type=int, default=24)
    gs = sub.add_parser("grant-suggest", help="read-only preview: the methods a grant should name for sample requests")
    gs.add_argument("requests", help="a JSON file: one compile request or a list of them")
    gs.add_argument("--data-class", action="append", default=[])
    gv = sub.add_parser("grant-revoke", help="end one method grant at once")
    gv.add_argument("grant_id"); gv.add_argument("--reason", required=True)
    gv.add_argument("--key"); gv.add_argument("--no-passphrase", action="store_true")
    gv.add_argument("--ttl-hours", type=int, default=24)

    for name in ("mission", "decide", "critique", "pause", "resume", "stop", "attach", "detach", "lifecycle",
                 "accept", "realize"):
        q = sub.add_parser(name)
        q.add_argument("--key")
        q.add_argument("--no-passphrase", action="store_true")
        q.add_argument("--ttl-hours", type=int, default=24)
        if name == "mission":
            q.add_argument("action", choices=["submit", "new", "show"])
            q.add_argument("target", help="mission JSON file (submit, show) or template name (new)")
            q.add_argument("--repo", action="append", default=[], help="role=path (repo-guardian, integration-watch)")
            q.add_argument("--pin"); q.add_argument("--version", dest="pkg_version")
            q.add_argument("--cadence-seconds", type=int, default=None, help="standing missions (default per template)")
            q.add_argument("--text"); q.add_argument("--must-contain")
            q.add_argument("--local", action="append", default=[], help="name=path (engineering-brief)")
            q.add_argument("--github", action="append", default=[], help="owner/name (engineering-brief)")
            q.add_argument("--daily", action="store_true", help="engineering-brief: standing daily mission")
            q.add_argument("--preauthorize-delivery", action="store_true",
                           help="engineering-brief, venture-assessment: sign delivery into the cone (no approval stop)")
            q.add_argument("--stale-days", type=int, default=14)
            q.add_argument("--railscout", help="venture-assessment: RailScout checkout")
            q.add_argument("--wmi", help="venture-assessment: WealthMachineIntelligence checkout")
            q.add_argument("--manifest", help="venture-assessment: RailScout signal manifest (JSON)")
            q.add_argument("--source-root", help="venture-assessment: directory holding the manifest's sources")
            q.add_argument("--daleobanks", help="organ-exchange: DALEOBANKS checkout")
            q.add_argument("--signal", help="organ-exchange: signal JSON file ({text, topic, ...}) inside a read root")
            q.add_argument("--standing", action="store_true",
                           help="venture-assessment: keep watching; re-assess whenever the evidence changes")
            q.add_argument("--file", help="verify-download: the file to verify (inside a read root)")
            q.add_argument("--sha256", help="verify-download: the published SHA-256 (64 hex)")
            q.add_argument("--max-words", type=int, help="word-limit: the most words the file may have")
            q.add_argument("--function", help="human-work: professional.<field> or human.<task>")
            q.add_argument("--purpose", help="human-work: what the work is for, in your words")
            q.add_argument("--deliverable", default="deliverable.pdf",
                           help="human-work: file name the person's deliverable is saved as in the mission folder")
            q.add_argument("--case", help="business-case: a short case name (becomes the payment reference)")
            q.add_argument("--buyer", help="business-case: the named buyer or stakeholder")
            q.add_argument("--offer", help="business-case: what is offered")
            q.add_argument("--price", help="business-case: price, e.g. 250 or 249.99")
            q.add_argument("--currency", default="USD", help="business-case: three-letter currency code")
            q.add_argument("--acceptance", help="business-case: the acceptance terms, fixed before anything runs")
            q.add_argument("--venture", help="business-case: the venture this case serves (short lowercase name)")
            q.add_argument("--approve-writes", action="store_true",
                           help="business-case: ask before GREG drafts the offer or writes the settlement")
            q.add_argument("--follow-up-days", type=int,
                           help="business-case: raise one follow-up for you to send after this many days of silence")
            q.add_argument("--question", help="customer-question: the file holding the customer's question; with --case")
            q.add_argument("--task", help="shared-work: the work, in your words")
            q.add_argument("--person", help="shared-work: the named person who will do it")
            q.add_argument("--relationship", choices=["contract", "employment", "partnership"],
                           help="shared-work: the engagement you arrange and pay yourself")
            q.add_argument("--expertise", help="shared-work: a field the person must have declared (greg people declare)")
            q.add_argument("--role", choices=["creator", "institution", "distribution_partner"],
                           help="shared-work partnership: the partner's declared role")
            q.add_argument("--terms", help="shared-work partnership: the file of the terms declared for the partner")
            q.add_argument("--statement", default="statement.csv",
                           help="business-case: file name of the payment statement you export into the case folder")
            q.add_argument("--print-only", action="store_true", help="show the mission without signing")
            q.add_argument("--problem", help="cognition: bounded problem JSON to review and sign")
        if name == "accept":
            q.add_argument("event_id"); q.add_argument("--text", default="accepted after morning review")
        if name == "decide":
            q.add_argument("request_id"); q.add_argument("answer"); q.add_argument("--reason", default="")
        if name == "critique":
            q.add_argument("event_id"); q.add_argument("--verdict", required=True)
            q.add_argument("--evidence-type", required=True); q.add_argument("--text", required=True)
            q.add_argument("--exclude-strategy", action="store_true"); q.add_argument("--regression")
            q.add_argument("--missed", action="append", default=None,
                           help="brief label: a key the brief should have flagged (owner/repo#N or local:NAME)")
            q.add_argument("--noise", action="append", default=None,
                           help="brief label: a flagged key that was not worth your attention")
            q.add_argument("--claim-failing", action="append", default=None,
                           help="failure claim: owner/repo#N was failing and the brief missed it (GREG verifies it)")
        if name == "stop":
            q.add_argument("--local", action="store_true")
        if name in ("attach", "detach"):
            q.add_argument("capability_id")
        if name == "lifecycle":
            q.add_argument("mission_id"); q.add_argument("state"); q.add_argument("--reason", default="")
        if name == "realize":
            q.add_argument("receipt", help="ledger hash of the forecast or construction receipt (greg cognition calibration lists them)")
            values = q.add_mutually_exclusive_group(required=True)
            values.add_argument("--value", type=float, action="append",
                                help="forecast: one observed value per horizon step, in order")
            values.add_argument("--objective-value", type=float,
                                help="construction: one observed scalar value of the named objective")
            values.add_argument("--resolves", action="append", metavar="EVENT",
                                help="resolve a disputed construction outcome: a realization event it rules on "
                                     "(repeat; greg cognition calibration lists a prepared resolution)")
            q.add_argument("--accept", metavar="EVENT",
                           help="with --resolves: the report to accept, one whose reporter declared an independent source "
                                "(external_record, sensor_observation; declared, not verified); omit to invalidate them")
            q.add_argument("--source", default="founder_reported",
                           choices=["founder_reported", "external_record", "sensor_observation"])
            q.add_argument("--note", default="")

    d = sub.add_parser("device", help="delegate a narrow, expiring key to a phone (founder-signed)")
    ds = d.add_subparsers(dest="device_cmd", required=True)
    de = ds.add_parser("enroll"); de.add_argument("--pubkey", required=True); de.add_argument("--label", required=True)
    de.add_argument("--kinds", default="DECISION,CRITIQUE,BODY_PAUSE,BODY_RESUME,BODY_STOP")
    de.add_argument("--days", type=int, default=30)
    dr = ds.add_parser("revoke"); dr.add_argument("device_key_id")
    dr.add_argument("--suspected-compromise", action="store_true",
                    help="also open a retrospective integrity review: every command the key signed and every effect "
                         "that rested on one, listed for you (it rewrites nothing and revokes nothing further). For a "
                         "key you already revoked, sign it again with this flag: it opens the review of that "
                         "revocation, once")
    ds.add_parser("reviews", help="read-only: each device revocation, what it voided, and the integrity reviews")
    for q in (de, dr):
        q.add_argument("--key", required=True); q.add_argument("--no-passphrase", action="store_true")
        q.add_argument("--ttl-hours", type=int, default=24)
    nd = sub.add_parser("node", help="other compute nodes: admit or revoke one (founder-signed), or list them; a node "
                                     "never signs a founder command")
    nds = nd.add_subparsers(dest="node_cmd", required=True)
    ne = nds.add_parser("enroll", help="founder-signed: admit a node's own key under a bounded light cone")
    ne.add_argument("node_id"); ne.add_argument("--pubkey", required=True, help="the node's Ed25519 public key (hex)")
    ne.add_argument("--cone", required=True, help="light cone JSON file: capabilities, targets, max_consequence_class, "
                                                  "budget_usd, horizon")
    ne.add_argument("--expires-at", help="ISO 8601 instant with a timezone; the node is inactive from then on")
    nr = nds.add_parser("revoke", help="founder-signed: end a node's current enrollment"); nr.add_argument("node_id")
    for q in (ne, nr):
        q.add_argument("--key", required=True); q.add_argument("--no-passphrase", action="store_true")
        q.add_argument("--ttl-hours", type=int, default=24)
    nds.add_parser("list", help="read-only: each enrolled node and whether it is active, revoked or expired")
    an = sub.add_parser("anchor", help="RFC 3161 time anchoring of the ledger head")
    ans = an.add_subparsers(dest="anchor_cmd", required=True)
    ac = ans.add_parser("configure", help="founder-signed: timestamp the ledger head at this TSA")
    ac.add_argument("--tsa-url", required=True)
    ac.add_argument("--roots", required=True, help="PEM file pinning the TSA root certificate(s)")
    ac.add_argument("--interval-minutes", type=int, default=60)
    ad = ans.add_parser("disable", help="founder-signed: stop anchoring")
    for q in (ac, ad):
        q.add_argument("--key", required=True); q.add_argument("--no-passphrase", action="store_true")
        q.add_argument("--ttl-hours", type=int, default=24)
    av = ans.add_parser("verify", help="check the ledger; with --witness, against state kept outside GREG")
    av.add_argument("--witness", help="witness bundle exported earlier and retained outside GREG")
    av.add_argument("--roots", help="TSA root PEM held by the verifier (required with --witness)")
    ae = ans.add_parser("export", help="write/extend a witness bundle to keep outside GREG (read-only on the ledger)")
    ae.add_argument("--roots", required=True, help="TSA root PEM held by the verifier, not read from the ledger")
    ae.add_argument("--out", required=True, help="witness bundle path outside GREG's home; extended append-only")
    sv2 = sub.add_parser("serve", help="remote channel for the phone (loopback; expose via tailscale serve)")
    sv2.add_argument("--host", default="127.0.0.1"); sv2.add_argument("--port", type=int, default=8765)
    se = sub.add_parser("secret", help="store a credential for GREG on this body (local; never in the ledger)")
    ses = se.add_subparsers(dest="secret_cmd", required=True)
    sset = ses.add_parser("set", help="value from a hidden prompt or stdin, never from the command line")
    sset.add_argument("name")
    sset.add_argument("--from-file", help="an mcp: credential kept as a whole file (a service-account key, a "
                                          "kubeconfig); a mission hands it to a server as a file (secret_files)")
    sset.add_argument("--host", action="append", help="bind an mcp: credential to this exact host (repeatable): GREG "
                      "refuses any use that can reach another. Kept when you store a new value; 'any' unbinds it")
    sset.add_argument("--expires", help="ISO date or time after which GREG refuses to use this value")
    srm = ses.add_parser("remove", help="withdraw a credential; refused until you store one again, even if this "
                                        "computer's own keychain or keyring still holds a copy")
    srm.add_argument("name")
    srm.add_argument("--use-host-copy", action="store_true",
                     help="use the copy in this computer's own keychain or keyring from now on")
    ses.add_parser("uses", help="read-only: every use and refusal of a credential this body recorded; never a value")
    ses.add_parser("list", help="handle names only; values are never printed")
    it = sub.add_parser("intake", help="hand the body one untrusted observation (stdin or --file); it reads it on "
                                       "its next tick as data, never as a command")
    it.add_argument("--source", required=True); it.add_argument("--channel", required=True)
    it.add_argument("--file", help="read the content from this file instead of stdin")
    st = sub.add_parser("start", help="clear a persisted stop (local physical authority)")
    st.add_argument("--local", action="store_true", required=True)
    bks = sub.add_parser("black-start", help="read-only recovery core over a COPY of a body home: verifies the "
                         "chain and constitution, asserts shutdown, lists the revocations to sign; writes nothing "
                         "in that home (exit 0 shown down, 1 not shown down, 3 history does not verify)")
    bks.add_argument("--out", help="also write the notification for Alfonso here (outside the home; not sent)")
    sub.add_parser("status"); sub.add_parser("decisions"); sub.add_parser("vepmc"); sub.add_parser("routing")
    sub.add_parser("setup", help="read-only: the eleven install-to-run steps, each from this body's state, and the "
                                 "command for the next one; signs and grants nothing").add_argument("--json",
                                                                                                  action="store_true")
    sub.add_parser("autonomy", help="read-only: the level each (capability, action class, target pattern, budget band) "
                                    "has earned from the ledger; it grants nothing")
    pp = sub.add_parser("path", help="where GREG stands on its developmental path: active node, gate, exit evidence, horizons")
    pq = pp.add_mutually_exclusive_group()
    pq.add_argument("--node", help="read one node's own measurement (e.g. N6), even past where the path stops")
    pq.add_argument("--build", action="store_true",
                    help="the build frontier beside the acceptance frontier: per node STRUCTURALLY_BUILT, BUILD_OPEN "
                         "or NO_PREDICATE; structural evidence moves only the build frontier, never the founder's path")
    pe = sub.add_parser("people", help="one record per person or partner, joined across missions; contacts no one")
    pes = pe.add_subparsers(dest="people_cmd", required=True)
    pes.add_parser("list", help="everyone your missions and signed records name")
    pes.add_parser("show", help="one person: roles, terms, consent, and every case, promise and outcome").add_argument("person")
    for act, what in (("declare", "their roles, terms and expertise; replaces the last declaration"),
                      ("consent", "they agreed to be contacted, until a date"),
                      ("withdraw", "they asked not to be contacted"),
                      ("replied", "they answered in one mission, so it raises no follow-up"),
                      ("erase", "hide everything before now from their record and stop contact")):
        a = pes.add_parser(act, help="founder-signed: " + what)
        a.add_argument("person", help="their name, or the identifier `greg people list` shows")
        if act == "declare":
            a.add_argument("--role", action="append", required=True,
                           choices=["customer", "creator", "institution", "distribution_partner", "worker"])
            a.add_argument("--terms", help="the file of the terms agreed with them; only its sha256 is recorded")
            a.add_argument("--expertise", action="append", default=[], metavar="FIELD=EVIDENCE_FILE@UNTIL",
                           help="a field, the evidence you keep (only its sha256 is recorded) and when it expires")
        if act == "consent":
            a.add_argument("--evidence", required=True, help="the file showing it; only its sha256 is recorded")
            a.add_argument("--until", required=True, help="when the consent ends, e.g. 2027-06-30T00:00:00Z")
        if act == "replied":
            a.add_argument("--mission", required=True)
        a.add_argument("--key", required=True); a.add_argument("--no-passphrase", action="store_true")
        a.add_argument("--ttl-hours", type=int, default=24)
    tr = sub.add_parser("treasury", help="venture books: verified revenue through your waterfall (node N7); moves no money")
    trs = tr.add_subparsers(dest="treasury_cmd", required=True)
    trs.add_parser("books", help="per venture: verified revenue, obligations and reserves, reinvestable surplus, transfers")
    trs.add_parser("objectives", help="per venture: money, the trust floors under it, what is not measured, and whether "
                                      "a compounding claim is supported")
    trset = trs.add_parser("set", help="founder-signed: per-tier amounts for one venture and currency")
    trset.add_argument("--venture", required=True); trset.add_argument("--currency", default="USD")
    trset.add_argument("--tier", action="append", default=[], metavar="TIER=AMOUNT",
                       help="a tier of capital/allocation-policy.yaml and its amount, e.g. taxes_and_binding_legal_obligations=300")
    trset.add_argument("--key", required=True); trset.add_argument("--no-passphrase", action="store_true")
    trset.add_argument("--ttl-hours", type=int, default=24)
    for name, what in (("cash", "dated inflows and outflows per currency, and the lowest projected balance with its date"),
                       ("cohorts", "customers by first-purchase period, with later purchases and refunds per group")):
        figure = trs.add_parser(name, help=what)
        figure.add_argument("--venture", required=True)
    figure.add_argument("--period", choices=["month", "quarter"], default="month")
    trm = trs.add_parser("market", help="which competitor and customer records stand today, and whether a positioning does")
    trm.add_argument("--file", required=True, help="the market.json beside a signal")
    trm.add_argument("--source-root", required=True, help="the folder its cited sources are in")
    trc = trs.add_parser("cash-set", help="founder-signed: a venture's opening balance and dated obligations; moves no money")
    trc.add_argument("--file", required=True, help="JSON: venture, currency, opening_balance (or null), obligations")
    trc.add_argument("--key", required=True); trc.add_argument("--no-passphrase", action="store_true")
    trc.add_argument("--ttl-hours", type=int, default=24)
    so = sub.add_parser("sop", help="standard operating procedures learned from verified closures (node N4)")
    sos = so.add_subparsers(dest="sop_cmd", required=True)
    sos.add_parser("list", help="proposed and ratified procedures, and whether each is compounding")
    sos.add_parser("trend", help="interventions, model calls and model cost per verified outcome, before and after")
    sosh = sos.add_parser("show", help="one procedure: its evidence, workflow slots and what may be pre-approved")
    sosh.add_argument("procedure_id")
    sor = sos.add_parser("ratify", help="founder-signed: register a proposed procedure")
    sor.add_argument("procedure_id")
    sor.add_argument("--pre-approve", action="append", default=[], metavar="STEP",
                     help="a step you approved in every verified run; future runs carry it in their signed cone")
    sou = sos.add_parser("run", help="founder-signed: one run of a ratified procedure, with zero model calls")
    sou.add_argument("procedure_id")
    sou.add_argument("--set", action="append", default=[], metavar="SLOT=VALUE", help="a value for one slot")
    sou.add_argument("--horizon-days", type=float, default=None)
    sou.add_argument("--venture", help="run the procedure for another venture (a capability transplant)")
    sou.add_argument("--print-only", action="store_true", help="show the mission without signing")
    for q in (sor, sou):
        q.add_argument("--key"); q.add_argument("--no-passphrase", action="store_true")
        q.add_argument("--ttl-hours", type=int, default=24)
    sub.add_parser("resilience", help="read-only: failure/recovery episodes, antifragility evidence, common causes, "
                                       "dependency concentration and organ-vs-system decoupling warnings")
    gv = sub.add_parser("gravity", help="Goal Gravity: one read-only analysis turn (--situation), or the body's "
                                         "persistent goals: goals | authorize | control | evidence")
    gv.add_argument("action", nargs="?", choices=["goals", "authorize", "control", "evidence"],
                    help="goals: read-only list; authorize: sign a GOAL; control: sign a GOAL_CONTROL; "
                         "evidence: ledger hashes behind one goal")
    gv.add_argument("target", nargs="?", help="authorize: GOAL JSON file; control/evidence: goal id (or prefix)")
    gv.add_argument("--situation", help="typed situation JSON (sensing evidence, never authority); the one-turn "
                                        "analysis, required when no action is given")
    gv.add_argument("--from-mission", help="authorize: derive the GOAL deterministically from this signed mission")
    gv.add_argument("--kind", help="control: stop_pushing | lower_priority | never_use_tactic | do_not_monitor | "
                                   "ask_before | forget_route | revoke_capability | change_goal | revoke")
    gv.add_argument("--value", help="control: the value (JSON, e.g. true or 4, or plain text)")
    gv.add_argument("--reason", default="")
    gv.add_argument("--key", help="founder key (a delegated phone key may only narrow a goal)")
    gv.add_argument("--no-passphrase", action="store_true")
    gv.add_argument("--ttl-hours", type=int, default=24)
    gv.add_argument("--print-only", action="store_true", help="authorize: print the GOAL body without signing")
    gv.add_argument("--supersedes", help="authorize: replace this admitted goal (id or prefix); it stays on the "
                                         "ledger as superseded")
    cp = sub.add_parser("compute", help="the body's compute: measured pressure, a fixed benchmark and before/after "
                                        "verification; it buys, rents and installs nothing")
    cps = cp.add_subparsers(dest="compute_cmd", required=True)
    cps.add_parser("status", help="read-only: a live sample, the sustained bottleneck, the COMPUTE asks per "
                                  "resource and measured mission step time")
    cb = cps.add_parser("benchmark", help="run the fixed workload in a scratch directory; writes --out only, "
                                          "never the body's ledger and never over a file that is not a benchmark")
    cb.add_argument("--out", required=True)
    cb.add_argument("--runs", type=int, default=None, help="replicates (default 7; verify needs at least 5)")
    cv = cps.add_parser("verify", help="did --after measurably beat --before (one-sided permutation test above "
                                       "the before run's noise, on a host no quieter than before)")
    cv.add_argument("--before", required=True)
    cv.add_argument("--after", required=True)
    pr = sub.add_parser("presence", help="was the body actually running: measured availability, absences, late work")
    pr.add_argument("--hours", type=float, default=72.0)
    mcp = sub.add_parser("mcp", help="MCP tool servers you installed under GREG's read roots (read-only)")
    mcps = mcp.add_subparsers(dest="mcp_cmd", required=True)
    mcl = mcps.add_parser("list", help="the servers found; with --tools, each one's tools (run confined, no network)")
    mcl.add_argument("--tools", action="store_true")
    mlo = mcps.add_parser("login", help="authorize GREG at a remote MCP server (OAuth; you approve in your browser); "
                                        "the tokens stay in this body's secret broker under mcp:<name>")
    mlo.add_argument("name")
    mlo.add_argument("url")
    mto = mcps.add_parser("token", help="keep a bearer token a hosted MCP server gave you, with its address and the "
                                        "tools it lists (read from a hidden prompt or stdin, never the command line)")
    mto.add_argument("name")
    mto.add_argument("url")
    bu = sub.add_parser("bundle", help="read-only: does this install still match the verified bundle it came from")
    bu.add_subparsers(dest="bundle_cmd", required=True).add_parser("verify")
    doc = sub.add_parser("doctor", help="read-only first-body prerequisites; creates no key, service or body")
    doc.add_argument("--chromebook", action="store_true", required=True)
    fd = sub.add_parser("foundry", help="the Foundry arsenal: completion status, systems, GREG's own graph and reputation")
    fds = fd.add_subparsers(dest="foundry_cmd", required=True)
    fds.add_parser("status", help="N of 55 systems complete; every outstanding obligation")
    fdr = fds.add_parser("run", help="run one system's reproducible exercise"); fdr.add_argument("system", type=int)
    fdw = fds.add_parser("why", help="causal ancestry of a GREG event (knowledge graph over the ledger)")
    fdw.add_argument("event_id")
    fds.add_parser("reputation", help="capability reputation from appraised GREG closures")
    fdt = fds.add_parser("trace", help="one correlated trace per mission: decisions, actions, costs, outcomes")
    fdt.add_argument("--mission")
    fdc = fds.add_parser("changed", help="why a GREG metric changed across a split time")
    fdc.add_argument("metric"); fdc.add_argument("--split", required=True, help="ISO time dividing before/after")
    fdb = fds.add_parser("seed", help="Institutional Seed: content-addressed backup of this body (private keys excluded)")
    fdb.add_argument("--out", required=True, help="seed store directory, outside the body home")
    fdr2 = fds.add_parser("restore", help="restore --home (empty) from an Institutional Seed; the body comes back "
                                          "held until a founder-key BODY_RESUME issued after the restore")
    fdr2.add_argument("--store", required=True, help="the seed store directory")
    fdr2.add_argument("--seed", required=True, help="the seed's sha256: address, as `greg foundry seed` printed it")
    sub.add_parser("learning", help="brief corrections per labelled brief, and every learned change kept, rejected or reverted")
    acc = sub.add_parser("acceptance", help="read-only founder-device acceptance report from this body's own ledger")
    acc.add_argument("--path", action="store_true",
                     help="run every predicated path node's acceptance instead (greg/path_acceptance.py); a rehearsal "
                          "body or a test key is refused: exit 0 accepted, 1 not yet, 2 refused")
    acc.add_argument("--node", action="append", metavar="N3", help="with --path: only this node (repeatable)")
    cd = sub.add_parser("cathedral", help="read-only: the constitution's cathedral kill condition over a window, git "
                                          "activity against founder-tier outcomes; asks, pauses and grants nothing")
    cd.add_argument("--repo", help="the git repository whose activity is measured (default: this kernel checkout)")
    cdw = cd.add_mutually_exclusive_group()
    cdw.add_argument("--days", type=float, help="window length ending at --until (default 30)")
    cdw.add_argument("--since", help="window start, ISO 8601 (UTC when no offset is given)")
    cd.add_argument("--until", help="window end, ISO 8601 (default: now)")
    cd.add_argument("--body", nargs="?", const="", default=None, metavar="HOME",
                    help="read outcomes from a body's ledger, read-only: the body at --home, or HOME")
    sub.add_parser("kill-conditions", help="read-only: the constitution's self_authorization kill condition, clause by "
                                           "clause, against this body's ledger, and the suspension in force; exit 3 "
                                           "when a clause is violated")
    bl = sub.add_parser("blockers", help="read-only: each open mission blocker, typed: why, when it is reconsidered, "
                                         "the evidence and authority it needs, and the next move")
    bl.add_argument("--mission", default=None, help="only this mission's blocker")
    derivatives.add_parser(sub)
    rh = sub.add_parser("rehearse", help="credential-free rehearsal: a throwaway body and REHEARSAL key run the "
                                          "Founder's First Mission end to end, or --path for N3 then N4 then N7 "
                                          "on that one body")
    rh.add_argument("--dir"); rh.add_argument("--kernel-root"); rh.add_argument("--effort", type=int, default=8)
    rh.add_argument("--path", action="store_true",
                    help="on one throwaway body, reach N3, then N4, then N7 in that order; the founder's path "
                         "does not move")
    rh.add_argument("--process", action="store_true",
                    help="with --path: run that body as its own Body.run process, driven only by signed inbox files, "
                         "and SIGKILL and restart it between N4 and N7")
    rh.add_argument("--console", type=int, help="then serve Mission Control for that body on this port")
    c = sub.add_parser("console", help="the founder console on http://127.0.0.1:PORT")
    c.add_argument("--key", help="founder key; without it the console is read-only")
    c.add_argument("--no-passphrase", action="store_true"); c.add_argument("--port", type=int, default=8766)
    c.add_argument("--no-model", action="store_true", help="plan with templates only (no model calls)")
    m = sub.add_parser("morning"); m.add_argument("--mark-reviewed", action="store_true")
    r = sub.add_parser("run"); r.add_argument("--tick-seconds", type=float, default=30.0)
    r.add_argument("--max-ticks", type=int)
    r.add_argument("--builder", choices=["none", "claude-code", "models"], default="none",
                   help="Capability Genesis builder: claude-code (local CLI) or models (every reachable route: "
                        "local Ollama, Anthropic API, OpenAI API, Claude Code, with failover). Spends only a mission's signed "
                        "build budget")
    r.add_argument("--clear-stop", action="store_true",
                   help="remove a previous local STOP file (a deliberate human restart)")
    sv = sub.add_parser("service"); svs = sv.add_subparsers(dest="service_cmd", required=True)
    si = svs.add_parser("install"); si.add_argument("--platform", required=True, choices=["macos", "linux", "supervisord"])
    si.add_argument("--target-dir")
    si.add_argument("--remote", action="store_true", help="the phone channel (greg serve) instead of the body")
    si.add_argument("--builder", choices=["none", "claude-code", "models"], default="none",
                    help="let the installed body build and repair capabilities (spends only signed build budgets)")
    args = p.parse_args(argv)
    home = args.home

    try:
        if args.cmd == "init":
            print(json.dumps(init_body(home, read_roots=args.read_root or [str(Path.home())],
                                       deliver_root=args.deliver_root, local_model=args.local_model,
                                       confined_egress=args.confined_egress,
                                       worker_confinement=args.worker_confinement), indent=1))
        elif args.cmd == "founder" and args.founder_cmd == "keygen":
            print(generate_founder_key(args.key, _passphrase(args, confirm=True)))
        elif args.cmd == "founder" and args.founder_cmd == "public":
            key = _load_key(args.key, _passphrase(args))
            print(public_bytes(key.public_key()).hex())
        elif args.cmd == "founder" and args.founder_cmd == "enroll":
            with Body(home) as body:
                print(json.dumps(body.enroll_founder(args.pubkey), indent=1))
        elif args.cmd == "mission" and args.action == "show":
            # What signing this mission file lets GREG do, its bounded retries and maximum exposure (Decision 1,
            # 2026-12-15), shown before anything is signed. Reads the file only; signs and drops nothing.
            from greg.missions import validate_mission
            from greg.planner import authority_summary
            from greg.capabilities import BUILTINS
            spec = validate_mission(json.loads(Path(args.target).read_text()))
            print(json.dumps({"mission_id": spec["mission_id"], "signing_lets_greg": authority_summary(
                spec, [{"capability_id": cid, "consequence_class": m.consequence_class}
                       for cid, (m, _) in BUILTINS.items()])}, indent=1))
        elif args.cmd == "mission":
            if args.action == "submit":
                spec = json.loads(Path(args.target).read_text())
            else:
                from greg import templates
                if args.target in ("repo-guardian", "integration-watch"):
                    spec = templates.TEMPLATES[args.target](repositories=dict(r.split("=", 1) for r in args.repo),
                                                   expected_pin=args.pin, expected_version=args.pkg_version,
                                                   cadence_seconds=args.cadence_seconds or 21600)
                elif args.target == "workspace-note":
                    note = Layout(home).workspace / "m_first-note" / "note.txt"
                    spec = templates.workspace_note(text=args.text, must_contain=args.must_contain,
                                                    workspace_file=note)
                elif args.target == "schedule-in-words":
                    if not args.text:
                        raise BodyError("schedule-in-words needs --text with the schedule in the controlled language")
                    spec = templates.schedule_in_words(text=args.text)
                elif args.target == "verify-download":
                    spec = templates.verify_download(file=Path(args.file), sha256=args.sha256,
                                                     workspace_root=Layout(home).workspace)
                elif args.target == "word-limit":
                    spec = templates.word_limit(file=Path(args.file), max_words=args.max_words,
                                                workspace_root=Layout(home).workspace)
                elif args.target == "business-case":
                    missing = [f for f in ("case", "buyer", "offer", "price", "acceptance") if not getattr(args, f)]
                    if missing:
                        raise BodyError("business-case needs " + ", ".join("--" + f for f in missing))
                    spec = templates.business_case(case=args.case, buyer=args.buyer, offer=args.offer,
                                                   price=args.price, currency=args.currency,
                                                   acceptance=args.acceptance, statement=args.statement,
                                                   workspace_root=Layout(home).workspace, venture=args.venture,
                                                   approve_writes=args.approve_writes,
                                                   follow_up_days=args.follow_up_days)
                elif args.target == "customer-question":
                    if not (args.case and args.question):
                        raise BodyError("customer-question needs --case and --question")
                    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                        signed = {e.payload["mission_id"]: e.payload["spec"] for e in journal.replay("mission.registered")}
                    case = signed.get(args.case) or signed.get("m:case-" + args.case)
                    if case is None:
                        raise BodyError(f"{args.case} is not a signed case on this body")
                    spec = templates.customer_question(question=Path(args.question), case=case,
                                                       workspace_root=Layout(home).workspace)
                elif args.target == "cognition":
                    if not args.problem:
                        raise BodyError('cognition needs --problem')
                    spec = templates.cognitive_problem(json.loads(Path(args.problem).read_text()))
                elif args.target == "shared-work":
                    missing = [f for f in ("task", "person", "relationship", "function", "acceptance")
                               if not getattr(args, f)]
                    if missing:
                        raise BodyError("shared-work needs " + ", ".join("--" + f for f in missing))
                    spec = templates.shared_work(task=args.task, person=args.person, relationship=args.relationship,
                                                 function=args.function, deliverable=args.deliverable,
                                                 acceptance=args.acceptance, workspace_root=Layout(home).workspace,
                                                 expertise=args.expertise, role=args.role,
                                                 terms_sha256=_sha256_of(args.terms) if args.terms else None)
                elif args.target == "human-work":
                    if not (args.function and args.purpose):
                        raise BodyError("human-work needs --function and --purpose")
                    spec = templates.human_work(function=args.function, purpose=args.purpose,
                                                deliverable=args.deliverable, workspace_root=Layout(home).workspace)
                elif args.target == "engineering-brief":
                    spec = templates.engineering_brief(local=dict(r.split("=", 1) for r in args.local),
                                                       github=args.github, daily=args.daily,
                                                       preauthorize_delivery=args.preauthorize_delivery,
                                                       stale_days=args.stale_days)
                elif args.target == "venture-assessment":
                    missing = [f for f in ("railscout", "wmi", "manifest", "source_root") if not getattr(args, f)]
                    if missing:
                        raise BodyError(f"venture-assessment needs --{', --'.join(m.replace('_', '-') for m in missing)}")
                    spec = templates.venture_assessment(railscout_root=args.railscout, wmi_root=args.wmi,
                                                        manifest=args.manifest, source_root=args.source_root,
                                                        preauthorize_delivery=args.preauthorize_delivery,
                                                        standing=args.standing,
                                                        cadence_seconds=args.cadence_seconds or 3600)
                elif args.target == "organ-exchange":
                    missing = [f for f in ("daleobanks", "wmi", "signal") if not getattr(args, f)]
                    if missing:
                        raise BodyError(f"organ-exchange needs --{', --'.join(missing)}")
                    spec = templates.organ_exchange(daleobanks_root=args.daleobanks, wmi_root=args.wmi,
                                                    signal=args.signal, preauthorize_delivery=args.preauthorize_delivery)
                else:
                    raise BodyError(f"unknown template {args.target}; known: {sorted(templates.TEMPLATES)}")
            from greg.missions import validate_mission
            validate_mission(spec)
            _known_person(home, spec)
            if getattr(args, "print_only", False):
                print(json.dumps(spec, indent=1))
            else:
                print(_drop(home, "MISSION", spec, args))
        elif args.cmd == "accept":
            print(_drop(home, "CRITIQUE", {"target_event_id": args.event_id, "verdict": "accept",
                                           "evidence_type": "founder_judgment", "text": args.text}, args))
        elif args.cmd == "founder" and args.founder_cmd == "rotate":
            print(_rotate(home, args))
        elif args.cmd == "founder" and args.founder_cmd == "attest":
            print(*_drop_attested(home, None, {}, args, require=True), sep="\n")
        elif args.cmd == "body" and args.body_cmd == "designate":
            # With a protected key the same signature session also attests the founder tier, so the
            # installer's designation step is the one place Alfonso types his passphrase for both.
            print(*_drop_attested(home, "BODY_DESIGNATE", {"purpose": "first_founder_body"}, args), sep="\n")
        elif args.cmd == "model" and args.model_cmd == "set":
            from greg.models import validate_route_selection
            if args.off and (args.route or args.local_model):
                raise BodyError("--off cannot be combined with --route or --local-model")
            if not args.off and not args.route:
                raise BodyError("name one or more --route, or use --off")
            selection = validate_route_selection({"order": args.route,
                                                  **({"ollama_model": args.local_model}
                                                     if args.local_model is not None else {})})
            print(_drop(home, "MODEL_ROUTE_SET", selection, args))
        elif args.cmd == "cognition":
            from greg.cognition.cortex import compile_problem, registry_view
            if args.cognition_cmd == "inventory":
                if Layout(home).ledger.exists():
                    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                        registry = registry_view(journal)
                else:
                    registry = registry_view()
                data = [{**m.to_dict(), "attached": registry.usable(cid)[0]} for cid, m in registry.manifests.items()
                        if cid.startswith("cognition.")]
            elif args.cognition_cmd == "genomes":
                from greg.cognition.genome_library import export
                data = export()
            elif args.cognition_cmd == "advantage":
                from greg.cognition.advantage import compile_map
                data = compile_map(json.loads(Path(args.map).read_text()),
                                   {"objective": args.objective, "outcome_node": args.outcome})
            elif args.cognition_cmd == "destinations":
                from greg.cognition.advantage import export as advantage_export
                data = advantage_export()["destinations"]
            elif args.cognition_cmd == "challenges":
                from greg.cognition import disclosure
                from greg.cognition.contracts import CognitionError
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    try:
                        data = disclosure.challenge_map(journal, json.loads(Path(args.holder).read_text()))
                    except CognitionError as exc:
                        raise BodyError(str(exc)) from None
            elif args.cognition_cmd in ("package", "verify-package"):
                from greg.cognition import disclosure
                from greg.cognition.contracts import CognitionError
                if args.cognition_cmd == "verify-package":
                    data = disclosure.verify_presentation(json.loads(Path(args.presentation).read_text()))
                    print(json.dumps(data, indent=2))
                    return 0 if data["valid"] else 1
                out = Path(args.out).expanduser().resolve()
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    refs = list(args.receipt) + (disclosure.receipts_for_mission(journal, args.mission) if args.mission else [])
                    try:
                        holder = disclosure.build_package(journal, refs, recipient=args.recipient, purpose=args.purpose,
                                                          requested_remedy=args.remedy, authorized_action_ref=args.action_ref,
                                                          reveal=args.reveal, withhold=args.withhold, decoys=args.decoys)
                    except CognitionError as exc:
                        raise BodyError(str(exc)) from None
                out.mkdir(parents=True, exist_ok=True)
                presentation = disclosure.present(holder)
                for name, content, mode in (("holder.json", holder, 0o600), ("presentation.json", presentation, 0o644)):
                    _replace_with(out / name, json.dumps(content, indent=1) + "\n", mode)
                checked = disclosure.verify_presentation(presentation)
                data = {"package_digest": holder["package_digest"], "items": len(holder["package"]["items"]),
                        "contradictions": holder["package"]["contradictions"], "revealed": holder["default_reveal"],
                        "holder": str(out / "holder.json"), "presentation": str(out / "presentation.json"),
                        "presentation_verifies": checked["valid"], "sent": False,
                        "note": "nothing was sent; share presentation.json yourself, keep holder.json private"}
            elif args.cognition_cmd == "calibration":
                from greg.cognition.settlement import awaiting_realization, community_outcome_claims, \
                    outcome_calibration
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = {"calibration": outcome_calibration(journal),
                            "awaiting_realization": awaiting_realization(journal),
                            "community_outcome_claims": community_outcome_claims(journal), "authority_created": False}
            elif args.cognition_cmd == "review":
                from greg.cognition.outcome_review import review
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = review(journal, registry_view(journal))
            elif args.cognition_cmd == "knowledge":
                from greg.cognition.settlement import competence
                from greg.cognition.cells import cells
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    registry = registry_view(journal)
                    data = {"competence": [{"method": k[0], "version": k[1], "geometry_key": k[2], **v}
                                           for k, v in competence(journal).items()],
                            "cells": cells(journal, registry), "authority_created": False}
            else:
                request = json.loads(Path(args.request).read_text())
                if "problem" in request:          # cortex contract: validated by the bridge, same entry
                    from greg.cognition.bridge import _validate
                    _validate(request)
                else:
                    compile_problem(request)
                try:
                    expected = json.loads(args.equals)
                except ValueError:
                    expected = args.equals
                target = "cognition:" + request["problem_id"]
                step = {"capability": "cognition.solve", "target": target, "params": request}
                data = {"mission_id": args.id, "founder_expression": "Solve the supplied bounded cognitive problem with typed evidence",
                        "intended_effect": "Reobserved computation satisfying the founder's stated predicate; no external consequence",
                        "closure": {"kind": "bounded"}, "priority": 50,
                        "success_checks": [{"check_id": "cognitive-answer", "description": "typed answer satisfies the requested predicate",
                                            "sensor": step, "predicate": {"op": "equals", "field": args.field, "value": expected}}],
                        "strategies": [{**step, "action_id": "recompute", "advances": ["cognitive-answer"], "rationale": "bounded recomputation"}],
                        "light_cone": {"capabilities": ["cognition.solve"], "targets": [target], "max_consequence_class": "read_only",
                                       "budget_usd": 0, "horizon": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}}
                if not args.print_only:
                    if not args.key:
                        raise BodyError("cognitive mission needs --key or --print-only")
                    print(_drop(home, "MISSION", data, args))
                    return 0
            print(json.dumps(data, indent=2))
        elif args.cmd in ("vepmc", "routing"):
            from greg import metrics, routing
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                data = metrics.vepmc(journal) if args.cmd == "vepmc" else routing.routing_knowledge(journal)
            print(json.dumps(data, indent=1))
        elif args.cmd == "autonomy":
            from greg import autonomy
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                print(json.dumps(autonomy.report(journal), indent=1))
        elif args.cmd == "path":
            from greg import path as devpath

            def where(journal):
                if getattr(args, "build", False):
                    return devpath.build_status(journal)
                if not getattr(args, "node", None):
                    return devpath.position(journal)
                try:
                    return devpath.measure(journal, args.node)
                except devpath.PathError as exc:
                    raise BodyError(str(exc)) from None
            if Layout(home).ledger.exists():
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = where(journal)
            else:
                data = where(None)
            print(json.dumps(data, indent=1))
        elif args.cmd == "people":
            print(_people(home, args))
        elif args.cmd == "treasury":
            from greg import trust_floors, venture_books
            if args.treasury_cmd == "books":
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    print(json.dumps({"books": venture_books.books(journal),
                                      "transfers": venture_books.transfers(journal)}, indent=1))
            elif args.treasury_cmd in ("cash", "cohorts", "market", "cash-set"):
                print(_venture_figures(home, args))
            elif args.treasury_cmd == "objectives":
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    print(json.dumps({"objectives": trust_floors.vectors(journal)}, indent=1))
            else:
                pairs = [t.partition("=") for t in args.tier]
                if not pairs or any(not sep for _, sep, _ in pairs):
                    raise BodyError("name each tier as --tier TIER=AMOUNT")
                try:
                    body = venture_books.validate_requirements({"venture": args.venture,
                                                                "currency": args.currency.upper(),
                                                                "requirements": {k: v for k, _, v in pairs}})
                except venture_books.BooksError as exc:
                    raise BodyError(str(exc)) from None
                print(_drop(home, "TREASURY_REQUIREMENTS", body, args))
        elif args.cmd == "sop":
            print(json.dumps(_sop(home, args), indent=1))
        elif args.cmd == "resilience":
            from greg import resilience
            if Layout(home).ledger.exists():
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = resilience.summary(journal)
            else:
                data = {"reality_status": "NO_BODY_LEDGER", "note": "measure on the body"}
            print(json.dumps(data, indent=1, default=str))
        elif args.cmd == "gravity" and args.action is not None:
            _gravity_action(home, args)
        elif args.cmd == "gravity":
            from foundry.lawful_leverage import LeverageRefused
            from greg import gravity
            if not args.situation:
                raise BodyError("gravity needs --situation, or an action: goals | authorize | control | evidence")
            situation = json.loads(Path(args.situation).read_text())
            try:
                if Layout(home).ledger.exists():
                    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                        data = gravity.step(situation, journal=journal)
                else:
                    data = gravity.step(situation)
            except (gravity.GravityError, LeverageRefused) as exc:     # a refusal, reported like any other
                raise BodyError(f"gravity refused the situation: {exc}") from exc
            print(json.dumps(data, indent=1))
        elif args.cmd == "compute":
            from greg import compute
            # The body is the ledger's one writer: these read it through a read-only view, or touch files only.
            if args.compute_cmd == "status":
                where = Path(home) if Path(home).exists() else Path.home()
                if Layout(home).ledger.exists():
                    with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                        data = {"sample": compute.sample(where), **compute.status(journal)}
                else:
                    data = {"sample": compute.sample(where), "reality_status": "NO_BODY_LEDGER"}
                print(json.dumps(data, indent=1))
            elif args.compute_cmd == "benchmark":
                out = Path(args.out).expanduser().resolve()
                body_home = Layout(home).home              # the home the body itself uses: '~' expanded, resolved
                if any(p == body_home or (p.exists() and body_home.exists() and p.samefile(body_home))
                       for p in (out, *out.parents)):
                    raise BodyError("benchmark results live outside the body; the CLI writes nothing in its home")
                if out.exists():                           # it replaces only its own earlier result, never a file
                    try:
                        kept = json.loads(out.read_text())
                    except (OSError, ValueError, UnicodeDecodeError):
                        kept = None
                    if not isinstance(kept, dict) or kept.get("kind") != "compute.benchmark":
                        raise BodyError(f"{out} exists and is not a benchmark result; the CLI will not overwrite it")
                runs = compute.BENCHMARK_RUNS if args.runs is None else args.runs
                if runs < 1:
                    raise BodyError("--runs must be at least 1")
                result = compute.benchmark(runs)
                try:
                    _replace_with(out, json.dumps(result, indent=1))
                except OSError as exc:
                    raise BodyError(f"cannot write {out}: {exc.strerror}") from None
                shown = {k: result[k] for k in ("runs", "median_seconds", "iqr_seconds", "deterministic")}
                print(json.dumps({"written": str(out), **shown}, indent=1))
            else:
                try:
                    runs = [json.loads(Path(p).expanduser().read_text()) for p in (args.before, args.after)]
                    print(json.dumps(compute.verify_improvement(*runs), indent=1))
                except (OSError, ValueError) as exc:
                    raise BodyError(f"cannot compare these benchmark files: {exc}") from None
        elif args.cmd == "presence":
            from greg import presence
            now = datetime.now(timezone.utc)
            try:
                heartbeat = json.loads(Layout(home).heartbeat.read_text())
            except (OSError, ValueError):
                heartbeat = None
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                data = presence.summary(journal, now=now, since=now - timedelta(hours=args.hours),
                                        heartbeat=heartbeat)
            print(json.dumps(data, indent=1))
        elif args.cmd == "foundry":
            from foundry import completion
            if args.foundry_cmd == "status":
                print(json.dumps(completion.status(), indent=1))
            elif args.foundry_cmd == "run":
                print(json.dumps(completion.run(args.system), indent=1, default=str))
            elif args.foundry_cmd == "restore":
                from greg.recovery import restore_body
                print(json.dumps(restore_body(Path(args.store).expanduser().resolve(), args.seed, Path(home)),
                                 indent=1))
            elif args.foundry_cmd == "seed":
                from foundry.systems import seed
                out = Path(args.out).expanduser().resolve()
                if Path(home).resolve() in (out, *out.parents):
                    raise BodyError("the seed must live outside the body it backs up")
                print(json.dumps(seed.make_seed(Path(home), out), indent=1))
            else:
                from foundry.systems import graph, reputation
                # One clock: the ledger's record time. A payload's own `at` is the mission engine's tick time,
                # taken before the tick reads its inbox, so an approved action would sort before its approval.
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    events = [{"type": e.type, "event_id": e.event_id, "payload": e.payload,
                               "at": e.occurred_at} for e in journal.replay("")]
                if args.foundry_cmd in ("trace", "changed"):
                    from foundry.systems import observability
                    if args.foundry_cmd == "trace":
                        data = observability.correlate(events, args.mission)
                        data["metrics"] = observability.metrics(events)
                    else:
                        data = observability.why_changed(events, args.metric, split=args.split)
                    print(json.dumps(data, indent=1, default=str))
                elif args.foundry_cmd == "why":
                    g = graph.from_greg(events)
                    node = next((n for n in g.nodes if n.endswith(args.event_id)), None)
                    if node is None:
                        raise BodyError(f"no graph node for event {args.event_id}")
                    print(json.dumps({"node": node, "causes": g.why(node), "effects": g.impact(node)}, indent=1))
                else:
                    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
                    print(json.dumps(reputation.score(reputation.from_greg(events), now=now), indent=1))
        elif args.cmd == "decide":
            print(_drop(home, "DECISION", {"request_id": args.request_id, "answer": args.answer,
                                           "reason": args.reason}, args))
        elif args.cmd == "critique":
            body = {"target_event_id": args.event_id, "verdict": args.verdict,
                    "evidence_type": args.evidence_type, "text": args.text}
            if args.exclude_strategy:
                body["exclude_strategy"] = True
            if args.regression:
                body["regression"] = args.regression
            if args.missed is not None or args.noise is not None:
                body["attention"] = {"missed": args.missed or [], "noise": args.noise or []}
            if args.claim_failing:
                body["failure_claim"] = {"missed_failing": args.claim_failing}
            print(_drop(home, "CRITIQUE", body, args))
        elif args.cmd in ("pause", "resume"):
            print(_drop(home, "BODY_" + args.cmd.upper(), {}, args))
        elif args.cmd == "stop":
            if args.local:  # physical/OS-level authority over this machine always works
                Layout(home).stop_file.touch()
                print("STOP file written; the body exits at its next check")
            else:
                print(_drop(home, "BODY_STOP", {}, args))
        elif args.cmd in ("attach", "detach"):
            print(_drop(home, "CAPABILITY_" + args.cmd.upper(), {"capability_id": args.capability_id}, args))
        elif args.cmd == "grant":
            print(_grant(home, args))
        elif args.cmd == "grant-suggest":
            print(_grant_suggest(home, args))
        elif args.cmd == "grant-revoke":
            print(_drop(home, "CAPABILITY_GRANT_REVOKE", {"grant_id": args.grant_id, "reason": args.reason}, args))
        elif args.cmd == "realize" and args.resolves:
            if not args.note.strip():
                raise BodyError("--note states the basis of the resolution: the record that decides it")
            print(_drop(home, "REALIZATION", {"receipt": args.receipt, "resolves": args.resolves,
                                              "accept": args.accept, "note": args.note}, args))
        elif args.cmd == "realize":
            if args.accept:
                raise BodyError("--accept is used with --resolves")
            realized = args.value
            if args.objective_value is not None:
                import math
                if not math.isfinite(args.objective_value):
                    raise BodyError("--objective-value requires one finite number")
                realized = args.objective_value
            print(_drop(home, "REALIZATION", {"receipt": args.receipt, "realized": realized, "source": args.source,
                                              "note": args.note}, args))
        elif args.cmd == "lifecycle":
            print(_drop(home, "LIFECYCLE", {"mission_id": args.mission_id, "state": args.state,
                                            "reason": args.reason}, args))
        elif args.cmd == "blockers":
            from greg import blockers
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                print(json.dumps(blockers.open_blockers(journal, home=home, mission_id=args.mission), indent=1))
        elif args.cmd == "content":
            try:
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    print(json.dumps(derivatives.main(args, journal), indent=1, ensure_ascii=False))
            except derivatives.DerivativeError as exc:
                raise BodyError(str(exc)) from None
        elif args.cmd == "kill-conditions":
            from greg import kill_conditions
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                data = {**kill_conditions.evaluate(journal), "suspension": kill_conditions.suspension(journal)}
            print(json.dumps(data, indent=1))
            return 3 if data["met"] else 0
        elif args.cmd == "acceptance":
            from greg import acceptance, path_acceptance
            if args.node and not args.path:
                raise BodyError("--node needs --path")
            if not args.path:
                return acceptance.main(home)
            from greg.path import PathError
            try:
                return path_acceptance.main(home, args.node)
            except PathError as exc:
                raise BodyError(str(exc)) from None
        elif args.cmd == "cathedral":
            from greg import cathedral
            try:
                since, until = cathedral.window(since=args.since, until=args.until, days=args.days)
            except cathedral.CathedralError as exc:
                raise BodyError(str(exc)) from None
            repo = args.repo or str(cathedral.KERNEL_ROOT)
            if args.body is None:
                data = cathedral.detect(repo, since=since, until=until)
            else:
                body_home = args.body or home
                if not Layout(body_home).ledger.exists():
                    raise BodyError(f"no body ledger at {body_home}: nothing to read outcomes from")
                with observe(body_home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = cathedral.detect(repo, journal=journal, since=since, until=until, body=str(body_home))
            print(json.dumps(data, indent=1))
        elif args.cmd == "rehearse":
            from greg import rehearsal
            return rehearsal.main(args)
        elif args.cmd == "console":
            from greg import planner
            from greg.capabilities import SecretBroker
            from greg.console import Console, serve
            key = _load_key(args.key, _passphrase(args)) if args.key else None
            layout = Layout(home)
            models_config, egress = None, None
            if layout.config.is_file():
                body_config = json.loads(layout.config.read_text())
                with observe(home, actor="spiffe://uniimente.internal/greg/model-reader") as journal:
                    from greg.models import effective_route_config
                    models_config = effective_route_config(body_config.get("models"), journal)
                from greg.body import egress_relay
                egress = egress_relay(layout.home, body_config)       # #26: the console's model calls too
            transport = None if args.no_model else planner.default_transport(SecretBroker(layout.secrets),
                                                                            config=models_config, egress=egress)
            replacement = (None if args.no_model else
                           lambda selection: planner.default_transport(SecretBroker(layout.secrets), config=selection,
                                                                       egress=egress))
            console = Console(home, key=key, transport=transport, transport_factory=replacement)
            server = serve(console, port=args.port)
            print(f"{NAME} console: open this private link once, in this computer's browser:\n  "
                  f"{console.owner_url(server.server_address[1])}\n(model route: "
                  f"{transport.name if transport else 'off'}; {'signing enabled' if key else 'read-only'}). "
                  "The link works once; other local programs cannot use the console without it. "
                  "Ctrl-C closes the console; the body keeps running.", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                server.server_close()
        elif args.cmd == "device" and args.device_cmd == "enroll":
            expires = datetime.now(timezone.utc) + timedelta(days=args.days)
            print(_drop(home, "DEVICE_ENROLL", {"public_key": args.pubkey, "label": args.label,
                                                "kinds": [k.strip() for k in args.kinds.split(",") if k.strip()],
                                                "expires_at": expires.isoformat().replace("+00:00", "Z")}, args))
        elif args.cmd == "device" and args.device_cmd == "revoke":
            print(_drop(home, "DEVICE_REVOKE", {"device_key_id": args.device_key_id,
                                                **({"suspected_compromise": True}
                                                   if args.suspected_compromise else {})}, args))
        elif args.cmd == "device" and args.device_cmd == "reviews":
            from greg import revocation
            from greg.missions import MissionBook
            if Layout(home).ledger.exists():   # the body is the ledger's one writer: read it through a read-only view
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = {"revocations": revocation.summary(journal, MissionBook(journal)),
                            "reviews": [e.payload for e in journal.replay(revocation.REVIEW_RECORD)]}
            else:
                data = {"revocations": [], "reviews": [], "reality_status": "NO_BODY_LEDGER"}
            print(json.dumps(data, indent=1))
        elif args.cmd == "node" and args.node_cmd == "enroll":
            try:
                cone = json.loads(Path(args.cone).expanduser().read_text())
            except (OSError, ValueError) as exc:
                raise BodyError(f"cannot read the light cone {args.cone}: {exc}") from None
            print(_drop(home, "NODE_ENROLL", {"node_id": args.node_id, "node_public_key": args.pubkey,
                                              "light_cone": cone,
                                              **({"expires_at": args.expires_at} if args.expires_at else {})}, args))
        elif args.cmd == "node" and args.node_cmd == "revoke":
            print(_drop(home, "NODE_REVOKE", {"node_id": args.node_id}, args))
        elif args.cmd == "node":
            from greg import compute
            if Layout(home).ledger.exists():   # the body is the ledger's one writer: read it through a read-only view
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    data = {"nodes": list(compute.node_states(journal).values())}
            else:
                data = {"nodes": [], "reality_status": "NO_BODY_LEDGER"}
            print(json.dumps(data, indent=1))
        elif args.cmd == "anchor" and args.anchor_cmd == "configure":
            print(_drop(home, "ANCHOR_CONFIGURE", {"tsa_url": args.tsa_url,
                                                   "tsa_roots_pem": Path(args.roots).read_text(),
                                                   "interval_minutes": args.interval_minutes}, args))
        elif args.cmd == "anchor" and args.anchor_cmd == "disable":
            print(_drop(home, "ANCHOR_CONFIGURE", {"tsa_url": None}, args))
        elif args.cmd == "anchor" and args.anchor_cmd == "verify":
            from greg import anchor
            if args.witness:
                if not args.roots:
                    raise BodyError("--witness needs --roots: the verifier supplies its own TSA root")
                bundle = json.loads(Path(args.witness).read_text())
                with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                    report = anchor.verify_witness(journal, bundle, Path(args.roots).read_text())
                print(json.dumps(report, indent=1, default=str))
                return 0 if report["verdict"] == "VERIFIED" else 3
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                report = anchor.verify(journal)
            print(json.dumps(report, indent=1, default=str))
            return 0 if report["chain_intact"] and not report["rewritten"] and not report["invalid"] else 3
        elif args.cmd == "anchor" and args.anchor_cmd == "export":
            from greg import anchor
            out = Path(args.out).expanduser().resolve()
            if Path(home).expanduser().resolve() in out.parents:
                raise BodyError("the witness must live outside GREG's home, or GREG's rewrite domain covers it")
            existing = json.loads(out.read_text()) if out.exists() else None
            with observe(home, actor="spiffe://uniimente.internal/greg/cli-reader") as journal:
                try:
                    result = anchor.export_witness(journal, Path(args.roots).read_text(), existing)
                except anchor.AnchorError as exc:
                    raise BodyError(str(exc)) from None
            _replace_with(out, json.dumps(result["bundle"], indent=1) + "\n")
            print(json.dumps({"witness": str(out), "admitted": result["admitted"], "rejected": result["rejected"],
                              "witnessed_heads": len(result["bundle"]["witnesses"])}, indent=1))
        elif args.cmd == "serve":
            from greg.remote import serve
            print(f"greg remote channel on http://{args.host}:{args.port} (loopback only). For the phone: "
                  f"tailscale serve --bg --https=443 http://{args.host}:{args.port}", flush=True)
            return serve(home, args.host, args.port)
        elif args.cmd == "secret":
            from greg.capabilities import SecretBroker
            broker, known = SecretBroker(Layout(home).secrets), _known_handles()
            if args.secret_cmd == "list":
                print(json.dumps({"stored": broker.names(), "known_handles": sorted(known),
                                  "withdrawn": broker.withdrawn(),
                                  "bounds": {n: b for n in broker.names() if (b := _shown_bounds(broker, n))}}, indent=1))
            elif args.secret_cmd == "uses":
                with observe(home, actor="spiffe://uniimente.internal/greg/cli") as journal:
                    print(json.dumps([e.payload for e in journal.replay("credential.used")], indent=1))
            elif args.name not in known and not mcp_handle(args.name):
                raise BodyError(f"unknown credential handle {args.name!r}; known: {', '.join(sorted(known))}, "
                                "or mcp:<name> for an MCP server you installed")
            elif args.secret_cmd == "set" and getattr(args, "from_file", None):
                if not mcp_handle(args.name):
                    raise BodyError("--from-file is for mcp:<name> credentials a server reads as a file")
                bounds = _secret_bounds(args)
                broker.put(args.name, _secret_file(args.from_file), **bounds)
                print(json.dumps({"stored": args.name, "bounds": broker.bounds(args.name), "where": "this body's secret broker (mode 0600); never the "
                                  "ledger", "read_by": "only a mission that names it in secret_files or secrets, after "
                                  "your approval", "original": f"{args.from_file} is unchanged; delete it if this "
                                  "should be the only copy"}, indent=1))
            elif args.secret_cmd == "set":
                bounds = _secret_bounds(args)
                broker.put(args.name, _secret_value(args.name), **bounds)
                print(json.dumps({"stored": args.name, "bounds": broker.bounds(args.name), "where": "this body's secret broker (mode 0600); "
                                  "never the ledger", "read_by": "only capabilities that declare this handle"}, indent=1))
            else:
                print(json.dumps({"removed": args.name if broker.remove(args.name, use_host_copy=args.use_host_copy)
                                  else None}, indent=1))
        elif args.cmd == "intake":
            from greg.body import drop_intake
            content = Path(args.file).read_text() if args.file else sys.stdin.read()
            dropped = drop_intake(home, source=args.source, channel=args.channel, content=content)
            print(json.dumps({"dropped": str(dropped), "authority": "none: data only, read on the body's next tick"},
                             indent=1))
        elif args.cmd == "start":
            stop = Layout(home).stop_file
            prior = stop.read_text() if stop.exists() else None
            stop.unlink(missing_ok=True)
            restart = ("launchctl kickstart gui/$(id -u)/" + service.LABEL if sys.platform == "darwin"
                       else "systemctl --user start greg-body.service")
            print(json.dumps({"cleared_stop": prior, "next": restart + "  (or start the supervisor unit)"}, indent=1))
        elif args.cmd == "learning":
            from greg import improvement
            with observe(home, actor="spiffe://uniimente.internal/greg/cli") as journal:
                print(json.dumps(improvement.report(journal, journal.ledger), indent=1, default=str))
        elif args.cmd == "status":
            print(json.dumps(status(home), indent=1, default=str))
        elif args.cmd == "setup":
            from greg import setup_journey
            result = setup_journey.journey(home)
            print(json.dumps(result, indent=1, default=str) if args.json else setup_journey.render(result))
        elif args.cmd == "mcp" and args.mcp_cmd == "login":
            import asyncio
            import os
            from greg import mcp_login
            from greg.capabilities import SecretBroker

            def show(link):
                print(f"Open this link to authorize GREG at {args.url} (it waits up to 5 minutes):\n{link}",
                      file=sys.stderr, flush=True)
            from greg.capabilities import CapabilityError
            try:
                out = asyncio.run(mcp_login.login(args.name, args.url, SecretBroker(Layout(home).secrets),
                                                  open_url=show, cafile=os.environ.get("GREG_EGRESS_CAFILE")))
            except CapabilityError as exc:
                raise BodyError(f"not logged in: {exc}") from None
            print(json.dumps({**out, "next": f"a mission names bearer {out['handle']}; every call still waits for "
                                             "your approval" + (f", and names {out['renews_at']} in hosts so an "
                                             "expired login can renew" if out["renews_at"] != urlsplit(args.url).hostname
                                             else "")}, indent=1))
        elif args.cmd == "mcp" and args.mcp_cmd == "token":
            import asyncio
            import os
            from greg import mcp_login
            from greg.capabilities import CapabilityError, SecretBroker
            try:
                out = asyncio.run(mcp_login.register_token(args.name, args.url, _secret_value(f"mcp:{args.name}"),
                                                           SecretBroker(Layout(home).secrets),
                                                           cafile=os.environ.get("GREG_EGRESS_CAFILE")))
            except CapabilityError as exc:
                raise BodyError(f"not registered: {exc}") from None
            print(json.dumps({**out, "next": f"a mission names bearer {out['handle']}; every call still waits for "
                                             "your approval"}, indent=1))
        elif args.cmd == "mcp":
            from greg import mcp_tools
            servers = mcp_tools.installed_servers(Layout(home).read_config()["read_roots"])
            if args.tools:
                for server in servers.values():
                    try:
                        server["tools"] = [{k: t[k] for k in ("name", "description", "claims_read_only")} | {
                            "needs": (t.get("input_schema") or {}).get("required", [])}
                            for t in mcp_tools.server_tools(server, scratch_parent=Layout(home).workspace / "mcp-listing")]
                    except Exception as exc:
                        server["tools"] = f"not listed: {str(exc)[:200]}"
            print(json.dumps(servers, indent=1))
        elif args.cmd == "bundle":
            report = bundle_verify()
            print(json.dumps(report, indent=1))
            return 0 if report["verified"] or not report["packaged"] else 3
        elif args.cmd == "black-start":
            from greg import black_start
            report = black_start.assess(home)
            if args.out:
                report["notification_written"] = str(black_start.write_notification(report, args.out))
            print(json.dumps(report, indent=1, default=str))
            return black_start.exit_code(report)
        elif args.cmd == "doctor":
            from greg.doctor import chromebook
            report = chromebook()
            print(json.dumps(report, indent=1))
            return 0 if report["ready_for_linux_service"] else 2
        elif args.cmd == "decisions":
            print(json.dumps(status(home)["decisions_required"], indent=1))
        elif args.cmd == "morning":
            if args.mark_reviewed:  # advancing the review window writes history: the body must be stopped
                try:
                    with Body(home) as body:
                        report = morning_report(body.journal, body.engine)
                        mark_reviewed(body.journal, report)
                except WriterConflict:
                    raise BodyError("the body is running and owns the ledger; read the report without "
                                    "--mark-reviewed, or accept/critique the closure (signed) instead")
            else:
                report = morning_projection(home)
            print(json.dumps(report, indent=1, default=str))
        elif args.cmd == "run":
            if args.clear_stop:
                Layout(home).stop_file.unlink(missing_ok=True)
            began = time.monotonic()
            stopped = Layout(home).stop_file.exists()        # before anything can fail, and before anything starts

            def end_stopped() -> int:
                time.sleep(max(0.0, service.START_SECONDS + 0.5 - (time.monotonic() - began)))
                return 0
            try:
                builder = None
                if args.builder == "claude-code":
                    from greg.builders import ClaudeCodeBuilder
                    builder = ClaudeCodeBuilder()
                elif args.builder == "models":
                    builder = _model_builder
                code = Body(home, builder=builder).run(tick_seconds=args.tick_seconds, max_ticks=args.max_ticks)
                return end_stopped() if code == 0 and Layout(home).stop_file.exists() else code
            except Exception as exc:
                # A STOP that was there before the start holds whatever keeps the body from starting: a history that
                # does not verify, a missing key, a broken configuration, an absent builder. The loop reads the STOP
                # file only once all of that worked, so without this the process ends in error and its supervisor
                # starts it again. A body that was running when it failed was not stopped: that stays an error.
                if not stopped:
                    raise
                print(f"greg: stopped (STOP file). The runtime could not start either: {type(exc).__name__}: {exc}\n"
                      f"greg: to examine this body, copy {home} and run greg --home COPY black-start",
                      file=sys.stderr)
                return end_stopped()
        elif args.cmd == "service":
            target = service.install(Path(home), args.platform, remote=args.remote, builder=args.builder,
                                     target_dir=Path(args.target_dir) if args.target_dir else None)
            print(json.dumps({"written": str(target), "loaded": False,
                              "to_load": service.load_instructions(args.platform, target)}, indent=1))
        return 0
    except BodyError as exc:
        print(f"greg: {exc}", file=sys.stderr)
        return 2
