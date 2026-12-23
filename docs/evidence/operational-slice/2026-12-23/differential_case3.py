"""Case 3 beyond its twelve folders: random corruptions of them, read by GREG and by the baseline; every disagreement is
printed. Neither is the truth: a disagreement is settled by SPEC.md. Usage, from the repository root:
PYTHONPATH=. python docs/evidence/operational-slice/2026-12-23/differential_case3.py [COUNT] [SEED]"""
import importlib.util
import json
from pathlib import Path
import random
import re
import shutil
import sys
import tempfile

from tests.unit.request_case_3_grading import FIXTURE, answer, read

spec = importlib.util.spec_from_file_location("baseline_case3", Path(__file__).with_name("baseline_case3.py"))
baseline = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baseline)
FIELDS = ("eligibility", "rule_outcomes", "missing_facts", "payment_status")


def corrupt(folder: Path, rng: random.Random) -> list:
    done = []
    for _ in range(rng.choice([1, 1, 2, 3])):
        path = rng.choice(sorted(p for p in folder.iterdir()))
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except UnicodeDecodeError:
            continue
        keyed = [i for i, line in enumerate(lines) if re.match(r"[\w -]+: ", line)]
        kind = rng.choice(["drop", "blank", "word", "number", "swap", "twice", "contest", "file"])
        if path.suffix == ".csv" or not keyed or kind == "file":
            if kind == "file" and rng.random() < 0.3:
                path.unlink()
                done.append(f"{path.name} removed")
            continue
        i, j = rng.choice(keyed), rng.choice(keyed)
        key, value = lines[i].split(": ", 1)
        if kind == "drop":
            del lines[i]
        elif kind == "blank":
            lines[i] = key + ":"
        elif kind == "word":
            lines[i] = f"{key}: {rng.choice(['illegible', 'tbd', '?', 'n/a'])}"
        elif kind == "number" and re.fullmatch(r"[\d.]+", value):
            lines[i] = f"{key}: {round(float(value) + rng.choice([0.01, -0.01, 1, 5, -1, 40]), 2) if float(value) > 40 else 0}"
        elif kind == "swap":
            lines[i] = f"{key}: {lines[j].split(': ', 1)[1]}"
        elif kind == "twice":
            lines.append(f"{key}: {lines[j].split(': ', 1)[1]}")
        elif kind == "contest" and "," not in value and not (folder / "contests.txt").exists():
            other = lines[j].split(": ", 1)[1]
            (folder / "contests.txt").write_text(f"SYNTHETIC\ncontests: K1\nK1 contested fact: {key}\nK1 provider position: "
                                                 f"{value}\nK1 payer position: {rng.choice([value, other, 'tbd'])}\n")
        else:
            continue
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        done.append(f"{path.name} {kind} {key!r}" + (f" -> {lines[i]!r}" if kind in ("number", "swap", "word") else f" (~{lines[j]!r})" if kind != "drop" and j < len(lines) else ""))
    return done


def main(count: int, seed: int) -> None:
    rng, cases, differ, seen = random.Random(seed), sorted((FIXTURE / "cases").iterdir()), 0, {}
    for n in range(count):
        with tempfile.TemporaryDirectory() as tmp:
            source = rng.choice(cases)
            folder = Path(tmp) / "case"
            shutil.copytree(source, folder)
            done = corrupt(folder, rng)
            got = answer(read(folder, Path(tmp)))
            out = baseline.decide(str(folder))
            seen[got["eligibility"]] = seen.get(got["eligibility"], 0) + 1
            apart = {f: (got[f], out[f]) if f != "rule_outcomes" else {r: (got[f][r], out[f][r]) for r in got[f] if got[f][r] != out[f][r]}
                     for f in FIELDS if got[f] != out[f]}
            if apart:
                differ += 1
                print(json.dumps({"n": n, "from": source.name, "done": done, "greg_vs_baseline": apart}, ensure_ascii=False))
    print(json.dumps({"read": count, "seed": seed, "disagreements": differ, "greg_eligibility": seen}))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 400, int(sys.argv[2]) if len(sys.argv) > 2 else 1)
