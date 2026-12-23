"""``browser.act``: one founder-approved submission in a real browser, and nothing else (D31-C, directive S31.A4).

``browser.session`` never acts on the world. This is the capability that may log in, submit or post, and it is
``external_contact``: outside a signed standing mandate each use stops for the founder's decision on its exact scope,
and the Kernel's Consequence Gate dispatches it once.

The program is browser.session's own signed step list, with exactly one click or press marked ``act``:

    {"op": "click", "selector": "#buy",
     "act": {"kind": "submit", "method": "POST", "url": "https://shop.example/order",
             "fields": {"qty": "1", "password": {"secret": "web:shop.example/login"}},
             "page_fields": ["csrf"]}}

What the founder approves is what may leave: one request, of that method, to that exact URL, from the page's main
frame, while that step runs, whose body carries exactly ``fields`` with those values. The page may add a field only if
``page_fields`` names it (a CSRF token), and its name is reported. The page is untrusted: if it changed a price, added
a field or posts elsewhere, the request is refused inside the browser and nothing is sent. Every other write is
refused as in browser.session. A server's redirect may not re-send the body anywhere, and may not lead to an unsigned
origin (Playwright's own route never sees a redirect, so a second gate reads the browser's network layer).

A credential is a handle bound to its site by name, ``web:<host>/<name>`` (``greg secret set``). It is released only
when the approved act names it, only for that host, only inside the approved request's body, never in a URL, and its
value is removed from everything GREG records.

Outcome, as the Gate keeps it: nothing sent is a refusal; sent and answered below 400 is done, with the site's status
code; a 4xx answer is the site's refusal; sent with no answer, a 5xx or a refused redirect is UNCERTAIN and is never retried blindly. An
answer is not proof of the effect: the mission's own check reads that independently.
"""
from __future__ import annotations

from dataclasses import replace
import json
import re
import urllib.parse

from greg.capabilities import CapabilityError, InvocationContext

KINDS = ("login", "submit", "post")
METHODS = ("POST", "PUT", "PATCH", "DELETE")
ACT_OPS = ("click", "press")
ACT_KEYS = {"kind", "method", "url", "fields", "page_fields"}
HANDLE = re.compile(r"web:([a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?)/[a-z0-9][a-z0-9._-]{0,60}")
MIN_SECRET = 4                # a shorter value could not be told from ordinary text, so its escape would go unseen
WITHHELD = "[credential withheld]"


def acts(params) -> list[tuple[int, dict]]:
    """(step number, step) of every step marked ``act``; steps count from 1, as in the trace."""
    steps = params.get("steps") if isinstance(params, dict) else None
    return [(i, s) for i, s in enumerate(steps if isinstance(steps, list) else [], start=1)
            if isinstance(s, dict) and "act" in s]


def _secret_of(value) -> str | None:
    return value["secret"] if isinstance(value, dict) and set(value) == {"secret"} else None


def act_problem(params) -> str | None:
    """Why this scope cannot run as signed, or None. Read before anyone is asked to approve it."""
    from greg.computer import LOOPBACK, _origin, _validate
    if not isinstance(params, dict):
        return "params must be an object"
    try:
        _, _, _, origins = _validate(params)
    except CapabilityError as exc:
        return str(exc)
    marked = acts(params)
    if len(marked) != 1:
        return f"browser.act runs exactly one act; {len(marked)} steps are marked act"
    index, step = marked[0]
    act = step["act"]
    if step["op"] not in ACT_OPS or step.get("consequential"):
        return f"step {index}: the act is a click or a press, and is not also marked consequential"
    if not isinstance(act, dict) or set(act) - ACT_KEYS or not {"kind", "method", "url", "fields"} <= set(act):
        return f"step {index}: act names kind, method, url and fields (and page_fields), nothing else"
    if act["kind"] not in KINDS or act["method"] not in METHODS:
        return f"step {index}: act.kind is one of {KINDS} and act.method one of {METHODS} (a GET sends nothing)"
    url = str(act["url"])
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return f"step {index}: act.url is not a URL"
    if parts.scheme != "https" and not (parts.scheme == "http" and host in LOOPBACK):
        return f"step {index}: act.url is https (http only on loopback)"
    if parts.username or parts.password or parts.fragment:
        return f"step {index}: act.url carries no credentials and no fragment"
    if _origin(url) not in origins or host != (urllib.parse.urlsplit(str(params["url"])).hostname or "").lower():
        return f"step {index}: act.url must be on the signed target's own host"
    fields, page_fields = act["fields"], act.get("page_fields", [])
    if not isinstance(fields, dict) or not isinstance(page_fields, list) \
            or not all(isinstance(n, str) and n for n in [*fields, *page_fields]) or set(fields) & set(page_fields):
        return f"step {index}: fields maps names to values; page_fields lists other names the page fills itself"
    handles = set()
    for name, value in fields.items():
        handle = _secret_of(value)
        if handle is not None:
            named = HANDLE.fullmatch(str(handle))
            if not named or named[1] != host:
                return f"step {index}: field {name}: a credential here is a web:{host}/<name> handle"
            handles.add(str(handle))
        elif type(value) not in (str, int, float, bool):
            return f"step {index}: field {name}: a value is text, a number, true or false, or a credential handle"
    for i, other in enumerate(params["steps"], start=1):
        if "secret" in other and str(other["secret"]) not in handles:
            return f"step {i}: types a credential the act does not send: {other['secret']!r}"
    typed = {str(s["secret"]) for s in params["steps"][:index - 1] if "secret" in s}
    if handles - typed:
        return f"step {index}: no earlier step types {sorted(handles - typed)}"
    return None


