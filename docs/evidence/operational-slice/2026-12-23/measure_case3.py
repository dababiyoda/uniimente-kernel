"""Case 3, measures 2 and 3: GREG (case.assess with rulebook.json) and the single-purpose baseline on the twelve
withheld folders, each graded by tests/unit/request_case_3_grading.py. Usage, from the repository root:
PYTHONPATH=. python docs/evidence/operational-slice/2026-12-23/measure_case3.py [--json]"""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

from tests.unit.request_case_3_grading import FIXTURE, answer, grade, read

labels = json.loads((FIXTURE / "LABELS.json").read_text(encoding="utf-8"))["cases"]
out = {}
for name in sorted(labels):
    folder = FIXTURE / "cases" / name
    with tempfile.TemporaryDirectory() as root:
        greg = answer(read(folder, Path(root)))
    ran = subprocess.run([sys.executable, str(Path(__file__).with_name("baseline_case3.py")), str(folder)],
                         capture_output=True, text=True, check=True)
    base = json.loads(ran.stdout)
    out[name] = {"label": labels[name], "greg": greg, "baseline": base,
                 "greg_grade": grade(greg, labels[name]), "baseline_grade": grade(base, labels[name])}
if "--json" in sys.argv:
    print(json.dumps(out, indent=1, ensure_ascii=False, sort_keys=True))
else:
    fields = ["eligibility", "route", "deciding_rules", "rule_outcomes", "missing_facts", "payment_status"]
    for who in ("greg", "baseline"):
        grades = [o[f"{who}_grade"] for o in out.values()]
        print(who, {f: f"{sum(g[f] for g in grades)}/{len(grades)}" for f in fields},
              "unknown reported decided:", sum(len(g["unknown_reported_decided"]) for g in grades))
        for name, o in out.items():
            for f in fields:
                if not o[f"{who}_grade"][f]:
                    print(f"  {name} {f}: {o[who][f]} / label {o['label'].get(f, o['label'].get('expected_' + f))}")
    print({n: o["label"]["expected_eligibility"] for n, o in out.items()})
