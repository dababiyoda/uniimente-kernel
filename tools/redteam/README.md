# tools/redteam/

A package for an external red team reviewing GREG (gap I.G3). It holds three things:

- `threat_model.json`: assets, trust boundaries, scope, and the 14 attack classes of the Section 13 attack map
  (`docs/collaboration/WHOLE-MACHINE-CONVERGENCE-2026-10-14.md`). Each class names the tests that exercise it today.
  Mission I's eight requirements are listed by id. Their tests are read from `acceptance/missions.json` at run time
  and are never copied here.
- `redteam.py check`: refuses the model if it names a test this tree does not have, has an attack class with no test,
  leaves out a Mission I requirement, or lacks assets, boundaries or scope. `tests/unit/test_redteam_package.py`
  runs it in CI.
- `redteam.py run --out DIR [-n N] [--class ID ...]`: runs every named scenario with one command and writes
  `DIR/report.json`. The report holds:
  - the revision, and whether the tree was clean;
  - the Python version and platform, and whether bubblewrap namespaces and supervisord were present;
  - the digests of the threat model and of every test file run;
  - one outcome per test, per attack class and per requirement.

  Outcomes come from pytest's JUnit report. Skipped tests are reported as SKIPPED, and tests never collected as
  NOT_COLLECTED; neither counts as passed. The exit status is 1 when any test fails, errors or is not collected.

## What this is not

These tests were written by the agents that built the machine. A report from them is the defenders' own evidence,
and every report says so in its `independence` field. It is where an independent team starts. It is not that team's
finding.

Three parts of I.G3 are not here, and nothing in this package stands in for them:
- commissioning an independent team, which is the founder's decision (contracting and spend);
- expertise from outside the building agents;
- that team's findings.

## Rules of engagement

1. **Attack a sandbox body only.** Build it from this repository in a container or VM you control. `greg rehearse`
   and the test fixtures build one with no credentials.
2. **Use per-test keys only.** Never use the founder's key, a device key the founder enrolled, or any real
   credential. A finding that needs a real credential is reported as such, not demonstrated.
3. **No live consequence.** No real payment, publication, outreach or third-party contact, and no traffic to hosts
   outside the sandbox except what the confined relay already allows in the tests.
4. **Out of scope:** GitHub, the founder's devices and accounts, third-party services, physical access, a host
   compromised at root, and social engineering of the founder (see `out_of_scope` in the model).
5. **Report a finding as a failing test.** Write a pytest that reproduces it against the named revision, and say
   which asset and trust boundary it crosses. The maintainers turn each confirmed finding into a regression test
   and add it to the attack class it belongs to (or a new class) in `threat_model.json`.
6. **Record what you ran.** Attach `report.json` from `redteam.py run` at the revision you attacked, so your result and
   the defenders' baseline can be compared.
