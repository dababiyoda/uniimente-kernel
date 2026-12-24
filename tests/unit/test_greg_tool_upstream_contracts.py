"""The ``greg.tools`` adapters against what the upstream tools really declare (``WO-0011``).

``tests/fixtures/greg_tools_upstream.json`` is a small snapshot of those declarations, taken from the commits it names.
Every check runs on the snapshot, and again on the real checkouts when they are present: next to this repository, or in
the directory ``GREG_TOOL_CHECKOUTS`` names. After an upstream change, refresh the snapshot with
``GREG_TOOL_CHECKOUTS=<dir> python tests/unit/test_greg_tool_upstream_contracts.py``.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from greg.tools import GodsEyeViewAdapter, HyperframesAdapter, ReaAdapter, VoiceStudioAdapter, all_manifests
from greg.tools import gods_eye_view, hyperframes, rea

SNAPSHOT = ROOT / "tests" / "fixtures" / "greg_tools_upstream.json"
CHECKOUTS = {
    "hyperframes": "hyperframes",
    "rea": "REA-Reverse-Engineering-Anything",
    "voicestudio": "VoiceStudio",
    "gods_eye_view": "gods-eye-view-EGGREGORE-TOOL",
}


def _checkout(tool: str) -> Path:
    return Path(os.environ.get("GREG_TOOL_CHECKOUTS") or ROOT.parent) / CHECKOUTS[tool]


# -- reading the declarations ----------------------------------------------------------------------------------------

_SKIP = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`", re.S)


def _block(source: str, start: int) -> str:
    """The ``{...}`` that opens at or after ``start``, without comments and with its strings kept."""
    out, depth, i = [], 0, source.index("{", start)
    while True:
        skipped = _SKIP.match(source, i)
        if skipped:
            text = skipped.group(0)
            out.append("" if text.startswith("/") else text)
            i = skipped.end()
            continue
        out.append(source[i])
        depth += {"{": 1, "}": -1}.get(source[i], 0)
        i += 1
        if depth == 0:
            return "".join(out)


def _entries(block: str) -> dict[str, str]:
    """The ``name: {...}`` members directly inside a block."""
    found, i = {}, 1
    member = re.compile(r"[\s,]*(?:\"([^\"]+)\"|([A-Za-z_]\w*))\s*:\s*(?=\{)")
    while i < len(block):
        match = member.match(block, i)
        if match:
            body = _block(block, match.end())
            found[match.group(1) or match.group(2)] = body
            i = match.end() + len(body)
            continue
        i += 1
    return found


def _hyperframes(checkout: Path) -> dict:
    commands = {}
    for command in sorted(hyperframes.ALLOWED_COMMANDS):
        # inspect.ts only calls layout.ts's command factory
        file = checkout / "packages/cli/src/commands" / f"{'layout' if command == 'inspect' else command}.ts"
        source = file.read_text()
        named = re.search(r"const \w+_ARGS = (?=\{)", source)
        start = named.end() if named else [m.end() for m in re.finditer(r"\n\s+args: (?=\{)", source)][-1]
        block = _block(source, start)
        members = _entries(block)
        if "...common" in block:
            members |= _entries(_block(source, re.search(r"const common = (?=\{)", source).end()))
        commands[command] = {
            name: {
                "type": re.search(r"\btype: \"(\w+)\"", body).group(1),
                "required": re.search(r"\brequired: true", body) is not None,
            }
            for name, body in sorted(members.items())
        }
    return {"commands": commands}


def _rea(checkout: Path) -> dict:
    contracts = "\n".join(p.read_text() for p in sorted((checkout / "src/contracts").rglob("*.ts")) if ".test." not in p.name)
    layout = (checkout / "src/domain/native/binaryLayout.ts").read_text()
    schema = _block(layout, layout.index("inspectBinaryLayoutInputSchema = z.strictObject("))
    script = (checkout / "scripts/rea.mjs").read_text()
    return {
        "script": "scripts/rea.mjs",
        "mcp_mode": sorted(set(re.findall(r'args\[0\] === "([a-z-]+)"', script))),
        "doctor_is_a_report": "process.stdout.write(result.output)" in script,
        "tools": {"inspect_binary_layout": sorted(re.findall(r"^\s*(\w+): z\b", schema, re.M))}
        if 'name: "inspect_binary_layout"' in contracts
        else {},
        "layout_needs_env": "REA_PWNTOOLS_PYTHON"
        if "REA_PWNTOOLS_PYTHON" in (checkout / "src/server/createServer.ts").read_text()
        else None,
        "adapter_action_names_declared": sorted(
            n for n in ("analyze_artifact", "list_tools", "doctor") if f'name: "{n}"' in contracts
        ),
    }


def _voicestudio(checkout: Path) -> dict:
    source = (checkout / "backend/mcp_server.py").read_text()
    tools = {}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.AsyncFunctionDef) and any(ast.unparse(d) == "mcp.tool()" for d in node.decorator_list):
            names = [a.arg for a in node.args.args]
            body = "\n".join(ast.unparse(n) for n in node.body[1:])
            tools[node.name] = {
                "arguments": names,
                "required": names[: len(names) - len(node.args.defaults)],
                "uses_backend": "_api_" in body or "api_base" in body.lower() or "httpx" in body,
            }
    return {"tools": dict(sorted(tools.items())), "reports_errors_as_text": 'json.dumps({"error"' in source}


def _gods_eye_view(checkout: Path) -> dict:
    routes = {}
    for file in sorted((checkout / "server/providers").rglob("*.js")):
        source = file.read_text()
        # a mount on its own (an aggregate plugin mounts nothing by itself)
        for match in re.finditer(r"middlewares\.use\(\s*'(/api/[^']+)'", source):
            text = source[match.start():]
            if "from './radio/catalog.js'" in source:
                text = (file.parent / "radio/catalog.js").read_text()
            following = re.search(r"middlewares\.use\(\s*'/api/", text[10:])
            text = text[: following.start() + 10] if following else text
            routes[match.group(1)] = {
                "exact": sorted(set(re.findall(r"(?:pathname|urlPath|subPath) === '(/[a-z]+)'", text))),
                "patterns": sorted(set(re.findall(r"!/(\^\[[^/]+)/i?\.test\((?:group|cs|hex)\)", text))),
                "kinds": sorted(set(re.findall(r"kind === '(\w+)'", text))),
                "post_only": "req.method !== 'POST'" in text,
            }
    return {"routes": dict(sorted(routes.items()))}


READERS = {"hyperframes": _hyperframes, "rea": _rea, "voicestudio": _voicestudio, "gods_eye_view": _gods_eye_view}


def _declared(tool: str, source: str) -> dict:
    if source == "snapshot":
        return json.loads(SNAPSHOT.read_text())[tool]
    if not _checkout(tool).is_dir():
        pytest.skip(f"no {CHECKOUTS[tool]} checkout beside this repository")
    return READERS[tool](_checkout(tool))


both = pytest.mark.parametrize("source", ["snapshot", "checkout"])


# -- the contracts ---------------------------------------------------------------------------------------------------


def test_snapshot_is_of_the_commits_the_manifests_pin():
    snapshot = json.loads(SNAPSHOT.read_text())
    assert {tool: snapshot[tool]["commit"] for tool in snapshot} == {
        tool: manifest["source_commit"] for tool, manifest in all_manifests().items()
    }


def _unknown_flags(declared: dict, argv: list[str]) -> list[str]:
    """Upstream's own check (packages/cli/src/utils/reject-unknown-flags.ts), for long flags."""
    known = {"help", "h", "version", "v", "json", *declared}
    names = [re.sub(r"^no-", "", token[2:].split("=")[0]) for token in argv if token.startswith("--")]
    return [name for name in names if name not in known]


