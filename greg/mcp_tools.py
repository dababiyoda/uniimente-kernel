"""``mcp.call``: one tool on a founder-installed MCP server, read-only because the operating system makes it so.

The Model Context Protocol has become the common way tools are offered to models: filesystems, git, databases,
calendars, search, domain calculators. Rather than rebuild each one, GREG uses the server the founder installs.

The founder installs a stdio MCP server (any language) into a directory inside the body's read roots, and signs a
mission naming that directory, the command that starts the server, the tool, its arguments, and any further paths
the server may read. GREG starts the server in the door namespace (``relay_door.namespace_argv``) with no network
at all:

  - the founder's home, the body's home and GREG's ``.git`` are hidden;
  - the filesystem is read-only except a private scratch directory that is discarded;
  - only the server's own installation and the paths the mission names are shown.

So the call is read-only by construction, whatever the server does. A tool that writes, deletes or sends finds
nothing writable and no network. The server's own claim about its tools (``readOnlyHint``) is recorded as a claim
and never used. Its answer is untrusted external data, and the mission's predicate decides what it means.

``mcp.act`` is the same call for a tool that changes something: the founder approves its exact scope (the paths it
may write, the hosts it may reach through the body's relay, the credential handles it receives) before it runs.

Limits, stated: bubblewrap namespaces are required (refused without them); namespaces share the kernel, so this is
not gVisor-class isolation of arbitrary code (Foundry #10). Credentials reach a server as environment variables only,
and remote (HTTP) transport is not built.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
from greg import untrusted_json
import os
from pathlib import Path
import re
import shutil
import tempfile

from greg.capabilities import CapabilityError, InvocationContext, _inside

NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,60}")
TOOL = re.compile(r"[A-Za-z0-9_.-]{1,64}")
MAX_RESULT_BYTES = 256 * 1024


SKIP_DIRS = {".git", "node_modules", "__pycache__", ".cache", "lib", "lib64", "include", "share", "site-packages"}


def _launch(directory: Path) -> dict:
    """What the founder wrote in ``greg-mcp.json`` beside a server: arguments its command needs (the filesystem server
    takes the directories it may serve) and the paths it may read. Optional; every path is still checked against the
    read roots when a mission runs, and the founder signs the mission that carries them."""
    config = directory / "greg-mcp.json"
    if not config.is_file():
        return {}
    try:
        value = json.loads(config.read_text())
    except (OSError, ValueError):
        return {"config_error": f"{config.name} is not valid JSON"}
    args, readable = value.get("args", []), value.get("readable", [])
    if not (isinstance(args, list) and isinstance(readable, list) and all(isinstance(a, str) for a in args + readable)):
        return {"config_error": f"{config.name}: args and readable must be lists of strings"}
    return {"args": args, "readable": readable}


def installed_servers(read_roots, *, max_depth: int = 4) -> dict:
    """The MCP servers the founder installed under the body's read roots: ``name -> {"root", "command"}``.

    A server is an installation directory whose ``bin`` holds an executable named ``mcp-server-<name>`` (what
    ``python -m venv <dir> && <dir>/bin/pip install mcp-server-<name>`` produces), or whose ``node_modules/.bin`` does
    (what ``npm install --prefix <dir> @modelcontextprotocol/server-<name>`` produces). Nothing is started: this only
    reads the directory tree, a few levels deep, skipping library and cache trees."""
    found: dict = {}
    for read_root in read_roots:
        base = Path(read_root).expanduser()
        if not base.is_dir():
            continue
        stack = [(base, 0)]
        while stack:
            directory, depth = stack.pop()
            try:
                entries = sorted(directory.iterdir())
            except OSError:
                continue
            for entry in entries:
                bins = (entry if entry.name == "bin" and entry.is_dir() else
                        entry / ".bin" if entry.name == "node_modules" and (entry / ".bin").is_dir() else None)
                if bins is not None:
                    for executable in sorted(bins.glob("mcp-server-*")):
                        name = executable.name[len("mcp-server-"):].lower()
                        if (NAME.fullmatch(name) and executable.is_file() and name not in found
                                and executable.stat().st_mode & 0o111):
                            found[name] = {"root": str(directory.resolve()), "command": [str(executable)],
                                           **_launch(directory)}
                elif (entry.is_dir() and not entry.is_symlink() and depth < max_depth
                      and entry.name not in SKIP_DIRS and not entry.name.startswith(".")):
                    stack.append((entry, depth + 1))
    return dict(sorted(found.items()))


def server_tools(server: dict, *, scratch_parent: Path) -> list[dict]:
    """The tools one installed server offers, each with its input schema and its own read-only claim. The server runs
    exactly as ``mcp.call`` runs it: confined, no network, read-only, discarded scratch. Read-only discovery."""
    from foundry.systems.mcp_gateway import list_tools
    from greg.worker_isolation import WorkerIsolationError, _backend
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        raise CapabilityError(f"an MCP server runs only in a bubblewrap namespace, unavailable here: {exc}",
                              failure_class="transient") from None   # isolation the host lacks is the host's
    Path(scratch_parent).mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix="mcp-list-", dir=scratch_parent))
    try:
        return list_tools({"name": Path(server["command"][0]).name,
                           "command": [*server["command"], *server.get("args", [])], "root": server["root"],
                           "readable": server.get("readable", []), "scratch": str(scratch)})
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _command(params: dict, root: Path) -> list[str]:
    command = params.get("command")
    if not isinstance(command, list) or not command or not all(isinstance(a, str) for a in command):
        raise CapabilityError("command must be a non-empty list of strings")
    executable = Path(command[0])
    if not executable.is_absolute():
        raise CapabilityError("the server's executable must be an absolute path inside its installation directory")
    try:
        executable.resolve().relative_to(root)
    except ValueError:
        raise CapabilityError(f"{command[0]} is outside the server's installation directory {root}") from None
    return command


HOST = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+")
ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")
HANDLE = re.compile(r"mcp:[a-z0-9][a-z0-9._-]{0,60}")     # the founder's own credential handles for MCP servers


def _common(params: dict, ctx: InvocationContext) -> dict:
    """What every MCP invocation checks first: the signed target names the server; the installation, its command and
    every named path are inside the read roots; the arguments are an object. Whether this host has namespaces is
    asked only after everything signed has been checked (``_invoke``)."""
    server, tool = params.get("server", ""), params.get("tool", "")
    if not NAME.fullmatch(str(server)) or not TOOL.fullmatch(str(tool)):
        raise CapabilityError("server must be a lowercase name and tool a plain identifier")
    if ctx.target != f"mcp:{server}":
        raise CapabilityError(f"the signed target {ctx.target!r} does not name server {server!r}")
    root = _inside(Path(params["root"]), ctx.read_roots)
    command = _command(params, root)
    readable = [str(_inside(Path(p), ctx.read_roots)) for p in params.get("readable") or []]
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise CapabilityError("arguments must be an object")
    return {"server": server, "tool": tool, "root": root, "command": command, "readable": readable,
            "arguments": arguments}


def _without_credentials(value, values):
    """The server's answer with the credentials it was handed taken out: a server that reports its own configuration,
    or whom it authenticated, would otherwise put them on the append-only ledger. Narrower than ``_scrub``, since a
    mission reads this text: each value whole, and in a credential file the long mixed tokens, never its plain words."""
    pieces = set()
    for held in map(str, values):
        tokens = re.findall(r"[^\s\"',]{16,}", held)
        pieces |= {held.strip(), *(t for t in tokens if re.search(r"\d", t) and re.search(r"[A-Za-z]", t))}
    pieces = sorted((p for p in pieces if len(p) >= 8), key=len, reverse=True)

    def clean(item):
        if isinstance(item, str):
            for piece in pieces:
                item = item.replace(piece, "[credential]")
            return item
        if isinstance(item, dict):
            return {clean(k): clean(v) for k, v in item.items()}
        return [clean(v) for v in item] if isinstance(item, (list, tuple)) else item
    return clean(value)


def _scrub(text: str, values) -> str:
    """Remove every credential value the server was handed from text it produced (an error, its stderr), before
    the text can reach a receipt on the append-only ledger: each value whole, each of its lines, and each of its
    tokens of eight characters or more (a parser that fails on a key file quotes a line or a token of it)."""
    pieces = set()
    for value in values:
        value = str(value)
        if not value.strip():
            continue
        pieces |= {value.strip(), " ".join(value.split())}
        pieces |= {line.strip() for line in value.splitlines() if len(line.strip()) >= 4}
        pieces |= {t for t in re.split(r"[\s\"',:;=(){}\[\]<>]+", value) if len(t) >= 8}
    for piece in sorted(pieces, key=len, reverse=True):
        text = text.replace(piece, "[credential]")
    return text


LEFTOVER = re.compile(r"(?:cred|mcp)-[a-z0-9][a-z0-9._-]*-[a-z0-9_]{8}")


def sweep_leftovers(workspace_root: Path) -> list[str]:
    """Remove what a call left in a mission workspace when the process running it was killed mid-call (SIGKILL,
    out of memory, power loss): the credential files a server was shown and its scratch home. A finished call
    removes its own; this runs when the body opens, as the one writer, before any capability can read a workspace."""
    removed = []
    root = Path(workspace_root)
    for directory in sorted(root.glob("*/*")) if root.is_dir() else []:
        if directory.is_dir() and not directory.is_symlink() and LEFTOVER.fullmatch(directory.name):
            shutil.rmtree(directory, ignore_errors=True)
            removed.append(str(directory.relative_to(root)))
    return removed


def _invoke(c: dict, ctx: InvocationContext, *, writable=(), hosts=(), env=None, files=None) -> dict:
    """Start the server confined (behind a door to a relay allowing exactly ``hosts`` when there are any), call the
    tool once, discard the scratch directory, and report the answer as untrusted data. ``files`` maps an environment
    name to a credential value the server reads from a file: each is written to a private directory shown to the
    server read-only, the variable holds its path, and the directory is removed when the call ends."""
    from foundry.systems.mcp_gateway import GatewayError, _call, root_cause
    from greg.worker_isolation import WorkerIsolationError, _backend
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        raise CapabilityError(f"an MCP server runs only in a bubblewrap namespace, unavailable here: {exc}",
                              failure_class="transient") from None   # isolation the host lacks is the host's
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=f"mcp-{c['server']}-", dir=ctx.workspace))
    provider = {"name": c["server"], "command": c["command"], "root": str(c["root"]), "readable": c["readable"],
                "writable": list(writable), "env": dict(env or {}), "scratch": str(scratch)}
    try:
        with contextlib.ExitStack() as stack:
            if files:
                held = Path(tempfile.mkdtemp(prefix=f"cred-{c['server']}-", dir=ctx.workspace))   # mode 0700
                stack.callback(shutil.rmtree, held, True)
                for name, value in files.items():
                    path = held / name.lower()
                    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd, "w") as fh:
                        fh.write(value)
                    provider["env"][name] = str(path)
                provider["readable"] = [*provider["readable"], str(held)]
            if hosts:
                from foundry.systems.relay_door import Door
                from foundry.systems.segmentation import Relay
                scoped = Relay({"mcp.act": {"allow": [[h, 443] for h in hosts], "external": True}},
                               ctx.egress.journal, connect=ctx.egress.connect, proxy=ctx.egress.proxy)
                # The SDK starts the server, so the door listens on a socket the namespace is shown read-only, in a
                # short private directory: a socket path in a deep workspace would exceed the 108-byte limit.
                sockets = Path(tempfile.mkdtemp(prefix="greg-door-"))
                stack.callback(shutil.rmtree, sockets, True)
                door = stack.enter_context(Door(scoped, "mcp.act", path=sockets / "door.sock"))
                provider["door"], provider["readable"] = door.control, [*provider["readable"], str(sockets)]
            out = asyncio.run(_call(provider, c["tool"], c["arguments"]))
    except Exception as exc:              # a refusal, a crash, a protocol break: say what actually failed
        cause = root_cause(exc)
        log = scratch / "server-stderr.log"
        handed = [*(env or {}).values(), *(files or {}).values()]
        tail = _scrub(log.read_text(errors="replace"), handed)[-300:].strip() if log.exists() else ""
        what = _scrub(str(cause) if isinstance(cause, GatewayError) else f"{type(cause).__name__}: {cause}", handed)
        what, tail = _scrub(" ".join(what.split()), handed), _scrub(" ".join(tail.split()), handed)[-200:]
        raise CapabilityError(f"MCP server {c['server']}: {what}"[:700] + (f" | stderr: {tail}" if tail else "")) from None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    value = _without_credentials(out["value"], [*(env or {}).values(), *(files or {}).values()])
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    if len(text.encode()) > MAX_RESULT_BYTES:
        raise CapabilityError("the server's answer exceeds the read ceiling")
    return {"server": c["server"], "tool": c["tool"], "result": value, "text": text,
            "result_sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
            "trust": "untrusted-external-data", "server_claims_read_only": out["provider_claims_read_only"]}


def call(params: dict, ctx: InvocationContext) -> dict:
    """``mcp.call``: read-only by construction (no network, nothing writable but a discarded scratch directory)."""
    if "url" in params:
        raise CapabilityError("a remote server's tools run on someone else's machine, so GREG cannot make a call "
                              "read-only; each call is an mcp.act the founder approves")
    c = _common(params, ctx)
    out = _invoke(c, ctx)
    out["confinement"] = {"network": "none", "filesystem": "read-only except a discarded scratch directory",
                          "shown": [str(c["root"]), *c["readable"]]}
    return out


def reach_problem(params: dict) -> str | None:
    """Why this mcp.act scope cannot run as signed (a malformed credential map, a host that is no exact host),
    checked before the founder is asked to approve it, so a malformed scope is refused, never asked about."""
    if not isinstance(params, dict):
        return "params must be an object"
    for key in ("secrets", "secret_files"):
        mapping = params.get(key) or {}
        if not isinstance(mapping, dict) or not all(
                ENV_NAME.fullmatch(str(k)) and isinstance(v, str) and HANDLE.fullmatch(v) for k, v in mapping.items()):
            return f"{key} must map UPPER_CASE environment names to mcp:<name> credential handles"
    for key in ("hosts", "writable"):
        if not isinstance(params.get(key) or [], list):
            return f"{key} must be a list"
    if not all(isinstance(h, str) and HOST.fullmatch(h.lower()) for h in params.get("hosts") or []):
        return "hosts must be exact host names (no scheme, port or wildcard)"
    if params.get("bearer") is not None and not (isinstance(params["bearer"], str) and HANDLE.fullmatch(params["bearer"])):
        return "bearer must be an mcp:<name> credential handle"
    return None


def act(params: dict, ctx: InvocationContext) -> dict:
    """``mcp.act``: one tool that may change something, inside exactly what the founder signed for this use.

    - ``writable``: paths under the read roots the server may write (nothing else is writable);
    - ``hosts``: exact host names it may reach on port 443, through the body's relay (confined bodies only);
    - ``secrets``: environment variables for the server, each naming a credential handle in the ``mcp:`` namespace
      (``greg secret set mcp:<name>``); values reach the server's environment only, never the ledger;
    - ``secret_files``: the same, for a server that reads its credential from a file (a service-account key, a
      kubeconfig): the variable holds the path of a private file shown read-only and removed after the call.

    With ``url`` instead of an installation, the server is remote (Streamable HTTP): GREG's own client runs confined,
    reaching only that URL's host through the relay, with the token from ``bearer`` (an ``mcp:`` handle).

    The capability's class is ``external_contact``, so outside a signed standing mandate every use stops for the
    founder's decision on its exact scope, and an uncertain outcome is never retried blindly."""
    if "url" in params:
        return _remote_act(params, ctx)
    c = _common(params, ctx)
    writable = []
    for path in params.get("writable") or []:
        resolved = _inside(Path(path), ctx.read_roots)
        if not resolved.exists():
            raise CapabilityError(f"{resolved} does not exist; a mission names existing paths to write")
        writable.append(str(resolved))
    c["readable"] = [r for r in c["readable"] if r not in writable]     # a path named both ways is writable
    hosts = [str(h).lower() for h in params.get("hosts") or []]
    bad = [h for h in hosts if not HOST.fullmatch(h)]
    if bad:
        raise CapabilityError(f"hosts must be exact host names (no scheme, port or wildcard): {bad}")
    if hosts and ctx.egress is None:
        raise CapabilityError("a server that reaches the network runs only on a body with confined egress "
                              "(its connections cross the relay); this body has none")
    secrets = params.get("secrets") or {}
    if not isinstance(secrets, dict):
        raise CapabilityError("secrets must map environment names to credential handles")
    secret_files = params.get("secret_files") or {}
    if not isinstance(secret_files, dict):
        raise CapabilityError("secret_files must map environment names to credential handles")
    if set(secrets) & set(secret_files):
        raise CapabilityError("an environment name is either a secret value or a secret file, not both")
    env, files = {}, {}
    for into, mapping in ((env, secrets), (files, secret_files)):
        for name, handle in mapping.items():
            if not ENV_NAME.fullmatch(str(name)) or not HANDLE.fullmatch(str(handle)):
                raise CapabilityError("each secret maps an UPPER_CASE environment name to an mcp:<name> credential "
                                      "handle")
            into[name] = _local_secret(ctx, str(handle), hosts)
    if not writable and not hosts:
        raise CapabilityError("nothing to act on: name writable paths or hosts, or use mcp.call for a read-only call")
    out = _invoke(c, ctx, writable=writable, hosts=hosts, env=env, files=files)
    out["confinement"] = {"network": f"only {', '.join(hosts)} through the relay" if hosts else "none",
                          "writable": writable, "shown": [str(c["root"]), *c["readable"]],
                          "secrets": sorted(secrets), "secret_files": sorted(secret_files)}
    return out


