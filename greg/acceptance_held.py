"""Held frozen tests: a pytest session that never runs the worker's bytes (acceptance I.G7, Angle B).

This file is GREG's trusted harness for the ordinary frozen acceptance command (``python -m pytest <targets>``). It
imports only the standard library (and pytest, in the parent), because ``greg.acceptance_oracle`` copies it into the
appraisal's work directory and runs it there, inside the confinement every acceptance run gets, where GREG's own
source tree is not readable. It has two roles:

``parent``: an ordinary pytest session over the frozen targets, in a snapshot of the base tree from which every
code file of the order's writable surface (``allowed_paths``) has been removed. The base helpers, the base
``conftest.py`` and runner configuration, and the frozen tests themselves are the founder's; nothing the worker wrote
executes here. An import of a module from the writable surface is served by a finder that returns a *held* module:
its attributes live in a child process. Values cross as exact builtin types (None, bool, int, float, str, bytes,
list, tuple, dict with str keys), and a list or dict the test passes stays one object: each side sees what the other
did to it at the next call. Anything else stays in the child as an opaque handle. A handle can be called,
indexed, iterated, measured, printed and have attributes read (each answered by the child as a value or another
handle), but it never decides a comparison, truthiness, hashing, ordering, membership or a type check: a test that
asks it to is reported UNCOVERED, never passed. Some questions Python never puts to the proxy (``type()``, ``id()``,
``is``, a ``match`` on shape): every base file the parent runs is compiled with those routed through this module, by
the object asked about and not by the name it was asked under, so an alias or a helper changes nothing. A name
imported from the code under test is pinned, in each child, to the object it names there. A trusted plugin records every collected item and its outcome and,
at the end, writes one results file with this run's nonce. Exit codes decide nothing.

``child``: one fresh process per test item (and one for collection). Before it imports anything of the patched
tree it confines itself with Landlock (``greg.isolation``, copied next to this file): it reads the runtime, the
patched view and this harness, and writes only its own scratch directory; with ABI >= 6 it cannot signal or reach
the parent's abstract sockets, and Landlock forbids it to trace the parent at any ABI. It cannot write the results
file, and if it dies, hangs or talks nonsense the item it served is INCOMPLETE, never passed.
"""
from __future__ import annotations

import ast
import base64
import builtins
import functools
import itertools
import json
import operator
import os
import re
import select as _select
import subprocess
import sys
import types
import weakref

MAX_LINE = 16 * 1024 * 1024
OP_TIMEOUT = 60.0
CODE_SUFFIXES = (".py", ".pyc", ".pyo", ".pyw", ".so", ".pyd")


# -- the data-only codec (both sides) --------------------------------------------------------------------------------

def _builtin_exceptions() -> dict:
    """The interpreter's own exception classes by name, found by walking BaseException's subclasses."""
    stack, found = [BaseException], {}
    while stack:
        kind = stack.pop()
        if kind.__module__ == "builtins":
            found[kind.__name__] = kind
        stack.extend(kind.__subclasses__())
    return found


def _exact(v) -> bool:
    t = type(v)
    if v is None or t in (bool, int, str, bytes):
        return True
    if t is float:
        return v == v and v not in (float("inf"), float("-inf"))
    return False


# -- the child ------------------------------------------------------------------------------------------------------