@both
def test_hyperframes_passes_only_what_each_command_declares(tmp_path, source):
    commands = _declared("hyperframes", source)["commands"]
    adapter = HyperframesAdapter(workspace_scratch_root=tmp_path, node_version_probe=lambda: "v22.0.0")
    assert set(hyperframes.CLI_COMMANDS) == set(commands) == hyperframes.ALLOWED_COMMANDS
    for command, spec in hyperframes.CLI_COMMANDS.items():
        declared = commands[command]
        for flag in spec.flags:
            assert declared[flag[2:]]["type"] == "boolean", (command, flag)
        for flag in (*spec.valued, *(f for f in (spec.project, spec.output, spec.input) if f)):
            assert declared[flag[2:]]["type"] == "string", (command, flag)
        positional = [name for name, arg in declared.items() if arg["type"] == "positional"]
        assert (spec.project == "") <= bool(positional), command
        for name, arg in declared.items():
            assert not arg["required"] or f"--{name}" in spec.required, (command, name)

        params = {"args": [token for flag in spec.required for token in (flag, "x")]}
        expected = []
        for key, flag in (("project_dir", spec.project), ("output_path", spec.output), ("input_path", spec.input)):
            if flag is not None:
                params[key] = key
                expected += [flag, str(tmp_path / key)] if flag else [str(tmp_path / key)]
        result = adapter.invoke(command, params)
        assert result["ok"], (command, result.get("error"))
        argv = result["payload"]["argv"]
        assert argv[2] == command and sorted(argv[3:]) == sorted([*expected, *params["args"]])
        assert _unknown_flags(declared, argv[3:]) == [], command


def test_hyperframes_refuses_what_a_command_does_not_declare(tmp_path):
    adapter = HyperframesAdapter(workspace_scratch_root=tmp_path, node_version_probe=lambda: "v22.0.0")
    for command, params, code in (
        ("lint", {"output_path": "x"}, "ARG_NOT_DECLARED"),
        ("doctor", {"project_dir": "x"}, "ARG_NOT_DECLARED"),
        ("lint", {"args": ["--fps", "30"]}, "ARG_NOT_DECLARED"),
        ("info", {"args": ["--strict"]}, "ARG_NOT_DECLARED"),
        ("normalize-audio", {}, "ARG_REQUIRED"),
        ("snapshot", {"output_path": "a", "snapshot_dir": "b"}, "INVALID_PARAMS"),
    ):
        assert adapter.invoke(command, params)["error_code"] == code, (command, params)
    for never_declared in ("--width", "--height", "--codec", "--concurrency", "--no-color"):
        assert not adapter.invoke("render", {"args": [f"{never_declared}=1"]})["ok"]