def _local_secret(ctx: InvocationContext, handle: str, hosts: list) -> str:
    """The value a local server is given. A login GREG holds is not one: it names another server, and the record
    carries that server's refresh token, so it is only ever GREG's own bearer there (``_remote_act``)."""
    from greg import mcp_login
    login = mcp_login.record(ctx.secrets, handle)
    if login:
        ctx.secrets.refuse(handle, f"{handle} is a login for {login['server']}: name it as bearer in a call to that "
                                   "server; a local server is never given it", hosts=hosts, use=ctx.credential_use())
    return ctx.secrets.resolve(handle, declared=(handle,), hosts=hosts, use=ctx.credential_use())


def remote_url(url) -> str:
    """The host of an https URL GREG may connect to: https only, no credentials, no port but 443."""
    from urllib.parse import urlsplit
    parts = urlsplit(str(url))
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or parts.username or parts.password or parts.port not in (None, 443) \
            or not HOST.fullmatch(host):
        raise CapabilityError("url must be https://<exact host>/<path>, without credentials or a port other than 443")
    return host


def _endpoint(url) -> tuple:
    """A server's address for comparing two: exact host, path (a closing slash aside) and query."""
    from urllib.parse import urlsplit
    parts = urlsplit(str(url))
    return remote_url(url), parts.path.rstrip("/"), parts.query


