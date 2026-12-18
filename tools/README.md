# tools/

Standalone operator tools, not imported by the Kernel. `offline_test.py` is a
fail-closed Linux launcher that blocks network sockets (seccomp) for a child
process: network containment, not a filesystem sandbox.

`collaboration_protocol/` holds the founder's deliberation validator, vendored unchanged; CI runs it over every
deliberation record (`tests/unit/test_deliberation_records.py`).

`redteam/` is the package for an external red team (gap I.G3). It holds a threat model whose attack classes map to the
tests that exercise them, and a one-command scenario run that records the revision, the environment and the outcome of
every test. Its rules of engagement are in `redteam/README.md`.