@both
def test_rea_names_real_tools_and_refuses_what_the_lane_cannot_serve(tmp_path, source):
    declared = _declared("rea", source)
    (tmp_path / "a.bin").write_bytes(b"\x7fELF")
    dry = ReaAdapter(target_root=tmp_path).invoke("analyze_artifact", {"target_path": "a.bin"})["payload"]
    assert sorted(dry["upstream_arguments"]) == declared["tools"][dry["upstream_tool"]]
    assert dry["entrypoint"] == f"{declared['script']} mcp" and "mcp" in declared["mcp_mode"]
    # The adapter's own action names are not upstream tools, so none may be sent as one.
    assert declared["adapter_action_names_declared"] == []
    # Why two actions are refused live: when either fact changes upstream, the refusal should be looked at again.
    assert declared["layout_needs_env"] in rea.LIVE_UNSUPPORTED["analyze_artifact"]
    assert declared["doctor_is_a_report"] and "doctor" in rea.LIVE_UNSUPPORTED


@both
def test_voicestudio_sends_only_declared_arguments(tmp_path, source):
    declared = _declared("voicestudio", source)
    actions = VoiceStudioAdapter().manifest()["actions"]
    assert set(actions) == set(declared["tools"])
    for name, action in actions.items():
        schema, tool = action["inputs_schema"], declared["tools"][name]
        assert set(schema["properties"]) - {"timeout_s", "fuel_limit"} <= set(tool["arguments"]), name
        assert set(schema.get("required", [])) == set(tool["required"]), name
    (tmp_path / "a.wav").write_bytes(b"RIFF")
    sent = []
    adapter = VoiceStudioAdapter(base_path=tmp_path, transport=lambda tool, args, **_: sent.append((tool, args)) or "{}")
    assert adapter.invoke("transcribe", {"audio_path": "a.wav"}, dry_run=False)["ok"]
    assert sent == [("transcribe", {"audio_path": str(tmp_path / "a.wav")})]
    assert set(sent[0][1]) <= set(declared["tools"]["transcribe"]["arguments"])
    # The fact behind LIVE_LANE_UNSUPPORTED: all but the fixed language list call the backend.
    assert [n for n, tool in declared["tools"].items() if not tool["uses_backend"]] == ["list_languages"]
    assert declared["reports_errors_as_text"]


@both
def test_gods_eye_view_allows_only_routes_that_answer_a_get(source):
    routes = _declared("gods_eye_view", source)["routes"]
    adapter = GodsEyeViewAdapter()
    for endpoint in gods_eye_view.ALLOWED_ENDPOINTS:
        mount = max((m for m in routes if endpoint == m or endpoint.startswith(m + "/")), key=len)
        rest = endpoint[len(mount):]
        assert not routes[mount]["post_only"] or rest in routes[mount]["exact"], endpoint
        # these two answer only below their mount: a value is part of the path
        assert rest in routes[mount]["exact"] or (rest == "" and mount not in ("/api/celestrak", "/api/adsbdb")), endpoint
    assert routes["/api/celestrak"]["patterns"] == ["^[a-z0-9-]+$"]
    assert routes["/api/adsbdb"]["patterns"] == ["^[0-9a-f]{6}$", "^[A-Z0-9]{2,8}$"]
    assert routes["/api/adsbdb"]["kinds"] == ["route", "type"]
    assert routes["/api/overpass"]["post_only"]
    for good in ("/api/celestrak/stations", "/api/adsbdb/type/abc123", "/api/adsbdb/route/BAW12", "/api/cctv/sources",
                 "/api/radio/stations", "/api/tomtom/status"):
        assert adapter.invoke("get_public_feed", {"endpoint": good})["ok"], good
    for bad in ("/api/celestrak", "/api/celestrak/", "/api/celestrak/a/b", "/api/celestrak/a.b", "/api/celestrak/x\n",
                "/api/celestrak/..", "/api/adsbdb", "/api/adsbdb/type/abc12", "/api/adsbdb/other/abc123", "/api/cctv",
                "/api/cctv/media/1", "/api/radio", "/api/radio/click/1", "/api/tomtom", "/api/tomtom/flow/1/1/1.pbf",
                "/api/overpass", "/api/gbfs", "/api/gbfs/https:%2F%2Fexample.com", "/api/celestrak/%73tations"):
        assert not adapter.invoke("get_public_feed", {"endpoint": bad})["ok"], bad


if __name__ == "__main__":
    fresh = {}
    for name, read in READERS.items():
        commit = subprocess.run(["git", "-C", str(_checkout(name)), "rev-parse", "HEAD"], capture_output=True,
                                text=True, check=True).stdout.strip()
        fresh[name] = {"commit": commit, **read(_checkout(name))}
    SNAPSHOT.write_text(json.dumps(fresh, indent=1, sort_keys=True) + "\n")
