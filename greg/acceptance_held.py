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
list, tuple, dict with str keys); anything else stays in the child as an opaque handle. A handle can be called,
indexed, iterated, measured, printed and have attributes read (each answered by the child as a value or another
handle), but it never decides a comparison, truthiness, hashing, ordering, membership or a type check: a test that
asks it to is reported UNCOVERED, never passed. A trusted plugin records every collected item and its outcome and,
at the end, writes one results file with this run's nonce. Exit codes decide nothing.

``child``: one fresh process per test item (and one for collection). Before it imports anything of the patched
tree it confines itself with Landlock (``greg.isolation``, copied next to this file): it reads the runtime, the
patched view and this harness, and writes only its own scratch directory; with ABI >= 6 it cannot signal or reach
the parent's abstract sockets, and Landlock forbids it to trace the parent at any ABI. It cannot write the results
file, and if it dies, hangs or talks nonsense the item it served is INCOMPLETE, never passed.
"""
from __future__ import annotations

import base64
import json
import os
import select as _select
import subprocess
import sys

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

    def enc(v, depth=0):
        if depth > 50:
            raise RecursionError("value nested too deeply")
        t = type(v)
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
        if tag == "l":
            return [dec(x) for x in v[1]]
        if tag == "t":
            return tuple(dec(x) for x in v[1])
        if tag == "d":
            return {k: dec(x) for k, x in v[1]}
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
    }
    buf = b""
    while True:
        while b"\n" not in buf:
            chunk = os.read(rfd, 1 << 16)
            if not chunk:
                os._exit(0)
            buf += chunk
        line, buf = buf.split(b"\n", 1)
        req = json.loads(line)
        try:
            target = dec(req["target"])
            value = ops[req["op"]](target, req)
            reply = {"id": req["id"], "value": enc(value)}
        except BaseException as exc:
            kind = type(exc)
            reply = {"id": req["id"], "raised": {**_exc_class(kind), "name": kind.__name__,
                                                  "message": str(exc)[:500]}}
        send(reply)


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


def _norm(wire):
    """A wire value without what the parent cannot re-derive: a handle's callability, an exception's MRO."""
    if type(wire) is not list or not wire:
        return wire
    tag = wire[0]
    if tag == "h":
        return ["h", wire[1]]
    if tag == "x":
        return ["x", wire[1].get("path") if type(wire[1]) is dict else wire[1]]
    if tag in ("l", "t"):
        return [tag, [_norm(x) for x in wire[1]]]
    if tag == "d":
        return ["d", [[k, _norm(x)] for k, x in wire[1]]]
    return wire


class Channel:
    """One child per generation (collection, then each test item)."""

    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.proc = None
        self.generation = 0
        self.next_id = 0
        self.buf = b""
        self.stand_ins: dict[str, type] = {}
        # One proxy per child object (and per module path), so ``is`` between two proxies of one object holds.
        self.proxies: dict[tuple, "Held"] = {}
        # Containers read from the code under test: the parent holds a copy, so a change the test makes to one
        # never reaches the child. Each is kept with its wire form and checked when its item ends.
        self.watched: list[tuple] = []

    def new_generation(self):
        self.close()
        self.generation += 1
        self.proxies = {k: v for k, v in self.proxies.items() if k[0] == "path"}
        self.watched = [w for w in self.watched if w[0] == 0]      # those read during collection stay watched

    def proxy(self, where) -> "Held":
        key = where if where[0] == "path" else ("ref", where[1], where[2])
        if key not in self.proxies:
            self.proxies[key] = Held(self, where)
        return self.proxies[key]

    def check_watched(self) -> None:
        """Flag the item when the test changed a container it read from the code under test."""
        for _generation, value, wire in self.watched:
            if _norm(self._wire(value)) != wire:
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
            where = object.__getattribute__(v, "_where")
            return ["p", list(where[1])] if where[0] == "path" else ["h", where[2]]
        if isinstance(v, type) and issubclass(v, BaseException):
            for path, cls in self.stand_ins.items():
                if cls is v:
                    return ["x", path]
            return ["x", f"{getattr(v, '__module__', '?')}.{getattr(v, '__qualname__', '?')}"]
        return ["?", id(v)]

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
        self.next_id += 1
        req = {"id": self.next_id, "op": op, "target": target, **fields}
        data = (json.dumps(req) + "\n").encode()
        try:
            while data:
                data = data[os.write(self.wfd, data):]
        except OSError:
            self._lost("the child stopped reading")
        reply = self._read()
        if reply.get("id") != self.next_id:
            self._lost("the child answered another request")
        if "raised" in reply:
            raise self._exception(reply["raised"])
        if "value" not in reply:
            self._lost("the child's answer has no value")
        try:
            value = self._dec(reply["value"])
        except (ValueError, TypeError, KeyError, IndexError):
            self._lost("the child's value is malformed")
        if op in ("get", "item") and _mutable(value):
            self.watched.append((self.generation, value, _norm(reply["value"])))
        return value

    # values

    def _dec(self, v):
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
        if tag == "h" and type(v[1]) is int:
            return self.proxy(("ref", self.generation, v[1]))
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
        if t is list:
            return ["l", [self.enc(x) for x in v]]
        if t is tuple:
            return ["t", [self.enc(x) for x in v]]
        if t is dict and all(type(k) is str for k in v):
            return ["d", [[k, self.enc(x)] for k, x in v.items()]]
        if t is Held:
            return object.__getattribute__(v, "_target")()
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
             "__trunc__", "__floor__", "__ceil__", "__delitem__", "__setitem__", "__delattr__", "__fspath__")


def _undecidable(op):
    def method(self, *args, **kwargs):
        _flag("uncovered", f"a held object was asked {op}")
        raise Uncovered(f"a held object cannot decide {op} for the test")
    method.__name__ = op
    return method


class Held:
    """An object that lives in the child. ``_target`` is ("path", [module, attr...]) or ("ref", generation, id)."""

    __slots__ = ("_channel", "_where")

    def __init__(self, channel, where):
        object.__setattr__(self, "_channel", channel)
        object.__setattr__(self, "_where", where)

    def _target(self):
        where = object.__getattribute__(self, "_where")
        channel = object.__getattribute__(self, "_channel")
        if where[0] == "path":
            return ["p", list(where[1])]
        if where[1] != channel.generation:
            _flag("uncovered", "a held object from an earlier item or from collection was used")
            raise Uncovered("a held object outlived the child that made it")
        return ["h", where[2]]

    def _ask(self, op, **fields):
        channel = object.__getattribute__(self, "_channel")
        return channel.request(op, object.__getattribute__(self, "_target")(), **fields)

    def __getattr__(self, name):
        if name.startswith("__") and name.endswith("__") or name.startswith("_pytest"):
            raise AttributeError(name)
        value = Held._ask(self, "get", name=name)
        where = object.__getattribute__(self, "_where")
        if type(value) is Held and where[0] == "path" and \
                object.__getattribute__(value, "_where")[0] == "ref":
            # A module attribute reached by name only stays re-resolvable in every later child.
            return object.__getattribute__(self, "_channel").proxy(("path", (*where[1], name)))
        return value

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

    def __str__(self):
        value = Held._ask(self, "str")
        if type(value) is not str:
            _flag("incomplete", "the child answered str() with a non-str")
            raise ChannelLost("str() answered with a non-str")
        return value

    @property
    def __class__(self):
        # isinstance() against any class but Held reads __class__: the answer would be decided by this proxy's
        # own type, not by the object in the code under test. Collection inspects every name a test module
        # imports; only a test's own question counts.
        if STATE.current is not None:
            _flag("unless_failed", "isinstance() was asked of an object of the code under test")
        return Held

    def __repr__(self):
        where = object.__getattribute__(self, "_where")
        return f"<held {'.'.join(where[1]) if where[0] == 'path' else 'object'}>"


for _op in _DECIDING:
    setattr(Held, _op, _undecidable(_op))


def remote(path, *args):
    """Call ``path`` (module, attr...) in the child: used by the canaries, which import nothing of the patched tree."""
    return Held(CHANNEL, ("path", tuple(path)))(*args)


def _install_finder(held: set, snapshot: str):
    import importlib.abc
    import importlib.machinery
    import types

    class HeldModule(types.ModuleType):
        def __getattr__(self, name):
            if name.startswith("__") and name.endswith("__"):
                raise AttributeError(name)
            return getattr(CHANNEL.proxy(("path", (self.__name__,))), name)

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
            # A question this proxy could only answer by its own type, or a change that never reached the child,
            # makes a pass unproven; a failure stays a failure (it can only reject, never accept).
            if "failed" not in rec["phases"].values():
                rec["uncovered"].extend(rec["unless_failed"])
            CHANNEL.close()
            STATE.current = None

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
