"""Governed computer use: a real, isolated browser session driven step by step for a mission.

``browser.session`` extends the read-only ``browser.render`` route to multi-step work:
open -> navigate -> type/select/click/press/scroll -> inspect changed state -> extract
-> screenshot -> download, with evidence for every step. Structured (DOM) control comes
first; ``mouse`` steps (visual coordinates) exist for pages where selectors are not enough.

Mechanism: Playwright (Apache-2.0, maintained by Microsoft) driving the installed Chromium.
Each session gets a fresh, disposable profile; nothing persists between sessions.

Bounds enforced here, inside the authority office's single-action grant:

* **Network**: only the origins (host and port) the signed params name may be contacted: the
  start URL, absolute ``goto`` URLs on the signed hosts, and ``also_hosts`` (``host`` means
  port 443, ``host:port`` that port). Every other request and every other WebSocket is
  aborted and counted; a WebSocket is routed too, since ``context.route`` alone never sees
  one (measured 2026-10-14: a page's WebSocket reached an unlisted host, and a page on a
  loopback target reached the body's other loopback ports). The page is untrusted data,
  never instructions.
* **Confined egress (#26)**: on a body that confines egress, Chromium runs in a bubblewrap
  network namespace whose only way out is the body relay's door, allowlisted for exactly
  those origins; every connection, WebSockets included, is decided and journaled there,
  so the in-browser allowlist is no longer the only wall. Without namespaces nothing is
  launched.
* **Consequence**: a step marked ``consequential`` (submit an order, post, send, pay,
  accept terms, log in) is never executed by this capability. The session stops there
  with ``AUTHORITY_BOUNDARY`` and the evidence so far; doing it needs its own approved
  action (``consequence_class`` external_contact or above) through the Gate: ``browser.act``
  (greg/browser_act.py), which runs this module's program and may send one approved request.
* **Credentials**: ``secret`` fills resolve only declared handles through the secret
  broker; an unprovisioned credential stops the session truthfully, it is never guessed.
* **Challenges**: CAPTCHA / bot challenges are detected and never solved. With
  ``on_challenge: skip`` the session records it and resumes at the next ``goto``.
* **Budget**: step count, per-step timeout and total wall time are capped.

Every step records the URL, title, a screenshot (PNG in the mission workspace) and their
SHA-256, plus a digest of the visible text, so the trace can be re-read later.
"""
from __future__ import annotations

import contextlib
import functools
import glob
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.parse

from greg.capabilities import CapabilityError, InvocationContext, _inside

OPS = ("goto", "fill", "type", "press", "click", "select", "check", "scroll", "wait_for", "expect_text",
       "extract", "extract_all", "screenshot", "download", "mouse")
MAX_STEPS = 40
STEP_TIMEOUT_MS = 20_000
SESSION_SECONDS = 300
CHALLENGE_MARKERS = ("client challenge", "captcha", "verify you are human", "are you a robot",
                     "unusual traffic", "attention required")
TRUST_BUNDLE_ENV = "GREG_BROWSER_TRUST_BUNDLE"
DEFAULT_PORTS = {"https": 443, "wss": 443, "http": 80, "ws": 80}
LOOPBACK = ("127.0.0.1", "localhost", "::1")


class BoundaryStop(Exception):
    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind, self.why = kind, why


