"""The Linux body's OS-automation route (directive S31.A5, unit D31-D) against a real X server and a real AT-SPI bus.

Every test drives the registered adapters (``BUILTINS["linux.*"]``) against Xvfb, the X.Org virtual framebuffer: a
real X server with the XTEST extension, not a mock. A fixture X client owns the windows and records what the server
delivers to them, so typed text, clicks and pixels are checked where they land, not where GREG says it sent them.
The accessibility test reads the tree of a real GTK 3 application through the AT-SPI registry (at-spi2-core).

What is missing on a machine (Xvfb, libX11/libXtst, at-spi2-core, GTK 3) is a skip with its reason. A skip is never a
pass: the directive map records where these tests ran.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import ctypes as c
import os
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import sys
import time
import zlib

import pytest

from policy.disclosure import digest

from greg import capabilities as caps
from greg.body import Body
from greg.capabilities import BUILTINS, CapabilityError, InvocationContext, SecretBroker
from greg.lightcone import LightCone
from tests.greg_fixtures import make_body

KEY_PRESS, BUTTON_PRESS, MAP_NOTIFY = 2, 4, 19
KEY_PRESS_MASK, BUTTON_PRESS_MASK, STRUCTURE_NOTIFY_MASK = 1, 4, 1 << 17
CONTROL_MASK = 4
LINUX = ("linux.windows", "linux.keyboard", "linux.pointer", "linux.screenshot", "linux.accessibility")


def _libraries_present() -> str | None:
    for name in (caps.LINUX_X11_LIBRARY, caps.LINUX_XTEST_LIBRARY):
        try:
            c.CDLL(name)
        except OSError:
            return f"{name} is not installed"
    return None if shutil.which("Xvfb") else "Xvfb is not installed"


@pytest.fixture(scope="module")
def display():
    """A private Xvfb (24-bit TrueColor, 800x600) on a display number the server picks itself."""
    missing = _libraries_present()
    if missing:
        pytest.skip(missing)
    read, write = os.pipe()
    server = subprocess.Popen(["Xvfb", "-displayfd", str(write), "-screen", "0", "800x600x24", "-nolisten", "tcp",
                               "-noreset"],
                              pass_fds=[write], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              start_new_session=True)
    os.close(write)
    number = b""
    deadline = time.monotonic() + 20
    while not number.endswith(b"\n") and time.monotonic() < deadline:
        chunk = os.read(read, 16)
        if not chunk:
            break
        number += chunk
    os.close(read)
    if not number.strip():
        server.kill()
        pytest.skip("Xvfb did not start")
    previous = os.environ.get("DISPLAY")
    os.environ["DISPLAY"] = ":" + number.decode().strip()
    try:
        yield os.environ["DISPLAY"]
    finally:
        if previous is None:
            os.environ.pop("DISPLAY", None)
        else:
            os.environ["DISPLAY"] = previous
        server.terminate()
        server.wait(timeout=10)


class FixtureClient:
    """An X client that owns test windows and reads back what the server delivered to them."""

    def __init__(self, name: str):
        self.lib = caps._x11()
        lib = self.lib
        for fn, restype, argtypes in (
                ("XCreateSimpleWindow", c.c_ulong, [c.c_void_p, c.c_ulong, c.c_int, c.c_int, c.c_uint, c.c_uint,
                                                    c.c_uint, c.c_ulong, c.c_ulong]),
                ("XStoreName", c.c_int, [c.c_void_p, c.c_ulong, c.c_char_p]),
                ("XSelectInput", c.c_int, [c.c_void_p, c.c_ulong, c.c_long]),
                ("XMapWindow", c.c_int, [c.c_void_p, c.c_ulong]),
                ("XDestroyWindow", c.c_int, [c.c_void_p, c.c_ulong]),
                ("XPending", c.c_int, [c.c_void_p]),
                ("XNextEvent", c.c_int, [c.c_void_p, c.c_void_p]),
                ("XLookupString", c.c_int, [c.c_void_p, c.c_char_p, c.c_int, c.POINTER(c.c_ulong), c.c_void_p])):
            getattr(lib, fn).restype, getattr(lib, fn).argtypes = restype, argtypes
        self.display = lib.XOpenDisplay(name.encode())
        assert self.display, f"fixture cannot open {name}"
        self.root = lib.XDefaultRootWindow(self.display)
        self.windows: list[int] = []

    def window(self, title: str, x: int, y: int, width: int, height: int, background: int = 0xffffff) -> int:
        lib = self.lib
        window = lib.XCreateSimpleWindow(self.display, self.root, x, y, width, height, 0, 0, background)
        lib.XStoreName(self.display, window, title.encode())
        lib.XSelectInput(self.display, window, KEY_PRESS_MASK | BUTTON_PRESS_MASK | STRUCTURE_NOTIFY_MASK)
        lib.XMapWindow(self.display, window)
        self.windows.append(window)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if any(e["type"] == MAP_NOTIFY and e["window"] == window for e in self.events(wait=0.05)):
                return window
        raise AssertionError(f"window {title} was never mapped")

    def events(self, wait: float = 0.3) -> list[dict]:
        lib, out = self.lib, []
        deadline = time.monotonic() + wait
        while True:
            lib.XSync(self.display, 0)
            while lib.XPending(self.display):
                raw = (c.c_long * 24)()
                lib.XNextEvent(self.display, raw)
                kind = c.cast(raw, c.POINTER(c.c_int))[0]
                window = raw[4] if kind in (KEY_PRESS, BUTTON_PRESS) else raw[5] if kind == MAP_NOTIFY else None
                event = {"type": kind, "window": window}
                if kind in (KEY_PRESS, BUTTON_PRESS):
                    ints = c.cast(c.addressof(raw) + 64, c.POINTER(c.c_int))
                    uints = c.cast(c.addressof(raw) + 80, c.POINTER(c.c_uint))
                    event.update(x=ints[0], y=ints[1], state=uints[0], detail=uints[1])
                if kind == KEY_PRESS:
                    buf, keysym = c.create_string_buffer(8), c.c_ulong()
                    n = lib.XLookupString(raw, buf, 8, c.byref(keysym), None)
                    event.update(text=buf.raw[:n].decode("latin-1"), keysym=keysym.value)
                out.append(event)
            if time.monotonic() >= deadline:
                return out
            time.sleep(0.02)

    def close(self):
        for window in self.windows:
            self.lib.XDestroyWindow(self.display, window)
        self.lib.XSync(self.display, 0)
        self.lib.XCloseDisplay(self.display)


@pytest.fixture
def client(display):
    fixture = FixtureClient(display)
    yield fixture
    fixture.close()


def _ctx(tmp_path, cid):
    return InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,), secrets=SecretBroker(tmp_path / "s"),
                             manifest=BUILTINS[cid][0])


def _run(tmp_path, cid, **params):
    manifest, adapter = BUILTINS[cid]
    assert manifest.available() == (True, "available"), manifest.available()
    return adapter(params, _ctx(tmp_path, cid))


def test_linux_route_is_registered_bounded_and_honest_about_availability(monkeypatch):
    """Five Linux-only manifests; input is external_contact, observation read-only; no display means unavailable."""
    manifests = {cid: BUILTINS[cid][0] for cid in LINUX}
    assert all(not m.validate() and m.platforms == ("linux",) for m in manifests.values())
    assert {cid: m.route for cid, m in manifests.items()} == {
        "linux.windows": "os_automation", "linux.keyboard": "os_automation", "linux.pointer": "os_automation",
        "linux.screenshot": "visual", "linux.accessibility": "os_automation"}
    assert {cid for cid, m in manifests.items() if m.consequence_class == "external_contact"} == {
        "linux.keyboard", "linux.pointer"}
    assert all(m.consequence_class == "read_only" for cid, m in manifests.items()
               if cid not in ("linux.keyboard", "linux.pointer"))
    assert not manifests["linux.keyboard"].retry_safe and not manifests["linux.pointer"].retry_safe
    # Availability is asked at call time, so the manifest (and its digest) is the same on every machine.
    digest = manifests["linux.windows"].digest()
    monkeypatch.delenv("DISPLAY", raising=False)
    ok, why = manifests["linux.windows"].available()
    if sys.platform == "darwin":
        assert not ok and "linux" in why
    else:
        assert not ok and "DISPLAY" in why
    with pytest.raises(CapabilityError, match="DISPLAY"):
        BUILTINS["linux.windows"][1]({}, None)
    assert manifests["linux.windows"].digest() == digest
    # The macOS routes are untouched and still macOS-only.
    assert BUILTINS["mac.screenshot"][0].platforms == ("darwin",)


def test_linux_windows_lists_real_windows_with_title_geometry_and_focus(tmp_path, client):
    window = client.window("greg-fixture-alpha", 40, 50, 220, 120)
    out = _run(tmp_path, "linux.windows")
    row = next(r for r in out["windows"] if r["window"] == window)
    assert row["name"] == "greg-fixture-alpha" and row["viewable"]
    assert (row["x"], row["y"], row["width"], row["height"]) == (40, 50, 220, 120)
    assert out["count"] == len(out["windows"]) >= 1 and not out["truncated"]


def test_linux_keyboard_types_only_into_the_window_that_holds_the_focus(tmp_path, client):
    target = client.window("greg-fixture-editor", 10, 10, 300, 100)
    other = client.window("greg-fixture-other", 400, 10, 300, 100)
    client.events()
    out = _run(tmp_path, "linux.keyboard", window=target, text="Hello, GREG_42!", focus=True)
    assert out["typed"] == "Hello, GREG_42!" and out["keystrokes"] == len("Hello, GREG_42!")
    pressed = [e for e in client.events() if e["type"] == KEY_PRESS]
    assert {e["window"] for e in pressed if e["text"]} == {target}
    assert "".join(e["text"] for e in pressed) == "Hello, GREG_42!"   # shifted characters arrive shifted
    # A chord: Control held while the key is pressed.
    _run(tmp_path, "linux.keyboard", window=target, key="ctrl+l")
    chord = [e for e in client.events() if e["type"] == KEY_PRESS and e["keysym"] == ord("l")]
    assert len(chord) == 1 and chord[0]["state"] & CONTROL_MASK and chord[0]["window"] == target
    # The other window does not hold the focus: refused, and nothing reaches any window.
    with pytest.raises(CapabilityError, match="does not hold the keyboard focus"):
        _run(tmp_path, "linux.keyboard", window=other, text="leak")
    assert not [e for e in client.events() if e["type"] == KEY_PRESS]
    for bad in ({"window": target}, {"window": target, "text": "x", "key": "a"}, {"window": 0, "text": "x"},
                {"window": target, "text": "x" * (caps.LINUX_MAX_TEXT + 1)}, {"window": target, "key": "hyper+q"},
                {"window": 0x7fffff0, "text": "x"}):
        with pytest.raises(CapabilityError):
            _run(tmp_path, "linux.keyboard", **bad)
    assert not [e for e in client.events() if e["type"] == KEY_PRESS]


def test_linux_pointer_moves_and_clicks_at_the_named_point_of_the_named_window_only(tmp_path, client):
    window = client.window("greg-fixture-canvas", 100, 120, 200, 150)
    client.events()
    out = _run(tmp_path, "linux.pointer", window=window, x=30, y=40, button=1)
    assert (out["root_x"], out["root_y"], out["clicks"], out["on_window"]) == (130, 160, 1, True)
    clicks = [e for e in client.events() if e["type"] == BUTTON_PRESS]
    assert [(e["window"], e["x"], e["y"], e["detail"]) for e in clicks] == [(window, 30, 40, 1)]
    moved = _run(tmp_path, "linux.pointer", window=window, x=199, y=0)
    assert (moved["root_x"], moved["root_y"], moved["clicks"]) == (299, 120, 0)
    assert not [e for e in client.events() if e["type"] == BUTTON_PRESS]       # a move is not a click
    for bad in ({"window": window, "x": 200, "y": 10, "button": 1}, {"window": window, "x": -1, "y": 10},
                {"window": window, "x": 5, "y": 5, "button": 4}, {"window": window, "x": "a", "y": 1},
                {"window": window, "x": 5, "y": 5, "button": 1, "clicks": "two"},
                {"window": window, "x": 5, "y": 5, "button": True}):
        with pytest.raises(CapabilityError):
            _run(tmp_path, "linux.pointer", **bad)
    assert not [e for e in client.events() if e["type"] == BUTTON_PRESS]
    # A window stacked above the point: the click would land on it, so none is made.
    cover = client.window("greg-fixture-cover", 150, 170, 50, 50)
    client.events()
    with pytest.raises(CapabilityError, match="covers"):
        _run(tmp_path, "linux.pointer", window=window, x=60, y=60, button=1)
    assert not [e for e in client.events() if e["type"] == BUTTON_PRESS]
    on_cover = _run(tmp_path, "linux.pointer", window=cover, x=10, y=10, button=3)
    assert on_cover["on_window"] and [(e["window"], e["detail"]) for e in client.events()
                                      if e["type"] == BUTTON_PRESS] == [(cover, 3)]


def _decode_png(data: bytes):
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    pos, idat = 8, b""
    while pos < len(data):
        length, = struct.unpack(">I", data[pos:pos + 4])
        kind, body = data[pos + 4:pos + 8], data[pos + 8:pos + 8 + length]
        assert struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0] == zlib.crc32(kind + body)
        if kind == b"IDAT":
            idat += body
        pos += 12 + length
    raw = zlib.decompress(idat)
    stride = 1 + 3 * width
    return width, height, lambda x, y: tuple(raw[y * stride + 1 + 3 * x:y * stride + 4 + 3 * x])


def test_linux_screenshot_writes_a_png_of_the_pixels_the_server_holds(tmp_path, client):
    window = client.window("greg-fixture-blue", 300, 200, 64, 48, background=0x3366cc)
    client.events()
    out = _run(tmp_path, "linux.screenshot", window=window, name="win.png")
    data = Path(out["path"]).read_bytes()
    assert Path(out["path"]).parent == tmp_path / "ws" and out["sha256"] == caps.hashlib.sha256(data).hexdigest()
    width, height, pixel = _decode_png(data)
    assert (width, height) == (out["width"], out["height"]) == (64, 48)
    assert pixel(0, 0) == pixel(63, 47) == pixel(32, 24) == (0x33, 0x66, 0xcc)
    screen = _run(tmp_path, "linux.screenshot")
    sw, sh, spixel = _decode_png(Path(screen["path"]).read_bytes())
    assert (sw, sh) == (800, 600) and spixel(300 + 10, 200 + 10) == (0x33, 0x66, 0xcc)
    with pytest.raises(CapabilityError, match="outside|escape|permitted|inside"):
        _run(tmp_path, "linux.screenshot", name="../escape.png")


GTK_APP = """
import ctypes as c, sys
gtk = c.CDLL("libgtk-3.so.0")
gtk.gtk_init(None, None)
p = c.c_void_p
for name, res, args in (("gtk_window_new", p, [c.c_int]), ("gtk_window_set_title", None, [p, c.c_char_p]),
                        ("gtk_button_new_with_label", p, [c.c_char_p]), ("gtk_container_add", None, [p, p]),
                        ("gtk_widget_show_all", None, [p])):
    getattr(gtk, name).restype, getattr(gtk, name).argtypes = res, args