def _child(cfg: dict) -> None:
    rfd, wfd = cfg["rfd"], cfg["wfd"]

    def send(obj):
        data = (json.dumps(obj) + "\n").encode()
        while data:
            data = data[os.write(wfd, data):]

    # Confine before anything of the patched tree is importable.
    sys.path.insert(0, cfg["harness"])
    try:
        import _greg_isolation as iso
        status = iso.available()
        if not status.get("available"):
            raise RuntimeError(f"Landlock unavailable: {status}")
        grants = iso.worker_grants(cfg["scratch"])
        for path in (cfg["patched"], cfg["harness"]):
            grants[os.path.realpath(path)] = iso.READ_FILE | iso.READ_DIR
        iso.restrict(grants, scope=3 if int(status.get("abi") or 0) >= 6 else 0)
        confined = {"filesystem": "landlock", "abi": status.get("abi"), "scoped": int(status.get("abi") or 0) >= 6}
    except BaseException as exc:            # never run the worker's code unconfined
        send({"hello": True, "confined": None, "error": f"{type(exc).__name__}: {exc}"[:300]})
        os._exit(3)
    sys.path.remove(cfg["harness"])
    sys.modules.pop("_greg_isolation", None)
    os.chdir(cfg["patched"])
    sys.path.insert(0, cfg["patched"])
    log = os.open(os.path.join(cfg["scratch"], "child.log"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    null = os.open(os.devnull, os.O_RDONLY)
    os.dup2(null, 0)
    os.dup2(log, 1)
    os.dup2(log, 2)
    send({"hello": True, "confined": confined})

    import importlib
    table: dict[int, object] = {}
    shared: dict[int, list] = {}        # number -> [container the test passed, its content when last agreed]
    numbers: dict[int, int] = {}        # id of such a container -> its number

    def enc(v, depth=0):
        if depth > 50:
            raise RecursionError("value nested too deeply")
        t = type(v)
        if t in (list, dict) and id(v) in numbers:
            return ["o", numbers[id(v)]]
        if v is None:
            return ["n"]
        if t is bool:
            return ["b", v]
        if t is int:
            return ["i", str(v)]
        if t is float:
            return ["f", repr(v)] if _exact(v) else _ref(v)
        if t is str:
            return ["s", v]
        if t is bytes:
            return ["y", base64.b64encode(v).decode()]
        if t is list:
            return ["l", [enc(x, depth + 1) for x in v]]
        if t is tuple:
            return ["t", [enc(x, depth + 1) for x in v]]
        if t is dict and all(type(k) is str for k in v):
            return ["d", [[k, enc(x, depth + 1)] for k, x in v.items()]]
        if isinstance(v, type) and issubclass(v, BaseException):
            return ["x", _exc_class(v)]
        return _ref(v)

    def _ref(v):
        table[id(v)] = v
        return ["h", id(v), callable(v)]

    def content(v):
        """What a shared container holds, each shared container inside it by its number; None if it cannot cross."""
        try:
            if type(v) is list:
                return ["l", [enc(x, 1) for x in v]]
            return ["d", [[k, enc(x, 1)] for k, x in v.items()]] if all(type(k) is str for k in v) else None
        except RecursionError:
            return None

    def receive(changes):
        """The containers the test passes for the first time, or changed since: made, then filled in place."""
        for number, (kind, _items) in changes:
            if number not in shared:
                shared[number] = [[] if kind == "l" else {}, None]
                numbers[id(shared[number][0])] = number
        for number, (kind, items) in changes:
            box = shared[number][0]
            box.clear()
            if kind == "l":
                box.extend(dec(x) for x in items)
            else:
                box.update((k, dec(x)) for k, x in items)
        for number, _ in changes:
            shared[number][1] = content(shared[number][0])

    def changed():
        """The shared containers the code under test has altered since both sides last agreed on them."""
        out = []
        for number, entry in shared.items():
            now = content(entry[0])
            if now != entry[1] or now is None:
                entry[1] = now
                out.append([number, now])
        return out

    def _classpath(k):
        return f"{getattr(k, '__module__', '?')}.{getattr(k, '__qualname__', '?')}"

    def _exc_class(k):
        return {"path": _classpath(k), "mro": [_classpath(c) for c in k.__mro__],
                "builtin": _builtin_exceptions().get(k.__name__) is k}

    def dec(v):
        tag = v[0]
        if tag == "n":
            return None
        if tag in ("b", "s"):
            return v[1]
        if tag == "i":
            return int(v[1])
        if tag == "f":
            return float(v[1])
        if tag == "y":
            return base64.b64decode(v[1])
        if tag == "o":
            return shared[v[1]][0]
        if tag == "t":
            return tuple(dec(x) for x in v[1])
        if tag == "h":
            return table[v[1]]
        if tag == "p":
            return resolve(v[1])
        raise ValueError(f"unknown tag {tag!r}")

    def resolve(path):
        target = importlib.import_module(path[0])
        for name in path[1:]:
            target = getattr(target, name)
        return target

    ops = {
        "get": lambda t, r: getattr(t, r["name"]),
        "set": lambda t, r: setattr(t, r["name"], dec(r["value"])),
        "call": lambda t, r: t(*[dec(a) for a in r["args"]], **{k: dec(a) for k, a in r["kwargs"]}),
        "len": lambda t, r: len(t),
        "item": lambda t, r: t[dec(r["key"])],
        "iter": lambda t, r: [x for _, x in zip(range(100000), iter(t))],
        "str": lambda t, r: str(t),
        "repr": lambda t, r: repr(t),
        "format": lambda t, r: format(t, r["spec"]),
        "dir": lambda t, r: dir(t),
        "callable": lambda t, r: callable(t),
    }

    def pin(paths):
        """The object each imported name stands for in this process, or None where it cannot be resolved."""
        out = []
        for path in paths:
            try:
                out.append(_ref(resolve(path))[1])
            except BaseException:       # the use of the name reports it
                out.append(None)
        return out
    buf = b""
    while True:
        while b"\n" not in buf:
            chunk = os.read(rfd, 1 << 16)
            if not chunk:
                os._exit(0)
            buf += chunk
        line, buf = buf.split(b"\n", 1)
        req = json.loads(line)
        if req["op"] == "pin":
            send({"id": req["id"], "value": enc(pin(req["paths"]))})
            continue
        try:
            receive(req["shared"])
            target = dec(req["target"])
            value = ops[req["op"]](target, req)
            reply = {"id": req["id"], "value": enc(value)}
        except BaseException as exc:
            kind = type(exc)
            reply = {"id": req["id"], "raised": {**_exc_class(kind), "name": kind.__name__,
                                                  "message": str(exc)[:500]}}
        send({**reply, "changed": changed()})


# -- the parent -----------------------------------------------------------------------------------------------------

class Uncovered(BaseException):
    """A test asked a held object to decide something only the code under test could answer. Recorded, never passed."""


class ChannelLost(BaseException):
    """The child serving this item died, hung, refused confinement or broke the protocol. The item is INCOMPLETE."""


class HeldRemoteError(Exception):
    """Base of stand-ins for exception classes defined in the code under test."""


class _State:
    current = None      # the item record being run, or None during collection
    session = {"uncovered": [], "incomplete": [], "children": [], "unless_failed": []}


STATE = _State()


def _flag(kind: str, why: str) -> None:
    rec = STATE.current if STATE.current is not None else STATE.session
    rec[kind].append(why[:200])


def _mutable(value, depth=0) -> bool:
    if type(value) in (list, dict):
        return True
    return type(value) is tuple and depth < 50 and any(_mutable(x, depth + 1) for x in value)


class Channel:
    """One child per generation (collection, then each test item)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.proc = None
        self.generation = 0
        self.next_id = 0
        self.buf = b""
        self.stand_ins: dict[str, type] = {}
        # One proxy per child object, so ``is`` between two proxies of one object holds. ``names`` are the module
        # paths the parent read a proxy by; each child pins them to the objects they name there.
        self.proxies: dict[tuple, "Held"] = {}
        self.names: weakref.WeakValueDictionary = weakref.WeakValueDictionary()
        # Containers decoded from the child, kept alive so an id stays theirs: each is a copy, so it has no identity.
        self.copies: dict[int, tuple] = {}
        # Containers read from the code under test: the parent holds a copy, so a change the test makes to one
        # never reaches the child. Each is kept with its wire form and checked when its item ends.
        self.watched: list[tuple] = []
        # Lists and dicts the test handed to the code under test. Each is one object on both sides: what the test did to
        # it is sent before every request, what the code under test did is applied to it before the answer is used.
        self.shared: list[list] = []        # [container, its content when last agreed]
        self.numbers: dict[int, int] = {}

    def new_generation(self):
        self.close()
        self.generation += 1
        self.shared, self.numbers = [], {}
        self.proxies = {k: v for k, v in self.proxies.items() if k[0] == 0}
        self.copies = {k: v for k, v in self.copies.items() if v[0] == 0}
        self.watched = [w for w in self.watched if w[0] == 0]      # those read during collection stay watched

    def proxy(self, handle: int) -> "Held":
        key = (self.generation, handle)
        if key not in self.proxies:
            self.proxies[key] = Held(self, key)
        return self.proxies[key]

    def attribute(self, target, path, name):
        """Read an attribute; ``path`` is the holder's module path, if it has one, and then names the result."""
        value = self.request("get", target, name=name)
        if type(value) is Held and path is not None:
            path = (*path, name)
            # Once rebound, a name still stands for the object first read by it; the new one has no name.
            if self.names.setdefault(path, value) is value:
                object.__setattr__(value, "_path", path)
        return value

    def _pin(self):
        """Give every name imported before this child started the object it stands for in this child."""
        held = [(path, value) for path, value in self.names.items()
                if object.__getattribute__(value, "_where")[0] != self.generation]
        if not held:
            return
        handles = self.request("pin", None, paths=[list(path) for path, _ in held])
        if type(handles) is not list or len(handles) != len(held):
            self._lost("the child did not pin the imported names")
        for (_path, value), handle in zip(held, handles):
            if type(handle) is not int:
                continue
            key = (self.generation, handle)
            if self.proxies.get(key, value) is not value:
                _flag("uncovered", "two imported names stand for one object in one process and two in another")
            self.proxies[key] = value
            object.__setattr__(value, "_where", key)

    def check_watched(self) -> None:
        """Flag the item when the test changed a container it read from the code under test."""
        for _generation, value, wire in self.watched:
            if self._wire(value) != wire:
                _flag("unless_failed", "the test changed a container read from the code under test; "
                                       "the change never reaches the code under test")
                return

    def _wire(self, v, depth=0):
        """The parent-side counterpart of the child's encoding, for comparison only (it never flags)."""
        t = type(v)
        if depth > 50:
            return ["?", "deep"]
        if v is None or t in (bool, int, str):
            return self.enc(v)
        if t is float:
            return ["f", repr(v)] if _exact(v) else ["?", "float"]
        if t is bytes:
            return self.enc(v)
        if t in (list, tuple):
            return ["l" if t is list else "t", [self._wire(x, depth + 1) for x in v]]
        if t is dict:
            return ["d", [[k if type(k) is str else ["?", id(k)], self._wire(x, depth + 1)] for k, x in v.items()]]
        if t is Held:
            return ["h", id(v)]
        if isinstance(v, type) and issubclass(v, BaseException):
            for path, cls in self.stand_ins.items():
                if cls is v:
                    return ["x", path]
            return ["x", f"{getattr(v, '__module__', '?')}.{getattr(v, '__qualname__', '?')}"]
        return ["?", id(v)]

    # containers the test passed

    def _content(self, box):
        """The content of a shared container for comparison: what it holds, not what crosses (it never flags)."""
        def mark(x, depth=0):
            if type(x) in (list, dict) and id(x) in self.numbers:
                return ["o", self.numbers[id(x)]]
            if type(x) is tuple and depth < 50:
                return ["t", [mark(i, depth + 1) for i in x]]
            return self._wire(x)
        if type(box) is list:
            return [mark(x) for x in box]
        return [[k if type(k) is str else ["?", id(k)], mark(x)] for k, x in box.items()]

    def _share(self, box):
        """The number of a list or dict the test passes; ``_unsent`` sends its content with the request."""
        if id(box) not in self.numbers:
            self.numbers[id(box)] = len(self.shared)
            self.shared.append([box, None])
        return ["o", self.numbers[id(box)]]

    def _unsent(self) -> list:
        """The shared containers the child has not seen, or that the test changed since. Encoding one can share more."""
        out, at = [], 0
        while at < len(self.shared):
            box, agreed = self.shared[at]
            if agreed is None or self._content(box) != agreed:
                if type(box) is dict and not all(type(k) is str for k in box):
                    _flag("uncovered", "a dict whose keys are not all str cannot cross into the code under test")
                    raise Uncovered("a dict whose keys are not all str cannot be handed to the code under test")
                items = [self.enc(x) for x in box] if type(box) is list else [[k, self.enc(x)] for k, x in box.items()]
                out.append([at, ["l" if type(box) is list else "d", items]])
                self.shared[at][1] = self._content(box)
            at += 1
        return out

    def _apply(self, changes) -> None:
        """What the code under test did to containers the test passed, done to the test's own objects."""
        for number, content in changes:
            box = self.shared[number][0]
            if content is None:
                _flag("uncovered", "the code under test put something in an argument that cannot cross to the test")
                continue
            kind, items = content
            if kind != ("l" if type(box) is list else "d"):
                raise ValueError("an argument changed its type")
            if kind == "l":
                box[:] = [self._dec(x) for x in items]
            else:
                new = {str(k): self._dec(x) for k, x in items}
                box.clear()
                box.update(new)
        for number, _ in changes:
            self.shared[number][1] = self._content(self.shared[number][0])

    def close(self):
        if self.proc is not None:
            for fd in (self.wfd, self.rfd):
                try:
                    os.close(fd)
                except OSError:
                    pass
            try:
                os.killpg(self.proc.pid, 9)         # the child and anything it started
            except OSError:
                pass
            try:
                self.proc.kill()
                self.proc.wait(timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
            self.proc = None

    def _lost(self, why):
        self.close()
        _flag("incomplete", why)
        raise ChannelLost(why)

    def _start(self):
        req_r, req_w = os.pipe()
        resp_r, resp_w = os.pipe()
        scratch = os.path.join(self.cfg["scratch_root"], f"g{self.generation}")
        os.makedirs(scratch, exist_ok=True)
        child_cfg = {"rfd": req_r, "wfd": resp_w, "patched": self.cfg["patched"], "harness": self.cfg["harness"],
                     "scratch": scratch}
        env = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": scratch, "TMPDIR": scratch,
               "PYTHONDONTWRITEBYTECODE": "1"}
        try:
            self.proc = subprocess.Popen(
                [sys.executable, "-I", os.path.join(self.cfg["harness"], "_greg_acceptance_held.py"), "child",
                 json.dumps(child_cfg)], pass_fds=(req_r, resp_w), stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=self.cfg["patched"], env=env,
                close_fds=True, start_new_session=True)
        finally:
            os.close(req_r)
            os.close(resp_w)
        self.wfd, self.rfd, self.buf = req_w, resp_r, b""
        self.shared = [[box, None] for box, _ in self.shared]       # a new child has seen none of them
        hello = self._read()
        STATE.session["children"].append(hello.get("confined"))
        if not hello.get("hello") or not hello.get("confined"):
            self._lost(f"the child refused to run unconfined: {hello.get('error')}")

    def _read(self):
        import time
        deadline = time.monotonic() + OP_TIMEOUT
        while b"\n" not in self.buf:
            left = deadline - time.monotonic()
            if left <= 0:
                self._lost("the child did not answer in time")
            ready, _, _ = _select.select([self.rfd], [], [], left)
            if not ready:
                continue
            chunk = os.read(self.rfd, 1 << 16)
            if not chunk:
                self._lost("the child ended without answering")
            self.buf += chunk
            if len(self.buf) > MAX_LINE:
                self._lost("the child's answer exceeds the size limit")
        line, self.buf = self.buf.split(b"\n", 1)
        try:
            msg = json.loads(line)
        except ValueError:
            self._lost("the child's answer is not JSON")
        if not isinstance(msg, dict):
            self._lost("the child's answer is not an object")
        return msg

    def request(self, op: str, target, **fields):
        if self.proc is None:
            self._start()
            self._pin()
        self.next_id += 1
        req = {"id": self.next_id, "op": op, "target": target, **fields,
               "shared": [] if op == "pin" else self._unsent()}
        data = (json.dumps(req) + "\n").encode()
        try:
            while data:
                data = data[os.write(self.wfd, data):]
        except OSError:
            self._lost("the child stopped reading")
        reply = self._read()
        if reply.get("id") != self.next_id:
            self._lost("the child answered another request")
        try:
            self._apply(reply.get("changed") or [])
        except (ValueError, TypeError, KeyError, IndexError):
            self._lost("the child's report of a changed argument is malformed")
        if "raised" in reply:
            raise self._exception(reply["raised"])
        if "value" not in reply:
            self._lost("the child's answer has no value")
        try:
            value = self._dec(reply["value"])
        except (ValueError, TypeError, KeyError, IndexError):
            self._lost("the child's value is malformed")
        if op in ("get", "item") and _mutable(value) and id(value) not in self.numbers:
            self.watched.append((self.generation, value, self._wire(value)))
        return value

    # values

    def _dec(self, v):
        value = self._decode(v)
        if type(value) in (list, tuple, dict) and v[0] != "o":
            self.copies[id(value)] = (self.generation, value)
        return value

    def _decode(self, v):
        tag = v[0]
        if tag == "n":
            return None
        if tag == "b" and type(v[1]) is bool:
            return v[1]
        if tag == "i" and type(v[1]) is str:
            return int(v[1])
        if tag == "f" and type(v[1]) is str:
            value = float(v[1])
            if not _exact(value):
                raise ValueError("float")
            return value
        if tag == "s" and type(v[1]) is str:
            return v[1]
        if tag == "y" and type(v[1]) is str:
            return base64.b64decode(v[1], validate=True)
        if tag == "l":
            return [self._dec(x) for x in v[1]]
        if tag == "t":
            return tuple(self._dec(x) for x in v[1])
        if tag == "d":
            out = {}
            for k, x in v[1]:
                if type(k) is not str:
                    raise TypeError("key")
                out[k] = self._dec(x)
            return out
        if tag == "o" and type(v[1]) is int and v[1] >= 0:
            return self.shared[v[1]][0]
        if tag == "h" and type(v[1]) is int:
            return self.proxy(v[1])
        if tag == "x":
            return self._stand_in(v[1])
        raise ValueError(f"tag {tag!r}")

    def enc(self, v):
        t = type(v)
        if v is None:
            return ["n"]
        if t is bool:
            return ["b", v]
        if t is int:
            return ["i", str(v)]
        if t is float and _exact(v):
            return ["f", repr(v)]
        if t is str:
            return ["s", v]
        if t is bytes:
            return ["y", base64.b64encode(v).decode()]
        if t in (list, dict):
            return self._share(v)
        if t is tuple:
            return ["t", [self.enc(x) for x in v]]
        if t is Held:
            return Held._target(v)
        _flag("uncovered", f"a {t.__name__} from the test cannot cross into the code under test")
        raise Uncovered(f"a {t.__name__} cannot be handed to the code under test")

    # exceptions

    def _stand_in(self, info) -> type:
        """A parent-side class for an exception class of the code under test, so isinstance is decided here."""
        path, mro = str(info.get("path")), [str(p) for p in info.get("mro") or []]
        known = _local_class(path)
        if known is not None:
            return known
        if path in self.stand_ins:
            return self.stand_ins[path]
        base = HeldRemoteError
        for parent in mro[1:]:
            local = _local_class(parent)
            if local is not None and issubclass(local, Exception):
                base = local if local is not Exception else HeldRemoteError
                break
            if parent in self.stand_ins:
                base = self.stand_ins[parent]
                break
        module, _, name = path.rpartition(".")
        cls = type(name or "HeldError", (base,), {"__module__": module or "held", "__held_path__": path})
        if not issubclass(cls, HeldRemoteError):
            cls = type(name or "HeldError", (base, HeldRemoteError), {"__module__": module or "held",
                                                                       "__held_path__": path})
        self.stand_ins[path] = cls
        return cls

    def _exception(self, info) -> BaseException:
        exc = self._raised(info)
        exc.__held_remote__ = True      # raised by the code under test, not by the parent over a proxy
        return exc

    def _raised(self, info) -> BaseException:
        name, message = str(info.get("name")), str(info.get("message", ""))[:500]
        if info.get("builtin"):
            kind = _builtin_exceptions().get(name)
            if kind is not None and issubclass(kind, Exception):
                exc = kind.__new__(kind)
                exc.args = (message,)
                return exc
            # SystemExit, KeyboardInterrupt, GeneratorExit from the child must not end this session.
            return HeldRemoteError(f"{name}: {message}")
        cls = self._stand_in(info)
        exc = cls.__new__(cls)
        exc.args = (message,)
        return exc


def _local_class(path: str):
    """A builtin exception class, or one defined in a base (unheld) module already imported here, by dotted path."""
    module, _, name = path.rpartition(".")
    if module == "builtins":
        return _builtin_exceptions().get(name)
    mod = sys.modules.get(module)
    if mod is None or getattr(mod, "__held__", False):
        return None
    kind = getattr(mod, name, None)
    return kind if isinstance(kind, type) and issubclass(kind, BaseException) else None


CHANNEL: Channel | None = None
_DECIDING = ("__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__", "__hash__", "__bool__", "__contains__",
             "__instancecheck__", "__subclasscheck__", "__index__", "__int__", "__float__", "__complex__",
             "__add__", "__radd__", "__sub__", "__rsub__", "__mul__", "__rmul__", "__truediv__", "__rtruediv__",
             "__floordiv__", "__rfloordiv__", "__mod__", "__rmod__", "__pow__", "__rpow__", "__neg__", "__pos__",
             "__abs__", "__invert__", "__and__", "__rand__", "__or__", "__ror__", "__xor__", "__rxor__",
             "__lshift__", "__rlshift__", "__rshift__", "__rrshift__", "__matmul__", "__rmatmul__", "__enter__",
             "__exit__", "__await__", "__aiter__", "__anext__", "__next__", "__reversed__", "__round__",
             "__trunc__", "__floor__", "__ceil__", "__delitem__", "__setitem__", "__delattr__", "__fspath__",
             "__copy__", "__deepcopy__", "__reduce_ex__", "__reduce__")
# Module attributes the import system looks for on every held module.
_IMPORTING = frozenset({"__path__", "__spec__", "__file__", "__loader__", "__package__", "__cached__", "__held__",
                        "__warningregistry__"})
# Plain descriptions the child answers; every other double-underscore attribute of the proxy is Python's own.
_DESCRIBING = frozenset({"__name__", "__qualname__", "__doc__", "__module__"})


def _undecidable(op):
    def method(self, *args, **kwargs):
        _flag("uncovered", f"a held object was asked {op}")
        raise Uncovered(f"a held object cannot decide {op} for the test")
    method.__name__ = op
    return method


class Held:
    """An object that lives in the child: ``_where`` is (generation, handle), ``_path`` its module path if it was read
    by name, which is how it is found again in a later child."""

    __slots__ = ("_channel", "_where", "_path", "__weakref__")

    def __init__(self, channel, where):
        object.__setattr__(self, "_channel", channel)
        object.__setattr__(self, "_where", where)
        object.__setattr__(self, "_path", None)

    def _target(self):
        channel = object.__getattribute__(self, "_channel")
        path = object.__getattribute__(self, "_path")
        if channel.proc is None and path is not None:
            channel.request("pin", None, paths=[])      # start the child, which pins this name
        where = object.__getattribute__(self, "_where")
        if where[0] == channel.generation:
            return ["h", where[1]]
        if path is not None:
            return ["p", list(path)]
        _flag("uncovered", "a held object from an earlier item or from collection was used")
        raise Uncovered("a held object outlived the child that made it")

    def _ask(self, op, **fields):
        channel = object.__getattribute__(self, "_channel")
        return channel.request(op, Held._target(self), **fields)

    def __getattribute__(self, name):
        if name.startswith("__") and name.endswith("__") and name != "__class__" and _asked_by_test():
            if name in _DESCRIBING:
                return Held._ask(self, "get", name=name)
            _undecided(f"whether it has {name}")
        return object.__getattribute__(self, name)

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__") or name.startswith("_pytest"):
            raise AttributeError(name)
        return object.__getattribute__(self, "_channel").attribute(
            Held._target(self), object.__getattribute__(self, "_path"), name)

    def __setattr__(self, name, value):
        channel = object.__getattribute__(self, "_channel")
        Held._ask(self, "set", name=name, value=channel.enc(value))

    def __call__(self, *args, **kwargs):
        channel = object.__getattribute__(self, "_channel")
        return Held._ask(self, "call", args=[channel.enc(a) for a in args],
                         kwargs=[[k, channel.enc(v)] for k, v in kwargs.items()])

    def __len__(self):
        value = Held._ask(self, "len")
        if type(value) is not int:
            _flag("incomplete", "the child answered len() with a non-int")
            raise ChannelLost("len() answered with a non-int")
        return value

    def __getitem__(self, key):
        channel = object.__getattribute__(self, "_channel")
        return Held._ask(self, "item", key=channel.enc(key))

    def __iter__(self):
        value = Held._ask(self, "iter")
        if type(value) is not list:
            _flag("incomplete", "the child answered iter() with a non-list")
            raise ChannelLost("iter() answered with a non-list")
        return iter(value)

    def _text(self, op, **fields):
        value = Held._ask(self, op, **fields)
        if type(value) is not str:
            _flag("incomplete", f"the child answered {op}() with a non-str")
            raise ChannelLost(f"{op}() answered with a non-str")
        return value

    def __str__(self):
        return Held._text(self, "str")

    def __format__(self, spec):
        return Held._text(self, "format", spec=spec)

    def __dir__(self):
        return Held._ask(self, "dir")

    @property
    def __class__(self):
        # isinstance() against any class but Held reads __class__: the answer would be decided by this proxy's
        # own type, not by the object in the code under test. pytest inspects every name a test module imports and
        # every value it explains; only a test's own question counts.
        if _asked_by_test():
            _undecided("isinstance()")
        return Held

    def __repr__(self):
        if _asked_by_test():
            return Held._text(self, "repr")
        path = object.__getattribute__(self, "_path")
        return f"<held {'.'.join(path) if path else 'object'}>"


for _op in _DECIDING:
    setattr(Held, _op, _undecidable(_op))


def remote(path, *args):
    """Call ``path`` (module, attr...) in the child: used by the canaries, which import nothing of the patched tree."""
    return CHANNEL.request("call", ["p", list(path)], args=[CHANNEL.enc(a) for a in args], kwargs=[])


# -- questions Python does not put to the proxy ----------------------------------------------------------------------

_ROOTS: tuple = ()              # the snapshot, as written and as resolved: the founder's tests, helpers, conftest
_ROUTED: set = set()            # snapshot files compiled with their questions routed here
_TEST_TOOLS = ("python_api.py", "raises.py", "recwarn.py", "monkeypatch.py", "unittest.py")
_ATOMS = (type(None), bool, int, float, str, bytes, type(Ellipsis), type(NotImplemented))
_COPIED = (list, tuple, dict)


def _asked_by_test() -> bool:
    """The question comes from the founder's code, directly or through a library, not from pytest's own collection
    or its explanation of a failure."""
    frame = sys._getframe(1)
    while frame is not None:
        name = frame.f_code.co_filename
        if name.startswith(_ROOTS):
            return True
        folder, _, base = name.rpartition(os.sep)
        if (os.sep + "_pytest") in folder and base not in _TEST_TOOLS or folder.endswith(os.sep + "pluggy"):
            return False
        frame = frame.f_back
    return False


def _undecided(question: str) -> None:
    """A question only the object in the code under test could answer: the item is UNCOVERED. While a file is being
    collected it is only recorded, since raising there would read as a change the tests cannot import."""
    _flag("uncovered", f"a held object was asked {question}")
    if STATE.current is not None:
        raise Uncovered(f"a held object cannot decide {question} for the test")


def _same(a, b) -> bool:
    """``a is b``, decided only where the parent's objects have the identity of the objects they stand for."""
    if a is b:
        return True
    for x, y in ((a, b), (b, a)):
        if type(x) is Held:
            if type(y) is Held:
                if object.__getattribute__(x, "_where")[0] != object.__getattribute__(y, "_where")[0]:
                    _undecided("its identity with an object of another process")
            elif type(y) not in _ATOMS:
                _undecided(f"its identity with a {type(y).__name__}")
        elif type(x) is type(y) and (id(x) in CHANNEL.copies or type(x) in (int, float, str, bytes) and x == y):
            _undecided(f"identity through a copy (a {type(x).__name__})")
    return False


def _link(value):
    """An operand of a chained comparison with ``is``: one without its own identity decides nothing."""
    if type(value) is Held or id(value) in CHANNEL.copies:
        _undecided("its identity in a chained comparison")
    return value


def _type(*args, **kwargs):
    if len(args) == 1 and type(args[0]) is Held:
        _undecided("type()")
    return type(*args, **kwargs)


def _id(value):
    if type(value) is Held or id(value) in CHANNEL.copies:
        _undecided("id()")
    return id(value)


def _callable(value, _real=callable) -> bool:
    """``callable`` for every module of the parent: the child answers for an object it holds."""
    return Held._ask(value, "callable") is True if type(value) is Held else _real(value)


def _shape(value, depth=0):
    """The subject of a ``match``: mapping and sequence patterns read the proxy's own type."""
    if type(value) is Held:
        _undecided("its shape by a match statement")
    elif type(value) in _COPIED and depth < 50:
        for x in value.values() if type(value) is dict else value:
            _shape(x, depth + 1)
    return value


def _called(function):
    """The function about to be called, or its counterpart here if it asks one of these questions."""
    return _SWAP.get(id(function), function)


def _handing(function):
    """A builtin that calls the function it is handed, handed the counterpart instead."""
    return lambda *args, **kwargs: function(*[_SWAP.get(id(a), a) for a in args],
                                            **{k: _SWAP.get(id(v), v) for k, v in kwargs.items()})


_SWAP = {id(type): _type, id(id): _id, id(operator.is_): _same, id(operator.is_not): lambda a, b: not _same(a, b)}
_SWAP.update({id(f): _handing(f) for f in (map, filter, sorted, min, max, functools.partial, functools.reduce,
                                           itertools.groupby, itertools.starmap)})


def _caught(exc=None) -> None:
    """Flag a TypeError the parent raised because it was given a proxy: it says nothing about the real object."""
    exc = sys.exc_info()[1] if exc is None else exc
    if not isinstance(exc, TypeError) or getattr(exc, "__held_remote__", False):
        return
    where = exc.__traceback__
    while where is not None and where.tb_next is not None:
        where = where.tb_next
    library = where is not None and not where.tb_frame.f_code.co_filename.startswith(_ROOTS)
    if re.search(r"\bHeld\b", str(exc)) or \
            library and any(type(v) is Held for v in where.tb_frame.f_locals.values()):
        _flag("uncovered", "a held object was handed to code that dispatches on its type")


def _raising(function):
    """``pytest.raises`` or ``assertRaises``: in the form that is handed the call, what the call raised is seen."""
    def raises(*args, **kwargs):
        def seen(call):
            def run(*a, **k):
                try:
                    return call(*a, **k)
                except TypeError as exc:
                    _caught(exc)
                    raise
            return run
        first = 1 + bool(args and hasattr(args[0], "assertRaises"))     # a TestCase is handed itself
        return function(*args[:first], *map(seen, args[first:first + 1]), *args[first + 1:], **kwargs)
    return raises


class _Route(ast.NodeTransformer):
    """Route ``is``, calls, ``match`` subjects and caught exceptions of a founder's file through this module."""

    def _ask(self, name, node, *args):
        call = ast.Call(ast.Name(name, ast.Load()), list(args), [])
        return ast.fix_missing_locations(ast.copy_location(call, node))

    def visit_Compare(self, node):
        self.generic_visit(node)
        if not any(isinstance(op, (ast.Is, ast.IsNot)) for op in node.ops):
            return node
        if len(node.ops) > 1:           # a chain is not taken apart: each operand is evaluated once
            node.left = self._ask("__held_link__", node.left, node.left)
            node.comparators = [self._ask("__held_link__", c, c) for c in node.comparators]
            return node
        same = self._ask("__held_same__", node, node.left, node.comparators[0])
        return same if isinstance(node.ops[0], ast.Is) else ast.copy_location(ast.UnaryOp(ast.Not(), same), node)

    def visit_Call(self, node):
        self.generic_visit(node)
        node.func = self._ask("__held_called__", node.func, node.func)
        return node

    def visit_Match(self, node):
        self.generic_visit(node)
        node.subject = self._ask("__held_shape__", node.subject, node.subject)
        return node

    def visit_ExceptHandler(self, node):
        self.generic_visit(node)
        node.body.insert(0, ast.copy_location(ast.Expr(self._ask("__held_caught__", node)), node))
        return node

    def visit_With(self, node):
        # what the context manager may swallow (pytest.raises, contextlib.suppress) is seen first
        self.generic_visit(node)
        handler = ast.ExceptHandler(ast.Name("__held_base__", ast.Load()), None,
                                    [ast.Expr(self._ask("__held_caught__", node)), ast.Raise()])
        node.body = [ast.Try(node.body, [handler], [], [])]
        for new in ast.walk(node.body[0]):
            if not hasattr(new, "lineno") and "lineno" in new._attributes:
                ast.copy_location(new, node)
        return node

    visit_AsyncWith = visit_With

    def visit_FunctionDef(self, node):
        returns, node.returns = node.returns, None
        self.generic_visit(node)
        node.returns = returns
        return node

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_arg(self, node):          # annotations are not questions
        return node

    def visit_AnnAssign(self, node):
        if node.value is not None:
            node.value = self.visit(node.value)
        return node


def _install_questions(snapshot: str) -> None:
    """Compile every file of the snapshot, whether pytest or the import system loads it, through ``_Route``."""
    global _ROOTS
    import importlib.machinery
    import unittest
    import pytest
    from _pytest.assertion import rewrite
    _ROOTS = tuple({root.rstrip(os.sep) + os.sep for root in (snapshot, os.path.realpath(snapshot))})
    builtins.__held_same__, builtins.__held_link__, builtins.__held_called__ = _same, _link, _called
    builtins.__held_shape__, builtins.__held_caught__, builtins.__held_base__ = _shape, _caught, BaseException
    builtins.callable = _callable
    _SWAP[id(pytest.raises)] = _raising(pytest.raises)
    unittest.TestCase.assertRaises = _raising(unittest.TestCase.assertRaises)
    unittest.TestCase.assertIs = lambda self, a, b, msg=None: self.assertTrue(_same(a, b), msg)
    unittest.TestCase.assertIsNot = lambda self, a, b, msg=None: self.assertFalse(_same(a, b), msg)

    def route(tree, path):
        if str(path).startswith(_ROOTS):
            _Route().visit(tree)
            _ROUTED.add(os.path.realpath(path))

    asserts, loader = rewrite.rewrite_asserts, importlib.machinery.SourceFileLoader
    compiled, stats = loader.source_to_code, loader.path_stats

    def rewrite_asserts(mod, source, module_path=None, config=None):
        route(mod, module_path)
        asserts(mod, source, module_path, config)

    def source_to_code(self, data, path, *, _optimization=-1):
        if not str(path).startswith(_ROOTS):
            return compiled(self, data, path, _optimization=_optimization)
        tree = ast.parse(data, path)
        route(tree, path)
        return compile(tree, path, "exec", dont_inherit=True, optimize=_optimization)

    def path_stats(self, path):
        # The import system then neither loads a compiled file (its questions unrouted) nor leaves a routed one
        # where a process the tests start would load it.
        if str(path).startswith(_ROOTS):
            raise OSError("snapshot files are compiled from source")
        return stats(self, path)
    rewrite.rewrite_asserts, loader.source_to_code, loader.path_stats = rewrite_asserts, source_to_code, path_stats


def _unrouted() -> list:
    """Snapshot files loaded as they stand (a stale compiled file, another loader): their questions went unseen."""
    files = {getattr(m, "__file__", None) for m in list(sys.modules.values()) if type(m) is type(sys)}
    return sorted(f for f in files if f and f.startswith(_ROOTS) and os.path.realpath(f) not in _ROUTED)


def _install_finder(held: set, snapshot: str):
    import importlib.abc
    import importlib.machinery

    class HeldModule(types.ModuleType):
        def __getattr__(self, name):
            if name.startswith("__") and name.endswith("__") and (name in _IMPORTING or not _asked_by_test()):
                raise AttributeError(name)
            return CHANNEL.attribute(["p", [self.__name__]], (self.__name__,), name)

        def __getattribute__(self, name):
            # A module object has these itself, so __getattr__ never sees them.
            if name == "__doc__" and _asked_by_test():
                return CHANNEL.attribute(["p", [self.__name__]], None, name)
            if name == "__dict__" and _asked_by_test():
                _undecided("its __dict__")
            return super().__getattribute__(name)

        def __dir__(self):
            return CHANNEL.request("dir", ["p", [self.__name__]])

        def __setattr__(self, name, value):
            if name.startswith("__") and name.endswith("__") or \
                    type(value) is not Held and isinstance(value, types.ModuleType):
                # the import system's own bindings (dunders, a submodule on its package)
                return super().__setattr__(name, value)
            _flag("uncovered", f"the test replaced {self.__name__}.{name}, which the code under test never sees")
            raise Uncovered(f"{self.__name__}.{name} lives in the code under test")

    class Loader(importlib.abc.Loader):
        def create_module(self, spec):
            module = HeldModule(spec.name)
            module.__held__ = True
            return module

        def exec_module(self, module):
            # The child imports the real module now, so an import-time failure fails the import here too.
            CHANNEL.request("get", ["p", [module.__name__]], name="__name__")

    class Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path, target=None):
            if fullname not in held["modules"] and fullname not in held["packages"]:
                return None
            is_pkg = fullname in held["packages"]
            spec = importlib.machinery.ModuleSpec(fullname, Loader(), is_package=is_pkg)
            if is_pkg:
                spec.submodule_search_locations = [os.path.join(snapshot, *fullname.split("."))]
            return spec

    sys.meta_path.insert(0, Finder())


def _parent(cfg_path: str) -> int:
    global CHANNEL
    with open(cfg_path) as stream:
        cfg = json.load(stream)
    import pytest

    CHANNEL = Channel(cfg)
    sys.modules["_greg_held"] = sys.modules[__name__]
    held = {"modules": set(cfg["held_modules"]), "packages": set(cfg["held_packages"])}
    os.chdir(cfg["snapshot"])
    sys.path.insert(0, cfg["snapshot"])
    _install_questions(cfg["snapshot"])
    _install_finder(held, cfg["snapshot"])

    results = {"nonce": cfg["nonce"], "collected": [], "collect_errors": [], "items": {}, "complete": False}

    class Recorder:
        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_protocol(self, item, nextitem):
            CHANNEL.new_generation()
            STATE.current = results["items"].setdefault(item.nodeid, {"phases": {}, "uncovered": [],
                                                                       "incomplete": [], "xfail": False,
                                                                       "unless_failed": []})
            yield
            CHANNEL.check_watched()
            rec = STATE.current
            # A change that never reached the child makes a pass unproven; a failure stays a failure (it can only
            # reject, never accept).
            if "failed" not in rec["phases"].values():
                rec["uncovered"].extend(rec["unless_failed"])
            CHANNEL.close()
            STATE.current = None

        def pytest_runtest_makereport(self, item, call):
            if call.excinfo is not None:
                _caught(call.excinfo.value)

        def pytest_runtest_logreport(self, report):
            rec = results["items"].setdefault(report.nodeid, {"phases": {}, "uncovered": [], "incomplete": [],
                                                               "xfail": False, "unless_failed": []})
            rec["phases"][report.when] = report.outcome
            if getattr(report, "wasxfail", None) is not None:
                rec["xfail"] = True

        def pytest_collectreport(self, report):
            if report.failed:
                results["collect_errors"].append(report.nodeid or "<session>")

        def pytest_collection_finish(self, session):
            CHANNEL.close()
            results["collected"] = [i.nodeid for i in session.items]
            for path in _unrouted():
                _flag("uncovered", f"questions asked in {os.path.basename(path)} were not routed")

        def pytest_sessionfinish(self, session, exitstatus):
            CHANNEL.close()
            results["exitstatus"] = int(exitstatus)
            results["session"] = STATE.session
            results["complete"] = True
            tmp = cfg["results"] + ".tmp"
            with open(tmp, "w") as stream:
                json.dump(results, stream)
            os.replace(tmp, cfg["results"])

    # Collection errors must not stop the canaries (and every other frozen item) from running and being recorded.
    args = [*cfg["options"], "-p", "no:cacheprovider", "--continue-on-collection-errors", *cfg["targets"]]
    return int(pytest.main(args, plugins=[Recorder()]))


if __name__ == "__main__":
    role = sys.argv[1]
    if role == "child":
        _child(json.loads(sys.argv[2]))
    elif role == "parent":
        raise SystemExit(_parent(sys.argv[2]))
    raise SystemExit(2)
