"""Test wiring for ``egregore.host``: the deployment-side factory a real host would configure, plus a fault hook.

``build(ledger)`` builds the Goal Gravity loop over the ledger the host hands it (test passports, development
constitution). ``HOST_TEST_TEAR=<record_type>:<half|no_newline|after_fsync>`` makes the process SIGKILL itself while
writing the first ledger line of that record type: half the line, the whole line without its newline, or the whole
line made durable before the ledger's own acknowledgment returns. Only tests set it.
"""
from __future__ import annotations

import os
import signal

import provenance.ledger as ledger_module
from capabilities.genome import GenomeRegistry
from compiler.ucl_compiler import compile_constitution
from egregore.gravity import GoalGravityLoop
from identity.machine_passport import PassportRegistry

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_COMPILED = []


def compiled():
    if not _COMPILED:
        _COMPILED.append(compile_constitution(ROOT))
    return _COMPILED[0]


class _Tearing:
    def __init__(self, fh, record_type, mode):
        self._fh, self._record_type, self._mode = fh, record_type, mode

    def write(self, text):
        if f'"record_type": "{self._record_type}"' in text:
            if self._mode == "half":
                self._fh.write(text[: len(text) // 2])
            elif self._mode == "no_newline":
                self._fh.write(text[:-1])
            else:
                self._fh.write(text)
            self._fh.flush()
            os.fsync(self._fh.fileno())
            os.kill(os.getpid(), signal.SIGKILL)
        return self._fh.write(text)

    def __getattr__(self, name):
        return getattr(self._fh, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return self._fh.__exit__(*exc)


def _install_tear(spec):
    record_type, _, mode = spec.rpartition(":")
    real_open = open

    def tearing_open(file, mode_="r", *args, **kwargs):
        fh = real_open(file, mode_, *args, **kwargs)
        if mode_ == "a" and str(file).endswith(".jsonl"):
            return _Tearing(fh, record_type, mode)
        return fh

    ledger_module.open = tearing_open


def build(ledger):
    if os.environ.get("HOST_TEST_TEAR"):
        _install_tear(os.environ["HOST_TEST_TEAR"])
    passports = PassportRegistry()
    actor = passports.issue(kind="agent", creator="alfonso", owner_organ="uniimente-kernel",
                            legal_principal="alfonso_lopez", declared_capabilities=["research.brief", "outreach.contact"],
                            budget_ceiling_usd=5.0, consequence_class="external_contact")
    return GoalGravityLoop(ledger=ledger, compiled=compiled(), passports=passports, actor=actor.passport_id,
                           legal_principal="alfonso_lopez", genomes=GenomeRegistry())