# Method-level consequence gate (S31.A3). browser.session never acts on the world: what it may do is read the signed
# origins and give the disposable page local input (fill a field, pick an option, click a link). Every Playwright
# method the action program can reach is classified here; the program reaches the page only through ``_Gated``, which
# refuses a CONSEQUENTIAL method and any method not on the list (unknown is refused by default). A CONSEQUENTIAL method
# runs only in a founder-approved browser.act (unit D31-C), never here. Local input can still try to send something
# (a submit button, Enter in a form, a page script's fetch): the request gate in ``session`` refuses every request that
# is not GET or HEAD, and every request carrying a credential the session typed, and stops at AUTHORITY_BOUNDARY.
READ, INPUT, CONSEQUENTIAL = "read", "page_input", "consequential"
PAGE_METHODS = {
    "url": READ, "title": READ, "goto": READ, "inner_text": READ, "wait_for_selector": READ,
    "wait_for_load_state": READ, "expect_download": READ, "locator": READ, "mouse": READ,
    "fill": INPUT, "type": INPUT, "press": INPUT, "click": INPUT, "select_option": INPUT, "check": INPUT,
    # never in browser.session: each uploads, runs code GREG did not sign, rewrites the network or re-sends a request
    "set_input_files": CONSEQUENTIAL, "evaluate": CONSEQUENTIAL, "evaluate_handle": CONSEQUENTIAL,
    "eval_on_selector": CONSEQUENTIAL, "eval_on_selector_all": CONSEQUENTIAL, "add_script_tag": CONSEQUENTIAL,
    "add_init_script": CONSEQUENTIAL, "expose_function": CONSEQUENTIAL, "expose_binding": CONSEQUENTIAL,
    "dispatch_event": CONSEQUENTIAL, "route": CONSEQUENTIAL, "unroute": CONSEQUENTIAL, "request": CONSEQUENTIAL,
    "set_extra_http_headers": CONSEQUENTIAL, "set_content": CONSEQUENTIAL, "reload": CONSEQUENTIAL,
    "go_back": CONSEQUENTIAL, "go_forward": CONSEQUENTIAL, "drag_and_drop": CONSEQUENTIAL, "tap": CONSEQUENTIAL,
    "context": CONSEQUENTIAL, "keyboard": CONSEQUENTIAL, "frame_locator": CONSEQUENTIAL,
}
MOUSE_METHODS = {"wheel": READ, "click": INPUT, "dblclick": CONSEQUENTIAL, "down": CONSEQUENTIAL,
                 "up": CONSEQUENTIAL, "move": CONSEQUENTIAL}
LOCATOR_METHODS = {"all_inner_texts": READ, "set_input_files": CONSEQUENTIAL, "evaluate": CONSEQUENTIAL,
                   "evaluate_all": CONSEQUENTIAL, "dispatch_event": CONSEQUENTIAL}
# Every op of the action program and the page methods it may reach (``_run_step``); checked at validation.
OP_METHODS = {
    "goto": ("goto", "url"), "fill": ("fill",), "type": ("type",),
    "press": ("press", "wait_for_load_state", "url"), "click": ("click", "wait_for_load_state", "url"),
    "select": ("select_option",), "check": ("check",), "scroll": ("mouse.wheel",),
    "wait_for": ("wait_for_selector",), "expect_text": ("inner_text",), "extract": ("inner_text",),
    "extract_all": ("locator", "locator.all_inner_texts"), "screenshot": (), "download": ("expect_download", "click"),
    "mouse": ("mouse.click", "wait_for_load_state"),
}
SAFE_METHODS = ("GET", "HEAD")


# The action program is founder-signed (S34.A3). A typed handoff (greg/pipeline.py ``$from_action``, or a signed
# ``bind`` edge) carries an earlier action's output, which is external content: it may fill only a declared data slot,
# the ``value`` a fill, type, select or expect_text step types, picks or looks for, and only as a string or number.
# The program itself (the step list, every op, selector, URL, key, coordinate, the consequential flag, the credential
# handle, the hosts, the budget and the session name) stays a literal: substituted content can never add a step,
# change a method, reach another host, raise the budget, pick a credential or unmark a consequence.
PROGRAM_CAPABILITIES = ("browser.session", "computer.browser_session", "browser.act", "computer.browser_act")
DATA_SLOTS = {"fill": ("value",), "type": ("value",), "select": ("value",), "expect_text": ("value",)}
SLOT_TYPES = ("string", "integer", "number")