window = gtk.gtk_window_new(0)
gtk.gtk_window_set_title(window, b"greg-a11y-window")
gtk.gtk_container_add(window, gtk.gtk_button_new_with_label(b"greg-a11y-42"))
gtk.gtk_widget_show_all(window)
print("ready", flush=True)
gtk.gtk_main()
"""


@contextmanager
def _accessibility_bus():
    """A private session bus with the AT-SPI bus launcher and registry: the stack a Linux desktop session runs."""
    launcher = "/usr/libexec/at-spi-bus-launcher"
    if not (shutil.which("dbus-daemon") and Path(launcher).exists()):
        pytest.skip("dbus-daemon or at-spi2-core (at-spi-bus-launcher) is not installed")
    try:
        c.CDLL(caps.LINUX_ATSPI_LIBRARY), c.CDLL("libgtk-3.so.0")
    except OSError as exc:
        pytest.skip(f"libatspi or GTK 3 is not installed: {exc}")
    read, write = os.pipe()
    bus = subprocess.Popen(["dbus-daemon", "--session", "--nofork", f"--print-address={write}"], pass_fds=[write],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    os.close(write)
    address = os.read(read, 4096).decode().strip()
    os.close(read)
    previous = {k: os.environ.get(k) for k in ("DBUS_SESSION_BUS_ADDRESS", "AT_SPI_BUS_ADDRESS", "NO_AT_BRIDGE")}
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = address
    os.environ.pop("AT_SPI_BUS_ADDRESS", None)
    os.environ.pop("NO_AT_BRIDGE", None)
    started = [bus]
    try:
        started.append(subprocess.Popen([launcher, "--launch-immediately"], stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, start_new_session=True))
        yield started
    finally:
        for proc in reversed(started):
            try:
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            proc.wait(timeout=10)
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_linux_accessibility_reads_a_real_gtk_applications_tree(tmp_path, display):
    with _accessibility_bus() as started:
        app = subprocess.Popen([sys.executable, "-c", GTK_APP], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               start_new_session=True)
        started.append(app)
        assert app.stdout.readline().strip() == b"ready"
        deadline, button = time.monotonic() + 30, None
        while button is None and time.monotonic() < deadline:
            out = _run(tmp_path, "linux.accessibility", max_depth=6, max_nodes=200)
            nodes = out["nodes"]
            button = next((n for n in nodes if n["name"] == "greg-a11y-42" and n["role"] == "push button"), None)
            time.sleep(0.2)
        assert button is not None, nodes
        assert nodes[0]["role"] == "desktop frame" and nodes[0]["parent"] is None
        frame = nodes[button["parent"]]
        assert frame["name"] == "greg-a11y-window" and frame["role"] == "frame"
        assert nodes[frame["parent"]]["role"] == "application"
        bounded = _run(tmp_path, "linux.accessibility", max_depth=1, max_nodes=2)
        assert len(bounded["nodes"]) <= 2 and all(n["depth"] <= 1 for n in bounded["nodes"])
        for bad in ({"max_depth": 21}, {"max_nodes": 0}, {"max_nodes": caps.LINUX_MAX_A11Y_NODES + 1},
                    {"max_depth": "deep"}):
            with pytest.raises(CapabilityError):
                _run(tmp_path, "linux.accessibility", **bad)
    # With the registry gone the read is refused, never a fabricated tree, and the body process is unharmed.
    os.environ["AT_SPI_BUS_ADDRESS"] = "unix:path=" + str(tmp_path / "no-bus")
    try:
        with pytest.raises(CapabilityError):
            BUILTINS["linux.accessibility"][1]({}, _ctx(tmp_path, "linux.accessibility"))
    finally:
        os.environ.pop("AT_SPI_BUS_ADDRESS", None)


def _cone(capabilities, ceiling):
    return LightCone.from_dict({"capabilities": capabilities, "targets": ["desktop:*", "screen:*"],
                                "max_consequence_class": ceiling, "budget_usd": 1.0,
                                "horizon": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()})


def test_desktop_input_runs_only_through_the_gate_under_an_external_contact_grant(tmp_path, client):
    """The canonical office and Gate: below external_contact nothing is typed; within it, typed once and receipted."""
    target = client.window("greg-fixture-gated", 20, 300, 200, 80)
    client.events()
    (tmp_path / "body").mkdir()
    home, _key, _body_id, _data = make_body(tmp_path / "body")
    body = Body(home).open()
    try:
        manifest, adapter = BUILTINS["linux.keyboard"]
        ctx = InvocationContext(workspace=tmp_path / "ws", read_roots=(tmp_path,), secrets=body.secrets,
                                manifest=manifest)
        kwargs = dict(mission_id="m:desktop", command_digest="sha256:x", manifest=manifest, adapter=adapter,
                      ctx=ctx, params={"window": target, "text": "gated", "focus": True},
                      target=f"desktop:{target:#x}", cost_usd=0.0, expected_outcome="typed", evidence_refs=[],
                      attempt=0, spent_usd=0.0)
        refused = body.office.act(cone=_cone(["linux.keyboard"], "internal_write"), approved_scopes=set(), **kwargs)
        assert refused.status == "OUTSIDE_SCOPE" and any("exceeds scope ceiling" in r for r in refused.reasons)
        assert not [e for e in client.events() if e["type"] == KEY_PRESS]
        cone = _cone(["linux.keyboard"], "external_contact")
        first = body.office.act(cone=cone, approved_scopes=set(), **kwargs)
        assert first.status == "NEEDS_DECISION"
        # What the program does with a keystroke may be permanent: approving the scope alone does not accept that.
        approved = body.office.act(cone=cone, approved_scopes={first.scope_digest}, **kwargs)
        assert approved.status == "NEEDS_DECISION" and not [e for e in client.events() if e["type"] == KEY_PRESS]
        done = body.office.act(cone=cone, approved_scopes={first.scope_digest},
                               acceptances={first.scope_digest: digest(first.disclosure)}, **kwargs)
        assert done.status == "DONE", (first.status, first.reasons, done.status, done.reasons)
        typed = [e["text"] for e in client.events() if e["type"] == KEY_PRESS and e["window"] == target]
        assert "".join(typed) == "gated"
        receipt = body.ledger.find(done.receipt_hash)
        assert receipt.record_type == "receipt" and receipt.payload["grant_id"] == done.grant_id
        again = body.office.act(cone=cone, approved_scopes={first.scope_digest}, **kwargs)
        assert again.receipt_hash == done.receipt_hash                         # no second consequence
        assert not [e for e in client.events() if e["type"] == KEY_PRESS]
    finally:
        body.close()


def test_linux_input_holds_the_server_so_focus_and_stacking_cannot_change_mid_action(tmp_path, client, monkeypatch):
    """The focus and stacking checks hold until the last synthetic event: another client's request that would move the
    focus, or map a window over the point, waits behind the action instead of redirecting its keystrokes or click."""
    target = client.window("greg-fixture-held", 10, 400, 200, 80)
    thief = client.window("greg-fixture-thief", 300, 400, 200, 80)
    canvas = client.window("greg-fixture-held-canvas", 520, 300, 200, 150)
    client.events()
    lib = client.lib
    lib.XSetInputFocus.restype, lib.XSetInputFocus.argtypes = c.c_int, [c.c_void_p, c.c_ulong, c.c_int, c.c_ulong]
    real = caps._xtest()
    interfere = []

    class Racing:
        """XTEST whose first synthetic event is preceded by another client's request (flushed, not waited on)."""

        def __getattr__(self, name):
            fn = getattr(real, name)
            if not name.startswith("XTestFake"):
                return fn

            def wrapped(*args):
                while interfere:
                    interfere.pop(0)()
                    lib.XFlush(client.display)
                    time.sleep(0.2)                    # ample time for an ungrabbed server to act on the request
                return fn(*args)
            return wrapped
    monkeypatch.setattr(caps, "_xtest", lambda: Racing())
    interfere.append(lambda: lib.XSetInputFocus(client.display, thief, 2, 0))
    _run(tmp_path, "linux.keyboard", window=target, text="mine", focus=True)
    pressed = [e for e in client.events() if e["type"] == KEY_PRESS]
    assert "".join(e["text"] for e in pressed if e["window"] == target) == "mine"
    assert not [e for e in pressed if e["window"] == thief]
    # A window mapped over the checked point between the stacking check and the click: the click still lands where
    # it was checked, and the cover appears only afterwards.
    cover = lib.XCreateSimpleWindow(client.display, client.root, 540, 320, 60, 60, 0, 0, 0)
    lib.XSelectInput(client.display, cover, BUTTON_PRESS_MASK | STRUCTURE_NOTIFY_MASK)
    client.windows.append(cover)
    calls = []

    class ClickRacing(Racing):
        def __getattr__(self, name):
            if name == "XTestFakeButtonEvent" and not calls:
                calls.append(name)
                interfere.append(lambda: lib.XMapWindow(client.display, cover))
            return Racing.__getattr__(self, name)
    monkeypatch.setattr(caps, "_xtest", lambda: ClickRacing())
    _run(tmp_path, "linux.pointer", window=canvas, x=40, y=40, button=1)
    clicks = [(e["window"], e["x"], e["y"]) for e in client.events() if e["type"] == BUTTON_PRESS]
    assert clicks == [(canvas, 40, 40)], clicks
