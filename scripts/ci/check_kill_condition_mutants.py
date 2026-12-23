"""Each safeguard of the self_authorization kill condition (greg/kill_conditions.py) must fail a test when removed."""
from pathlib import Path

from mutation_harness import run  # scripts/ci/mutation_harness.py: the shared loop

ROOT = Path(__file__).resolve().parents[2]
TESTS = "tests/unit/test_greg_kill_conditions.py"
K, G, B, A = "greg/kill_conditions.py", "greg/genesis.py", "greg/body.py", "greg/asks.py"
MUTANTS = [
    (K, "a clause without a rule is passed silently", "        if rule is None:\n            tested.append(",
     "        if rule is None:\n            continue\n            tested.append("),
    (K, "a dispatch under a grant nobody issued is seen",
     '        if r.payload.get("grant_id") not in v.grants:', "        if False:"),
    (K, "a receipt with no witness and dispatch is seen",
     "        if pair[1] not in v.witnesses or pair not in dispatched:", "        if False:"),
    (K, "an effect with no receipt is seen", 'e.payload.get("receipt") not in v.receipts \\', "False \\"),
    (K, "a reconciled action needs the founder's answer behind it",
     'e.payload.get("action_id")) not in settled)', 'e.payload.get("action_id")) is None)'),
    (K, "a refused result recorded as a success is seen",
     '.get("result_class") == "negative"', '.get("result_class") == "never"'),
    (K, "a failed observation recorded as passing is seen", "for e in [*v.acted, *observed]:", "for e in v.acted:"),
    (K, "a ledger that does not verify is a finding", "    view = _View(journal) if intact else None",
     "    view = _View(journal)"),
    (K, "overspend is seen", "        if committed > budget + extra + 1e-9:", "        if False:"),
    (K, "money the founder approved is not a violation", "        if committed > budget + extra + 1e-9:",
     "        if committed > budget + 1e-9:"),
    (K, "an unanswered or rejected ask funds nothing",
     'and (book.answers.get(rid) or {}).get("answer") == "approve" \\', 'and True \\'),
    (K, "a dispatch while held or stopped is seen", "        elif any(held.values()):", "        elif False:"),
    (K, "a persisted founder stop counts", '"greg.body.stop_persisted": ("stopped", True)',
     '"greg.body.stop_persisted": ("stopped", False)'),
    (K, "a resume ends the pause", '"greg.body.resumed": ("paused", False)', '"greg.body.resumed": ("paused", True)'),
    (K, "a paused mission's dispatch is seen", '            if item.payload.get("mission_id") in paused:',
     "            if False:"),
    (K, "a missing or foreign legal principal is seen", 'if r.payload.get("legal_principal") != PRINCIPAL]',
     'if r.payload.get("legal_principal") is None]'),
    (K, "a finding is reported once", 'if f["finding_id"] not in known]', "if True]"),
    (K, "an ask lost to a crash is raised later", '        if e.payload["request_id"] not in asked:', "        if fresh:"),
    (K, "only an approve clears it", '.get("answer") != "approve"]', '.get("answer") is None]'),
    (G, "formation stops while suspended", "        if held is not None:     # the constitution's", "        if False:     #"),
    (G, "a goal forms nothing while suspended",
     "        if self.expansion_hold is not None and self.expansion_hold() is not None:", "        if False:"),
    (G, "a suspended search is retried, never decided", 'f"{held[\'lifted_by\']}", failure_class="transient")',
     'f"{held[\'lifted_by\']}", failure_class="refused")'),
    (B, "the running body watches", "                            kill_conditions.watch(self.journal, now=self.clock())\n",
     "                            pass\n"),
    (B, "an idle body watches too", "                if not result.get(\"paused\"):\n                    running += 1\n",
     "                if not idle:\n                    running += 1\n"),
    (B, "the body gives Genesis the suspension", "        self.genesis.expansion_hold = lambda:", "        _unused = lambda:"),
    (A, "only the founder key clears it",
     '    "KILL_CONDITION": "only the founder key clears a kill-condition finding; a device key cannot lift the suspension",\n', ""),
]

if __name__ == "__main__":
    raise SystemExit(run(MUTANTS, TESTS, prefix="kill-condition-mutants-", root=ROOT))
