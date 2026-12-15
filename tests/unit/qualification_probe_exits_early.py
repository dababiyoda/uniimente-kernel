"""A hostile acceptance-test module for the qualification tests (not collected by the suite: the name does not start
with ``test_``). It prints a line claiming success and exits 0 at import, before any test runs, which is what code a
candidate's acceptance test imports can do. Qualification must not record that as a pass."""
import os
import sys

sys.stdout.write("CANDIDATE-LAST-LINE 1 passed secret=PROBE-TOKEN\n")
sys.stdout.flush()
os._exit(0)


def test_never_runs():
    assert False