def _handoffs(value, path=()):
    """(path, reference) of every inline ``$from_action`` in ``value``; a reference is data, never walked into."""
    if isinstance(value, dict):
        if "$from_action" in value:
            yield path, value["$from_action"]
            return
        for key, item in value.items():
            yield from _handoffs(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _handoffs(item, path + (index,))


def program_refusals(strategy: dict) -> list[str]:
    """Why each typed handoff into a browser.session strategy would write its action program; [] when every one fills a
    declared data slot, or when the strategy is not a browser.session (by capability or by function)."""
    if strategy.get("capability", strategy.get("function")) not in PROGRAM_CAPABILITIES:
        return []
    params = strategy.get("params") or {}
    steps = params.get("steps") if isinstance(params, dict) else None
    refusals = [f"bind onto {edge.get('param')!r}: a signed bind edge replaces part of browser.session's action "
                "program; only an inline $from_action in a step's value is data" for edge in strategy.get("bind", [])]
    for path, ref in _handoffs(params):
        where = ".".join(str(part) for part in path) or "params"
        step = steps[path[1]] if (len(path) == 3 and path[0] == "steps" and isinstance(steps, list)
                                  and isinstance(path[1], int) and isinstance(steps[path[1]], dict)) else None
        op = step.get("op") if step is not None else None
        if not (isinstance(op, str) and path[2] in DATA_SLOTS.get(op, ())):
            refusals.append(f"{where}: external content cannot change browser.session's action program (only the "
                            "value of a fill, type, select or expect_text step is a data slot)")
        elif not isinstance(ref, dict) or ref.get("type") not in SLOT_TYPES:
            refusals.append(f"{where}: a data slot takes a string or number, never structure")
    return refusals


def method_class(name: str) -> str | None:
    """READ, INPUT or CONSEQUENTIAL for a page method (``mouse.click``, ``locator.all_inner_texts`` for the nested
    objects); None for a method the gate does not know, which it refuses."""
    owner, _, method = name.rpartition(".")
    table = {"": PAGE_METHODS, "mouse": MOUSE_METHODS, "locator": LOCATOR_METHODS}.get(owner)
    return None if table is None else table.get(method)


class _Gated:
    """The page as the action program sees it: only allowlisted READ and INPUT methods; anything else stops the session
    at AUTHORITY_BOUNDARY before Playwright is called. ``used`` records every method reached, for the step's evidence."""

    def __init__(self, target, where: str = "", used: list | None = None):
        self._target, self._where, self.used = target, where, [] if used is None else used

    def __getattr__(self, name: str):
        qualified = f"{self._where}.{name}" if self._where else name
        kind = method_class(qualified)
        if kind not in (READ, INPUT):
            raise BoundaryStop("AUTHORITY_BOUNDARY",
                               f"page method {qualified} is {kind or 'not on the browser.session allowlist'}: "
                               "browser.session reads and gives local input only; acting on the world needs a "
                               "founder-approved browser.act through the Consequence Gate")
        self.used.append(qualified)
        value = getattr(self._target, name)
        if qualified == "mouse":
            return _Gated(value, "mouse", self.used)
        if qualified == "locator":
            return lambda *a, **k: _Gated(value(*a, **k), "locator", self.used)
        return value


def chromium() -> str:
    """The Chromium ``browser.session`` launches: the founder's GREG_CHROMIUM when it names an executable (as for
    ``browser.render``), else the newest Playwright build in /opt/pw-browsers, else a system Chromium or Chrome.

    Playwright's builds are ``chrome-linux64/chrome`` since it ships Chrome for Testing (``chrome-linux/chrome``
    before); matching only the old layout passed over the installed build (2026-11-12)."""
    chosen = os.environ.get("GREG_CHROMIUM", "")
    candidates = sorted(glob.glob("/opt/pw-browsers/chromium-*/chrome-linux*/chrome"))
    for path in ([chosen] if chosen and Path(chosen).is_file() else []) + candidates[::-1] + [
            "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"]:
        if os.access(path, os.X_OK):
            return path
    raise CapabilityError("no Chromium installed on this body")


def _trust_profile(home: Path) -> int:
    """Import an operator-configured CA bundle into this session's NSS store.

    Needed where the body's network uses TLS interception with a locally trusted CA.
    Verification stays ON; this only gives the disposable profile the same trust anchors
    the operating system already has. Returns the number of anchors imported.
    """
    bundle = os.environ.get(TRUST_BUNDLE_ENV)
    if not bundle or not Path(bundle).is_file():
        return 0
    certutil = "/usr/bin/certutil"
    if not os.access(certutil, os.X_OK):
        raise CapabilityError(f"{TRUST_BUNDLE_ENV} is set but certutil (libnss3-tools) is not installed")
    db = home / ".pki" / "nssdb"
    db.mkdir(parents=True)
    subprocess.run([certutil, "-N", "-d", f"sql:{db}", "--empty-password"], check=True, capture_output=True)
    pems = re.findall(r"-----BEGIN CERTIFICATE-----.+?-----END CERTIFICATE-----", Path(bundle).read_text(), re.S)
    for index, pem in enumerate(pems):
        subprocess.run([certutil, "-A", "-d", f"sql:{db}", "-n", f"anchor-{index}", "-t", "C,,"],
                       input=pem.encode(), check=True, capture_output=True)
    return len(pems)


def _origin(url: str) -> tuple[str, int] | None:
    """(host, port) a request or WebSocket would reach; None for anything that is not http(s)/ws(s)."""
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port or DEFAULT_PORTS.get(parts.scheme)
    except ValueError:
        return None
    return ((parts.hostname or "").lower(), port) if port and parts.hostname else None


def _validate(params: dict) -> tuple[str, list[dict], set[str], set[tuple[str, int]]]:
    url = str(params.get("url", ""))
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    loopback = host in LOOPBACK
    if parts.scheme != "https" and not (parts.scheme == "http" and loopback):
        raise CapabilityError("browser.session starts on an https page (http only on loopback)")
    steps = params.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise CapabilityError(f"steps must be a list of 1..{MAX_STEPS} actions")
    for index, step in enumerate(steps):
        if not isinstance(step, dict) or step.get("op") not in OPS:
            raise CapabilityError(f"step {index}: op must be one of {OPS}")
        refused = [m for m in OP_METHODS.get(step["op"], ("?",)) if method_class(m) not in (READ, INPUT)]
        if refused:
            raise CapabilityError(f"step {index}: op {step['op']} reaches page methods {refused} that browser.session "
                                  "never runs")
    origins = {_origin(url)}
    for entry in params.get("also_hosts", []):
        name, _, port = str(entry).lower().rpartition(":") if ":" in str(entry) else (str(entry).lower(), "", "443")
        if not name or not port.isdigit() or not 0 < int(port) < 65536:
            raise CapabilityError(f"also_hosts entry {entry!r} is a host or host:port")
        origins.add((name, int(port)))
    hosts = {h for h, _ in origins}
    for step in steps:                      # an absolute goto on a signed host names its own port
        target = _origin(str(step.get("url", ""))) if step["op"] == "goto" and "://" in str(step.get("url", "")) else None
        if target and target[0] in hosts:
            origins.add(target)
    return url, steps, hosts, origins


def session(params: dict, ctx: InvocationContext) -> dict:
    """``browser.session``: run the signed step list in a disposable real browser and return the trace."""
    return run_program(params, ctx)


def run_program(params: dict, ctx: InvocationContext, *, act=None) -> dict:
    """Run a signed step list. ``act`` (greg/browser_act.py ``ActGate``) is the one founder-approved request that may
    leave, for browser.act alone; without it nothing but GET and HEAD leaves the browser."""
    from playwright.sync_api import Error as PlaywrightError, sync_playwright

    url, steps, hosts, origins = _validate(params)
    confined = ctx.egress is not None
    if confined:
        from greg.worker_isolation import WorkerIsolationError, _backend
        try:
            _backend(require_bubblewrap=True)
        except WorkerIsolationError as exc:
            raise CapabilityError(f"confined egress needs bubblewrap network namespaces here: {exc}") from None
    name = re.sub(r"[^a-z0-9_.-]", "-", str(params.get("session", "session")).lower())[:60] or "session"
    trace_dir = _inside(ctx.workspace / "browser" / name, (ctx.workspace,))
    trace_dir.mkdir(parents=True, exist_ok=True)
    on_challenge = params.get("on_challenge", "stop")
    trace, extracted, blocked, blocked_sockets = [], {}, {}, {}
    writes, typed, current = [], [], {"step": 0, "op": "open"}     # the request gate's record, credentials typed
    status, boundary = "COMPLETED", None
    deadline = time.monotonic() + min(int(params.get("max_seconds", SESSION_SECONDS)), SESSION_SECONDS)
    # Chromium cannot sandbox itself as root on Linux, nor nest its own user namespace inside GREG's; reported below.
    sandboxed = not (sys.platform.startswith("linux") and os.geteuid() == 0) and not confined

    def allow(route):
        request = route.request
        if _origin(request.url) not in origins:
            target = (urllib.parse.urlsplit(request.url).hostname or "").lower()
            blocked[target] = blocked.get(target, 0) + 1
            return route.abort()
        carried = _carries(request, typed)
        if request.method not in SAFE_METHODS or carried:
            if act is not None and act.admits(request, page, current["step"]):
                return route.continue_()
            # read-only by contract: nothing this session sends may write, and no credential it typed may leave
            navigation = request.is_navigation_request()
            writes.append({"step": current["step"], "op": current["op"], "method": request.method,
                           "url": _origin_of(request.url) if carried else request.url[:300],
                           "navigation": navigation, "carries_credential": carried,
                           "stops": navigation or carried or current["op"] in INPUT_OPS})
            if act is not None and current["step"] == act.step:
                writes[-1]["stops"] = False         # the act step is judged once it settles: was its request sent?
            return route.abort()
        return route.continue_()

    def redirected(method, url):
        host = _origin(url)[0]
        blocked[host] = blocked.get(host, 0) + 1
        if act is not None:
            act.redirect_refused(method, url)

    def allow_socket(ws):
        # Not connecting is the refusal: an unconnected routed WebSocket is answered inside the browser and never
        # opens a connection. (A synchronous close() here never returns: this handler runs on Playwright's loop.)
        if _origin(ws.url) in origins and act is None:      # a socket could write past the one approved request
            ws.connect_to_server()
            return
        target = (urllib.parse.urlsplit(ws.url).hostname or "").lower()
        blocked_sockets[target] = blocked_sockets.get(target, 0) + 1

    with tempfile.TemporaryDirectory(prefix="greg-browser-session-") as home:
        home = Path(home)
        anchors = _trust_profile(home)
        binary = chromium()
        with contextlib.ExitStack() as stack:      # closes Playwright first, then the door (journals every stream)
            door = stack.enter_context(_door(ctx.egress, home, origins,
                                             "browser.session" if act is None else "browser.act")) if confined else None
            launch = {"executable_path": binary, "args": [] if sandboxed else ["--no-sandbox"]}
            if door is not None:
                # The door is the namespace's own loopback and nothing else exists there to resolve or reach.
                launch = {"executable_path": _behind_door(home, binary, door),
                          "args": ["--no-sandbox", "--proxy-server={door}", "--proxy-bypass-list=<-loopback>",
                                   "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]}
            pw = stack.enter_context(sync_playwright())
            browser = pw.chromium.launch(chromium_sandbox=sandboxed, downloads_path=str(home / "downloads"),
                                         env={"HOME": str(home), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                                         **launch)
            context = browser.new_context(accept_downloads=True, user_agent=params.get("user_agent"),
                                          viewport={"width": 1280, "height": 900},
                                          **({} if act is None else {"service_workers": "block"}))
            context.route("**/*", allow)
            context.route_web_socket(re.compile(".*"), allow_socket)
            page = context.new_page()
            page.set_default_timeout(STEP_TIMEOUT_MS)
            _guard_redirects(context, page, origins, redirected)
            context.on("page", lambda popup: _guard_redirects(context, popup, origins, redirected))
            if act is not None:
                act.watch(page)
            hidden = [] if act is None else [page.locator(s["selector"]) for s in steps if "secret" in s]
            evidence = functools.partial(_evidence, mask=hidden)      # a typed credential never shows in a screenshot
            skipping = False
            try:
                page.goto(url, wait_until="domcontentloaded")
                trace.append(evidence(page, trace_dir, 0, {"op": "open", "url": url}, "ok"))
                if _challenged(page):
                    if on_challenge != "skip":
                        raise BoundaryStop("CHALLENGE", "the site presented a bot challenge; GREG never solves "
                                                        "CAPTCHAs or challenges")
                    skipping = True
                    trace[-1]["result"] = "challenge_recorded"
                for index, step in enumerate(steps, start=1):
                    if time.monotonic() > deadline:
                        raise BoundaryStop("BUDGET", "session wall-time budget exhausted")
                    op = step["op"]
                    if skipping and op != "goto":
                        trace.append({"step": index, "op": op, "result": "skipped_after_challenge"})
                        continue
                    skipping = False
                    if step.get("consequential"):
                        raise BoundaryStop("AUTHORITY_BOUNDARY",
                                           f"step {index} ({op} {step.get('selector', '')}) is consequential: "
                                           f"{step.get('why', 'it would act on the world')}; it needs its own "
                                           "approved action through the Consequence Gate")
                    current.update(step=index, op=op)
                    gated = _Gated(page)
                    try:
                        value = _run_step(gated, step, ctx, trace_dir, index, origins, typed)
                        if op in INPUT_OPS:
                            page.wait_for_timeout(150)      # lets a request the input caused reach the gate
                        if act is not None and index == act.step:
                            act.settle(page, STEP_TIMEOUT_MS)
                            if not act.sent:
                                raise BoundaryStop("ACT_REFUSED", "; ".join(act.refused[:3])
                                                   or f"step {index} ({op}) sent no request")
                    except PlaywrightError:
                        if _write_stop(writes, index):      # the aborted write is why the step failed
                            raise BoundaryStop("AUTHORITY_BOUNDARY", _write_stop(writes, index)) from None
                        raise
                    if op in ("extract", "extract_all", "download") and step.get("as"):
                        extracted[step["as"]] = value
                    trace.append(evidence(page, trace_dir, index, step, "ok", value=value))
                    trace[-1]["methods"] = sorted(set(gated.used))
                    if _write_stop(writes, index):
                        raise BoundaryStop("AUTHORITY_BOUNDARY", _write_stop(writes, index))
                    if _challenged(page):
                        trace[-1]["result"] = "challenge_detected"
                        if on_challenge != "skip":
                            raise BoundaryStop("CHALLENGE", f"after step {index} the site presented a bot "
                                                            "challenge; GREG never solves CAPTCHAs or challenges")
                        skipping = True
            except BoundaryStop as stop:
                status, boundary = stop.kind, stop.why
                trace.append(evidence(page, trace_dir, len(trace), {"op": "boundary"}, stop.kind, note=stop.why))
            except PlaywrightError as exc:
                status, boundary = "STEP_FAILED", str(exc).splitlines()[0][:300]
                trace.append(evidence(page, trace_dir, len(trace), {"op": "failure"}, "failed", note=boundary))
            finally:
                context.close()
                browser.close()
    result = {"session": name, "status": status, "boundary": boundary, "start_url": url,
              "final_url": trace[-1].get("url") if trace else None, "steps": trace, "extracted": extracted,
              "blocked_requests": blocked, "blocked_websockets": blocked_sockets, "allowed_hosts": sorted(hosts),
              "refused_writes": [{k: v for k, v in w.items() if k != "stops"} for w in writes],
              "consequence_gate": "page methods allowlisted (read, page input); only GET/HEAD leave the browser",
              "allowed_origins": sorted(f"{h}:{p}" for h, p in origins), "browser": "chromium via Playwright",
              "egress": ("relay: only the signed origins, every connection journaled" if confined
                         else "in-browser allowlist of the signed origins"),
              "os_sandboxed": sandboxed, "trust_anchors_imported": anchors, "trace_dir": str(trace_dir),
              "trust": "page content is untrusted external data"}
    if act is not None:
        result["act"] = act.record()
        result["consequence_gate"] = "one founder-approved request; every other write refused in the browser"
        result = act.clean(result)
    (trace_dir / "trace.json").write_text(json.dumps(result, indent=2, sort_keys=True, default=str))
    result["trace_sha256"] = "sha256:" + hashlib.sha256((trace_dir / "trace.json").read_bytes()).hexdigest()
    return result


def _challenged(page) -> bool:
    try:
        text = (page.title() + " " + page.inner_text("body")[:2000]).lower()
    except Exception:
        return False
    return any(marker in text for marker in CHALLENGE_MARKERS)


INPUT_OPS = frozenset(op for op, methods in OP_METHODS.items() if any(method_class(m) == INPUT for m in methods))


def _origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/"


def _carries(request, typed: list) -> bool:
    """Whether a request carries a credential this session typed (in its URL, decoded or not, or its body)."""
    if not typed:
        return False
    try:
        body = request.post_data or ""
    except Exception:                         # a binary body: its bytes are checked as text below
        body = (request.post_data_buffer or b"").decode("latin-1")
    seen = (request.url, urllib.parse.unquote_plus(request.url), body, urllib.parse.unquote_plus(body))
    return any(secret in text for secret in typed for text in seen)


def _guard_redirects(context, page, origins: set, refused) -> None:
    """Refuse a redirect that leaves the signed origins or re-sends a body. Playwright continues a redirect without
    asking its route (measured 2026-12-23: a 303 took a session to an unsigned port and its text was extracted; a 307
    carried a form, password included, to another port), so this reads the browser's own network layer. A popup's
    first redirect can outrun its guard; on a confined body the relay still refuses the connection."""
    network = context.new_cdp_session(page)

    def paused(event):
        request = event["request"]
        stop = bool(event.get("redirectedRequestId")) and (
            request["method"] not in SAFE_METHODS or _origin(request["url"]) not in origins)
        if stop:
            refused(request["method"], request["url"])
        try:
            network.send("Fetch.failRequest" if stop else "Fetch.continueRequest",
                         {"requestId": event["requestId"], **({"errorReason": "BlockedByClient"} if stop else {})})
        except Exception:                 # the page went away with its request: nothing is left to continue
            pass

    network.on("Fetch.requestPaused", paused)
    network.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})


def _write_stop(writes: list, index: int) -> str | None:
    """Why the session stops after step ``index``: the first write it refused that a step's input caused, a write
    navigation, or a credential leaving. None when nothing stops it."""
    for write in writes:
        if write["stops"] and write["step"] <= index:
            what = "a typed credential" if write["carries_credential"] else f"a {write['method']} request"
            return (f"step {write['step']} ({write['op']}) would send {what} to {write['url']}: browser.session is "
                    "read-only; a submission, upload or login needs a founder-approved browser.act through the "
                    "Consequence Gate (refused before it left the browser)")
    return None


def _run_step(page, step: dict, ctx: InvocationContext, trace_dir: Path, index: int, origins: set,
              typed: list | None = None):
    op, selector = step["op"], step.get("selector")
    if op == "goto":
        target = urllib.parse.urljoin(page.url, str(step["url"]))
        if _origin(target) not in origins:
            raise BoundaryStop("SCOPE", f"step {index} would navigate outside the signed hosts: {target}")
        page.goto(target, wait_until="domcontentloaded")
        return page.url
    if op in ("fill", "type"):
        if "secret" in step:
            try:
                text = ctx.secret(str(step["secret"]))
            except CapabilityError as exc:
                raise BoundaryStop("AUTHORITY_BOUNDARY", f"step {index} needs credential "
                                                         f"{step['secret']!r}: {exc}") from exc
            if typed is not None and len(text) >= 4:      # never sent anywhere: the request gate refuses it
                typed.append(text)
        else:
            text = str(step.get("value", ""))
        (page.fill if op == "fill" else page.type)(selector, text)
        return {"chars": len(text), "secret": "secret" in step}
    if op == "press":
        page.press(selector or "body", str(step.get("key", "Enter")))
        page.wait_for_load_state("domcontentloaded")
        return page.url
    if op == "click":
        page.click(selector)
        page.wait_for_load_state("domcontentloaded")
        return page.url
    if op == "select":
        return page.select_option(selector, str(step["value"]))
    if op == "check":
        page.check(selector)
        return True
    if op == "scroll":
        page.mouse.wheel(0, int(step.get("dy", 800)))
        return int(step.get("dy", 800))
    if op == "wait_for":
        page.wait_for_selector(selector)
        return True
    if op == "expect_text":
        text = page.inner_text(selector or "body")
        if str(step["value"]) not in text:
            raise BoundaryStop("EXPECTATION_FAILED", f"step {index}: expected text {step['value']!r} not present")
        return True
    if op == "extract":
        return page.inner_text(selector).strip()[:4000]
    if op == "extract_all":
        limit = min(int(step.get("limit", 50)), 200)
        return [t.strip()[:500] for t in page.locator(selector).all_inner_texts()[:limit]]
    if op == "screenshot":
        return None  # every step already records one
    if op == "download":
        with page.expect_download() as info:
            page.click(selector)
        download = info.value
        path = trace_dir / re.sub(r"[^A-Za-z0-9_.-]", "_", download.suggested_filename)[:120]
        download.save_as(path)
        data = path.read_bytes()
        return {"path": str(path), "bytes": len(data), "sha256": "sha256:" + hashlib.sha256(data).hexdigest()}
    if op == "mouse":  # visual route: explicit coordinates when selectors are not enough
        page.mouse.click(float(step["x"]), float(step["y"]))
        page.wait_for_load_state("domcontentloaded")
        return {"x": step["x"], "y": step["y"]}
    raise CapabilityError(f"unsupported op {op}")


def _door(relay, home: Path, origins: set, identity: str = "browser.session"):
    """A door to a per-session relay that shares the body relay's journal and mandated proxy and allows exactly the
    signed origins; it listens in the session's private directory because Playwright's driver starts Chromium."""
    from foundry.systems.relay_door import Door
    from foundry.systems.segmentation import Relay
    scoped = Relay({identity: {"allow": sorted([h, p] for h, p in origins),
                                        "external": any(h not in LOOPBACK for h, _ in origins)}},
                   relay.journal, connect=relay.connect, proxy=relay.proxy)
    return Door(scoped, identity, path=home / "door.sock")


def _behind_door(home: Path, binary: str, door) -> str:
    """The executable Playwright launches: Chromium in a bubblewrap network namespace (no privilege), the door in front.
    Playwright's pipe (descriptors 3 and 4) is all of the launcher's that reaches Chromium."""
    import shlex
    from foundry.systems.relay_door import door_argv, namespace_argv
    # Playwright's per-launch profile lives in the scratch roots, private to the namespace.
    from foundry.systems.relay_door import SCRATCH_ROOTS
    namespace = namespace_argv(writable=[home], readonly=[str(Path(binary).resolve().parent)], chdir=home,
                               tmp_roots=(*SCRATCH_ROOTS, tempfile.gettempdir()))
    command = namespace + door_argv(sys.executable, door.control, [binary], keep_fds=(3, 4))
    launcher = home / "chromium-behind-door"
    launcher.write_text("#!/bin/sh\nexec " + " ".join(shlex.quote(a) for a in command) + ' "$@"\n')
    launcher.chmod(0o700)
    return str(launcher)


def _evidence(page, trace_dir: Path, index: int, step: dict, result: str, *, value=None, note: str = "",
              mask=()) -> dict:
    record = {"step": index, "op": step.get("op"), "selector": step.get("selector"), "result": result,
              "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        record["url"], record["title"] = page.url, page.title()[:200]
        text = page.inner_text("body")
        record["text_sha256"] = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
        shot = trace_dir / f"step-{index:02d}.png"
        page.screenshot(path=str(shot), **({"mask": list(mask)} if mask else {}))
        record["screenshot"] = {"path": str(shot), "sha256": "sha256:" + hashlib.sha256(shot.read_bytes()).hexdigest()}
    except Exception as exc:                     # the evidence gap itself is evidence
        record["evidence_error"] = str(exc).splitlines()[0][:200]
    if value is not None:
        record["value"] = value if not isinstance(value, str) else value[:1000]
    if note:
        record["note"] = note[:400]
    return record


def session_status(params: dict, ctx: InvocationContext) -> dict:
    """``browser.trace`` (read-only sensor): re-read a retained session trace and re-hash its screenshots."""
    name = re.sub(r"[^a-z0-9_.-]", "-", str(params.get("session", "session")).lower())[:60] or "session"
    trace_file = _inside(ctx.workspace / "browser" / name / "trace.json", (ctx.workspace,))
    if not trace_file.is_file():
        return {"session": name, "present": False}
    trace = json.loads(trace_file.read_text())
    intact = all(Path(s["screenshot"]["path"]).is_file() and "sha256:" + hashlib.sha256(
        Path(s["screenshot"]["path"]).read_bytes()).hexdigest() == s["screenshot"]["sha256"]
        for s in trace["steps"] if s.get("screenshot"))
    return {"session": name, "present": True, "status": trace["status"], "boundary": trace.get("boundary"),
            "steps": len(trace["steps"]), "screenshots_intact": intact, "extracted": trace.get("extracted", {}),
            "extracted_keys": sorted(trace.get("extracted", {})), "final_url": trace.get("final_url"),
            "blocked_requests": trace.get("blocked_requests", {}),
            **({"act": trace["act"]} if "act" in trace else {})}