def reach(params) -> dict:
    """What approving this scope sends, for the founder's ask. Credentials by handle only."""
    problem = act_problem(params)
    if problem is not None:
        return {"malformed": problem}
    act = acts(params)[0][1]["act"]
    return {"act": act["kind"], "sends": f"one {act['method']} to {act['url']}",
            "fields": {n: _secret_of(v) or v for n, v in act["fields"].items()},
            "page_may_add": list(act.get("page_fields", [])) or "nothing",
            "credentials": sorted({_secret_of(v) for v in act["fields"].values() if _secret_of(v)}) or "none"}


def _body(request) -> tuple[dict | None, str]:
    """(fields, kind) of a request's body: form pairs or a JSON object. None when it is neither or names one twice."""
    try:
        raw = request.post_data or ""
    except Exception:                     # not text
        return None, "binary"
    kind = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if kind == "application/json":
        def once(pairs):
            if len(dict(pairs)) != len(pairs):
                raise ValueError("a name appears twice")
            return dict(pairs)
        try:
            data = json.loads(raw, object_pairs_hook=once)
        except ValueError:
            return None, "json"
        return (data, "json") if isinstance(data, dict) else (None, "json")
    if kind == "application/x-www-form-urlencoded" or not raw:
        pairs = urllib.parse.parse_qsl(raw, keep_blank_values=True)
        return (dict(pairs) if len(dict(pairs)) == len(pairs) else None), "form"
    return None, kind or "unknown"