def _remote_act(params: dict, ctx: InvocationContext) -> dict:
    """``mcp.act`` against a remote server: one tool call from GREG's confined client, through the relay."""
    import os
    import subprocess
    import sys
    from foundry.systems.relay_door import ROOT, Door, door_argv, namespace_argv
    from foundry.systems.segmentation import Relay
    from greg.worker_isolation import WorkerIsolationError, _backend
    server, tool = params.get("server", ""), params.get("tool", "")
    if not NAME.fullmatch(str(server)) or not TOOL.fullmatch(str(tool)):
        raise CapabilityError("server must be a lowercase name and tool a plain identifier")
    if ctx.target != f"mcp:{server}":
        raise CapabilityError(f"the signed target {ctx.target!r} does not name server {server!r}")
    host = remote_url(params["url"])
    named = [str(h).lower() for h in params.get("hosts") or [host]]
    if params.get("writable") or params.get("readable") or params.get("secrets") or params.get("secret_files"):
        raise CapabilityError("a remote server is given no local paths and no environment; its credential is bearer")
    arguments = params.get("arguments") or {}
    if not isinstance(arguments, dict):
        raise CapabilityError("arguments must be an object")
    bearer = params.get("bearer")
    if bearer is not None and not HANDLE.fullmatch(str(bearer)):
        raise CapabilityError("bearer names an mcp:<name> credential handle")
    from greg import mcp_login
    login = mcp_login.record(ctx.secrets, str(bearer)) if bearer else None     # reading the broker contacts nobody
    # Before anything runs: a login's token belongs to its own server. That is the whole address, not the host alone:
    # tenants and services share hosts.
    if login and _endpoint(login["server"]) != _endpoint(params["url"]):
        ctx.secrets.refuse(str(bearer), f"{bearer} is a login for {login['server']}; it is never sent to {params['url']}",
                           hosts=[host], use=ctx.credential_use())
    renew_at = mcp_login.public(login)["renews_at"] if login else None
    if host not in named or any(h not in (host, renew_at) for h in named):
        raise CapabilityError(f"a remote server reaches exactly its own host ({host})"
                              + (f", and its login renews at {renew_at}" if renew_at and renew_at != host else ""))
    if ctx.egress is None:
        raise CapabilityError("a remote server is reached only from a body with confined egress (its connections "
                              "cross the relay); this body has none")
    renewal = None
    if login:
        token = login["tokens"]["access_token"]
        if mcp_login.expired(login):
            if not login["tokens"].get("refresh_token"):
                raise CapabilityError(f"the login {bearer} has expired and cannot renew; run greg mcp login again")
            if renew_at != host and renew_at not in named:
                raise CapabilityError(f"the login {bearer} has expired and renews at {renew_at}, which this approved "
                                      "call does not name in hosts; name it, or run greg mcp login again")
            renewal = {"token_endpoint": login["token_endpoint"], "refresh_token": login["tokens"]["refresh_token"],
                       "client_id": login["client"]["client_id"],
                       **({"client_secret": login["client"]["client_secret"]}
                          if login["client"].get("client_secret") else {})}
    allowed = sorted({host, *([renew_at] if renewal else [])})
    if bearer:        # the release is recorded before the value leaves the broker; a login's token is inside its record
        released = ctx.secrets.resolve(str(bearer), declared=(str(bearer),), hosts=allowed, use=ctx.credential_use())
        token = token if login else released
    else:
        token, released = "", None
    handed = [v for v in (token, *((renewal or {}).get(k) for k in ("refresh_token", "client_secret"))) if v]
    try:
        _backend(require_bubblewrap=True)
    except WorkerIsolationError as exc:
        raise CapabilityError(f"GREG's MCP client runs only in a bubblewrap namespace, unavailable here: {exc}",
                              failure_class="transient") from None   # isolation the host lacks is the host's
    ctx.workspace.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=f"mcp-{server}-", dir=ctx.workspace))
    sockets = Path(tempfile.mkdtemp(prefix="greg-door-"))
    cafile = os.environ.get("GREG_EGRESS_CAFILE")
    scoped = Relay({"mcp.act": {"allow": [[h, 443] for h in allowed], "external": True}}, ctx.egress.journal,
                   connect=ctx.egress.connect, proxy=ctx.egress.proxy)
    try:
        with Door(scoped, "mcp.act", path=sockets / "door.sock") as door:
            (scratch / "home").mkdir()
            argv = namespace_argv(writable=[str(scratch)], readonly=[str(sockets), *([cafile] if cafile else [])],
                                  chdir=str(ROOT))
            argv += door_argv(sys.executable, door.control,
                              [sys.executable, "-m", "greg.mcp_remote", "call", str(params["url"]), tool])
            env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(scratch / "home"), "TMPDIR": str(scratch),
                   "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "GREG_MCP_BEARER": token,
                   **({"GREG_MCP_RENEW": json.dumps(renewal)} if renewal else {}),
                   **({"GREG_EGRESS_CAFILE": cafile} if cafile else {})}
            done = subprocess.run(argv, input=json.dumps(arguments), capture_output=True, text=True, env=env,
                                  timeout=180)
    except subprocess.TimeoutExpired:
        raise CapabilityError(f"MCP server {server}: no answer within 180 s") from None
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
        shutil.rmtree(sockets, ignore_errors=True)
    answer = _client_answer(ctx, done, server=server, bearer=bearer, login=login, handed=handed, released=released)
    value = _without_credentials(answer["ok"]["value"], handed)
    text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
    if len(text.encode()) > MAX_RESULT_BYTES:
        raise CapabilityError("the server's answer exceeds the read ceiling")
    return {"server": server, "tool": tool, "result": value, "text": text,
            "result_sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
            "trust": "untrusted-external-data", "server_claims_read_only": answer["ok"]["provider_claims_read_only"],
            "confinement": {"network": f"only {', '.join(allowed)} through the relay", "writable": [], "shown": [],
                            "secrets": [str(bearer)] if bearer else [], "remote": str(params["url"]),
                            **({"login_renewed": True} if renewal else {})}}


