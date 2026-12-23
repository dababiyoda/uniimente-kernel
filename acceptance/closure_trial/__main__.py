"""python -m acceptance.closure_trial <step>; PROTOCOL.md says what each number means and what was fixed beforehand.

  run       drive every block once on the machine under test       (--seed --out --kernel --python --repositories)
  baseline  drive the careful script through the same blocks      (same arguments)
  words     put blind phrasings to the planner                    (same arguments; --phrasings, --model to offer a local one)
  judge     judge what is in --out and write judged.json, summary.json, forgeries.json, evidence.tar.xz
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import baseline as script  # noqa: E402
import drive               # noqa: E402
import forge               # noqa: E402
import generate            # noqa: E402
import judge               # noqa: E402
import phrasings           # noqa: E402
import report              # noqa: E402

AT_ONCE = 3
SECRET = ("key", ".pem")


def _write(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=1) + "\n")


def _pool(commands: list[list[str]], logs: list[Path]) -> list[int]:
    """At most AT_ONCE blocks at a time; each is its own process, so one block's failure is only its own."""
    waiting, running, codes = list(zip(range(len(commands)), commands, logs)), {}, [None] * len(commands)
    while waiting or running:
        while waiting and len(running) < AT_ONCE:
            i, command, log = waiting.pop(0)
            running[i] = subprocess.Popen(command, stdout=open(log, "wb"), stderr=subprocess.STDOUT)
        for i, process in list(running.items()):
            if process.poll() is not None:
                codes[i] = process.returncode
                del running[i]
        time.sleep(0.2)
    return codes


def _about(a) -> dict:
    def head(repo):
        return generate.git(repo, "rev-parse", "HEAD").strip()
    return {"seed": a.seed, "machine_under_test": head(a.kernel), "machine_changed": generate.git(a.kernel, "status", "--porcelain"),
            "trial_code": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(HERE.glob("*")) if p.is_file()},
            "snapshots": {r: head(a.repositories / r) for r in generate.SNAPSHOTS},
            "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="python -m acceptance.closure_trial", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("step", choices=("run", "baseline", "words", "judge"))
    p.add_argument("--seed", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--kernel", type=Path, required=True, help="checkout of the machine under test; never written")
    p.add_argument("--python", default=sys.executable)
    p.add_argument("--repositories", type=Path, required=True, help="folder holding the six snapshot repositories")
    p.add_argument("--phrasings", type=Path, default=HERE / "phrasings.json")
    p.add_argument("--model", help="a local Ollama model the planner may use; without it, none")
    a = p.parse_args(argv)
    a.kernel, a.repositories = a.kernel.resolve(), a.repositories.resolve()
    numbers = range(generate.BLOCKS + generate.BUSY)
    if a.step == "run":
        if a.out.exists():
            raise SystemExit(f"{a.out} exists: a trial runs once; choose a new folder and say why the first is void")
        a.out.mkdir(parents=True)
        about = _about(a)
        if about["machine_changed"]:
            raise SystemExit("the machine under test has local changes")
        _write(a.out / "about.json", about)
        codes = _pool([[a.python, "-B", str(HERE / "trial.py"), "--seed", a.seed, "--block", str(b), "--out", str(a.out), "--kernel",
                        str(a.kernel), "--python", a.python, "--repositories", str(a.repositories)] for b in numbers],
                      [a.out / f"block-{b}.log" for b in numbers])
        _write(a.out / "driver-exit-codes.json", codes)
        print("driver exit codes", codes)
        return int(any(codes))                            # a driver that failed makes the run void, never a miss
    if a.step == "baseline":
        folder = a.out / "baseline"
        folder.mkdir()
        codes = _pool([[a.python, "-B", str(HERE / "baseline.py"), "run", a.seed, str(b), str(folder), str(a.repositories)]
                       for b in numbers], [folder / f"{b}.log" for b in numbers])
        blocks = [json.loads((folder / f"baseline-{b}.json").read_text()) for b in numbers]
        _write(a.out / "baseline.json", {"summary": report.summarize_baseline(blocks), "blocks": blocks})
        print(json.dumps(report.summarize_baseline(blocks)["closure_rate"]), codes)
        return int(any(codes))
    if a.step == "words":
        a.out.mkdir(parents=True, exist_ok=True)
        machine = drive.Machine(kernel=a.kernel, python=a.python, work=a.out, read_roots=[])
        asked = a.phrasings.read_bytes()
        got = phrasings.run(json.loads(asked), kernel=a.kernel, python=a.python, work=a.out, environment=machine.environment(),
                            model=a.model, timeout=7200 if a.model else 300)
        _write(a.out / "words.json", {"kernel": generate.git(a.kernel, "rev-parse", "HEAD").strip(), "model": a.model,
                                      "phrasings_sha256": hashlib.sha256(asked).hexdigest(), **got})
        print(json.dumps(got["by_kind"], indent=1), got["total"], got["offered"])
        return 0
    blocks = [judge.judge_block(a.out / f"block-{b}", b, a.repositories) for b in numbers]
    _write(a.out / "judged.json", blocks)
    summary = report.summarize(blocks)
    _write(a.out / "summary.json", summary)
    forged = forge.run(a.out, 0, a.repositories)                         # and the same judge on evidence made false
    _write(a.out / "forgeries.json", forged)
    with tarfile.open(a.out / "evidence.tar.xz", "w:xz") as pack:        # everything the judge read, less any key
        for b in numbers:
            folder = a.out / f"block-{b}"
            for path in sorted(folder.rglob("*")):
                inside = path.relative_to(folder)
                if path.is_file() and inside.parts[0] != "source" and not path.name.endswith(SECRET) and inside.parts[0] != "evidence":
                    pack.add(path, arcname=str(Path(f"block-{b}") / inside))
    print(json.dumps({k: summary[k] for k in ("verified_mission_closure_rate", "passed", "rules", "misses")}, indent=1))
    print(sum(f["noticed"] for f in forged), "of", len(forged), "forgeries noticed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