class ActGate:
    """The one opening in browser.session's request gate: it admits the approved request once, and says why not."""

    def __init__(self, params: dict, secrets: dict):
        self.step, step = acts(params)[0]
        self.act, self.secrets = step["act"], secrets
        self.sent = False
        self.request = self.answer = self.failed = None
        self.page_fields: list[str] = []
        self.refused: list[str] = []
        self.redirects_refused: list[str] = []

    @property
    def values(self) -> list[str]:
        return list(self.secrets.values())

    def mismatch(self, request, page) -> str | None:
        act = self.act
        if self.sent:
            return "the one approved request was already sent"
        if request.method != act["method"] or request.url != act["url"]:
            return (f"a {request.method} to {self.clean(request.url)[:200]} is not the approved {act['method']} to "
                    f"{act['url']}")
        try:
            main = request.frame == page.main_frame
        except Exception:                 # a worker's request has no frame
            main = False
        if not main:
            return "the request did not come from the page's main frame"
        fields, kind = _body(request)
        if fields is None:
            return f"its body ({kind}) is not a form or JSON object with each field named once"
        for name, value in act["fields"].items():
            want = self.secrets[value["secret"]] if _secret_of(value) else value
            if name not in fields:
                return f"field {name} is missing"
            same = fields[name] == want and type(fields[name]) is type(want) if kind == "json" and not _secret_of(value) \
                else fields[name] == (want if isinstance(want, str) else json.dumps(want))
            if not same:
                return f"field {name} is not the approved value"
        extra = sorted(set(fields) - set(act["fields"]))
        unnamed = [n for n in extra if n not in act.get("page_fields", [])]
        if unnamed:
            return f"the page added {unnamed}, which the approved act does not name"
        outside = json.dumps([fields[n] for n in extra], ensure_ascii=False) + "".join(request.headers.values())
        if any(s in outside for s in self.values):
            return "a credential sits outside its approved field"
        self.page_fields = extra
        return None

    def admits(self, request, page, step: int) -> bool:
        if step != self.step:
            return False
        why = self.mismatch(request, page)
        if why is not None:
            self.refused.append(why)
            return False
        self.sent, self.request = True, request
        return True

    def watch(self, page, context, origins: set) -> None:
        """Record the approved request's answer, and refuse a redirect that would re-send the body or leave the signed
        origins: Playwright continues a redirect without asking its route (measured 2026-12-23: a 307 carried a form,
        password included, to another port)."""
        from greg.computer import SAFE_METHODS, _origin

        def answered(response):
            if response.request == self.request:
                self.answer = response.status

        def failed(request):
            if request == self.request:
                self.failed = str(request.failure or "failed")[:200]

        page.on("response", answered)
        page.on("requestfailed", failed)
        network = context.new_cdp_session(page)

        def paused(event):
            request = event["request"]
            refuse = bool(event.get("redirectedRequestId")) and (
                request["method"] not in SAFE_METHODS or _origin(request["url"]) not in origins)
            if refuse:
                self.redirects_refused.append(f"{request['method']} {self.clean(request['url'])[:200]}")
            try:
                network.send("Fetch.failRequest" if refuse else "Fetch.continueRequest",
                             {"requestId": event["requestId"], **({"errorReason": "BlockedByClient"} if refuse else {})})
            except Exception:                 # the page went away with its request: nothing is left to continue
                pass

        network.on("Fetch.requestPaused", paused)
        network.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})

    def settle(self, page, timeout_ms: int) -> None:
        """Wait for the approved request to leave and be answered, at most ``timeout_ms``."""
        waited = 0
        while waited < timeout_ms and self.answer is None and self.failed is None:
            if not self.sent and waited >= 2_000:
                return
            page.wait_for_timeout(100)
            waited += 100

    def clean(self, value):
        """``value`` with every credential this act released removed, plain or URL-encoded, at any depth."""
        if isinstance(value, str):
            for secret in sorted(self.values, key=len, reverse=True):
                for form in {secret, urllib.parse.quote(secret), urllib.parse.quote_plus(secret),
                             json.dumps(secret)[1:-1]}:
                    value = value.replace(form, WITHHELD)
            return value
        if isinstance(value, dict):
            return {self.clean(k): self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        return value

    def record(self) -> dict:
        return {"kind": self.act["kind"], "method": self.act["method"], "url": self.act["url"],
                "fields": {n: _secret_of(v) or v for n, v in self.act["fields"].items()},
                "page_fields_added": self.page_fields, "sent": self.sent, "http_status": self.answer,
                "no_answer": self.failed, "refused": self.clean(self.refused)[:10],
                "redirects_refused": self.redirects_refused[:10],
                "effect": "the site's answer is not proof of the effect; the mission's own check reads it"}


def send_approved(params: dict, ctx: InvocationContext) -> dict:
    """``browser.act``: run the signed program and send its one approved request."""
    from greg import computer
    problem = act_problem(params)
    if problem is not None:
        raise CapabilityError(f"the signed browser.act scope cannot run: {problem}")
    handles = tuple(sorted({_secret_of(v) for v in acts(params)[0][1]["act"]["fields"].values() if _secret_of(v)}))
    secrets = {h: ctx.secrets.resolve(h, declared=handles) for h in handles}
    if any(len(v) < MIN_SECRET for v in secrets.values()):
        raise CapabilityError(f"a credential shorter than {MIN_SECRET} characters cannot be kept out of the record")
    gate = ActGate(params, secrets)
    # The approved scope is what declares these handles: the session's secret steps resolve them and no others.
    ctx = replace(ctx, manifest=replace(ctx.manifest, credentials=handles))
    try:
        out = computer.run_program(params, ctx, act=gate)
    except CapabilityError as exc:
        if gate.sent:                     # never a refusal once something left: the Gate must record it as unknown
            raise RuntimeError(gate.clean(f"the approved request was sent, then the session failed: {exc}")) from None
        raise CapabilityError(gate.clean(str(exc)), failure_class=exc.failure_class) from None
    where = f"trace {out['trace_dir']}/trace.json"
    if not gate.sent:
        why = "; ".join(gate.clean(gate.refused)[:3]) or out["boundary"] or "the act step sent no request"
        raise CapabilityError(f"nothing was sent ({out['status']}): {why} ({where})")
    if gate.answer is None or gate.answer >= 500:
        why = (f"the site redirected it to {gate.redirects_refused[0]}, which was refused" if gate.redirects_refused
               else gate.failed or (f"HTTP {gate.answer}" if gate.answer else "no answer"))
        raise RuntimeError(f"the approved request was sent and its outcome is unknown: {why} ({where})")
    if gate.answer >= 400:
        raise CapabilityError(f"the site refused the approved request: HTTP {gate.answer} ({where})")
    return out