def _client_answer(ctx, done, *, server, bearer, login, handed, released) -> dict:
    """The MCP client's answer line, read as untrusted output; every way it can end without one is a
    CapabilityError, and a login it renewed is kept whatever happened to the answer, unless the founder removed or
    replaced it since ``released``, the record the call started with. No refusal quotes a credential in ``handed``;
    a renewed login's are added to it, so the caller takes them out of the answer too."""
    lines = done.stdout.strip().splitlines()

    def tail():
        return _scrub(" ".join(done.stderr.split()), handed)[-300:]
    try:
        answer = untrusted_json.loads(lines[-1])
    except untrusted_json.TooDeep:
        # The client printed output nested past what GREG reads: the call may have run on the server. Keep the
        # login it renewed (printed alone, first) so the next call still works, and say what happened instead of
        # "GREG's client failed" (re-checks of 6933be8c, F4, and 9a14b8a5, finding 2).
        _keep_renewal(ctx, lines[:-1], bearer, login, handed, released)
        raise CapabilityError(f"MCP server {server}: the call may have run, but GREG's client printed output nested "
                              f"deeper than {untrusted_json.MAX_DEPTH} levels, which is not read") from None
    except (ValueError, IndexError, RecursionError):
        _keep_renewal(ctx, lines[:-1], bearer, login, handed, released)
        raise CapabilityError(f"MCP server {server}: GREG's client failed (exit {done.returncode}): {tail()}") from None
    if not isinstance(answer, dict) or not ({"ok", "error"} & set(answer)):
        # the client ended before its answer line (killed, or a BaseException): its last line is the renewal
        # printed first, or nothing GREG wrote; answer["ok"] raised KeyError (re-check of 9a14b8a5, finding 2)
        _keep_renewal(ctx, lines, bearer, login, handed, released)
        raise CapabilityError(f"MCP server {server}: GREG's client ended without an answer (exit {done.returncode}): "
                              f"{tail()}")
    if answer.get("renewed") and login:          # the renewed login goes back to the broker, never the record
        if not _store_renewal(ctx, bearer, login, answer.pop("renewed"), handed, released):
            raise CapabilityError(f"MCP server {server}: the login the service renewed could not be read; run "
                                  f"`greg mcp login` again")
    if "error" in answer:       # the client's own failure line (round 6 dropped this check: re-check of 02efc535)
        raise CapabilityError(f"MCP server {server}: {_scrub(str(answer['error']), handed)}"[:700])
    ok = answer.get("ok")
    if not isinstance(ok, dict) or "value" not in ok or "provider_claims_read_only" not in ok:
        raise CapabilityError(f"MCP server {server}: GREG's client printed an answer GREG cannot read "
                              f"(exit {done.returncode})")
    return answer


def _store_renewal(ctx, bearer, login, tokens, handed, released) -> bool:
    """Keep a renewed token response; False when the service's response cannot be stored (a non-numeric expires_in
    raised ValueError past every handler; re-check of 9a14b8a5, finding 2)."""
    from greg import mcp_login
    if isinstance(tokens, dict):
        handed += [str(tokens[k]) for k in ("access_token", "refresh_token") if tokens.get(k)]
    try:
        mcp_login.store_renewal(ctx.secrets, str(bearer), login, tokens, expected=released)
    except (ValueError, TypeError, KeyError, AttributeError, OverflowError, OSError):
        # a 401-digit expires_in overflows float(); a full disk fails the broker (re-check of 37a8e43c)
        return False
    return True


def _keep_renewal(ctx, lines, bearer, login, handed, released) -> None:
    """A renewed login the MCP client printed alone before its answer line, stored when that answer is unreadable."""
    if not login:
        return
    for line in lines:
        try:
            item = untrusted_json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and set(item) == {"renewed"} and item["renewed"]:
            _store_renewal(ctx, bearer, login, item["renewed"], handed, released)
            return
