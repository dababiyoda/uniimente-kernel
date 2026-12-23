"""The inventory must not flatter the institution, and must not flatter itself.

Kimi's Final Plan names the active gate as *"no proof that one action family is
non-bypassable end to end"* and the active metric as *"Verified Mediated
Side-Effect Coverage, baseline unknown until inventory."* These tests defend the
inventory that supplies it, because a measurement nobody attacked is not a
baseline.
"""
from __future__ import annotations

import ast
import os

import pytest

from assurance.side_effects import (
    Family,
    Mediation,
    Site,
    _classify_call,
    _imported_capabilities,
    coverage,
    inventory,
    render,
)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _families(source: str) -> set[Family]:
    tree = ast.parse(source)
    found = {f for node in ast.walk(tree) if isinstance(node, ast.Call)
             for f in [_classify_call(node)] if f is not None}
    return found | {f for _, f, _ in _imported_capabilities(tree)}


# ----------------------------------------------- the evasion that was possible
def test_a_from_import_cannot_hide_a_network_capability():
    """The hole this detector actually had, closed and pinned.

    It matched `socket.socket()` and missed `from socket import socket` followed
    by a bare `socket()`. Nothing in the tree imports a network module today, so
    the zero was accidentally correct rather than defended — and an accidentally
    correct guard is not a guard.
    """
    assert Family.NETWORK in _families("from socket import socket\ns = socket()")
    assert Family.NETWORK in _families("import urllib.request")
    assert Family.NETWORK in _families("from urllib.request import urlopen")
    assert Family.PROCESS in _families("from subprocess import run\nrun(['ls'])")


def test_dotted_calls_are_still_caught():
    assert Family.NETWORK in _families("import socket\nsocket.create_connection(x)")
    assert Family.PROCESS in _families("import subprocess\nsubprocess.run(['ls'])")
    assert Family.PROCESS in _families("import os\nos.system('ls')")


def test_reads_and_path_arithmetic_are_not_side_effects():
    """A detector that flags every `open()` and `os.path.join` is ignored."""
    assert _families("open('f')") == set()
    assert _families("open('f', 'r')") == set()
    assert _families("import os\nos.path.join(a, b)") == set()
    assert _families("import os\nos.listdir(d)") == set()


@pytest.mark.parametrize("mode", ["w", "a", "x", "r+", "wb"])
def test_every_writing_mode_counts_as_a_filesystem_effect(mode):
    assert Family.FILESYSTEM in _families(f"open('f', {mode!r})")


def test_mode_passed_by_keyword_is_not_missed():
    assert Family.FILESYSTEM in _families("open('f', mode='w')")


# --------------------------------------------------- honesty of the metric
def test_coverage_returns_a_pair_so_zero_over_zero_cannot_render_as_full():
    """An empty family is not 100% coverage; it is a stronger, different claim.

    Returning a percentage would make `0/0` render as either 0% or 100%. The
    property is now exercised on a family that is genuinely empty and one that
    is not: since main merged #135/#136 the network family has sites, so it can
    no longer carry the empty-family case and must not pretend to.
    """
    for family in Family:
        mediated, total = coverage(family)
        assert isinstance(mediated, int) and isinstance(total, int)
        assert 0 <= mediated <= total
    empty = [f for f in Family if coverage(f)[1] == 0]
    if empty:
        assert "NO SITES" in render()
        assert "stronger than full coverage" in render()
    assert coverage(Family.NETWORK)[1] > 0, (
        "the network family has sites now; if it is empty again, restore the "
        "stronger 'no network capability at all' assertion deliberately"
    )


def test_the_mediator_is_not_counted_as_evidence_for_itself():
    """policy/ mediating policy/ proves nothing and must not inflate the ratio."""
    sites = inventory()
    mediator = [s for s in sites if s.mediation is Mediation.IS_THE_MEDIATOR]
    for site in mediator:
        assert site.module.startswith("policy.")
        assert not site.counts_toward_coverage


def test_the_report_states_that_coverage_is_a_floor():
    """Static reading cannot prove runtime reachability, and the report says so.

    Without this the number would be quoted as assurance it has not earned.
    """
    text = render()
    assert "FLOOR, NOT AN ESTIMATE" in text
    assert "never a proven bypass" in text


# ------------------------------------------- the measured state of the tree
#: Modules permitted to hold a network site, and the validator that bounds each
#: one to loopback. Added on main by founder-merged #135 (local Qwen inference)
#: and #136 (local SearXNG research). Every other module must hold none.
LOOPBACK_BOUNDED = {
    "egregore.local_model": "LocalModelConfig",
    "foundry.research_sources": "local_url",
}


def test_every_network_site_is_in_a_loopback_bounded_module():
    """REPLACES "the institution holds no network capability at all".

    That was true when written and stopped being true when main merged a
    loopback-only local-model client and a loopback-only SearXNG client. The
    replacement is the strongest statement that IS true: network sites exist in
    exactly two modules, each validates its endpoint to loopback, and a third
    module growing one fails here.
    """
    network = [s for s in inventory() if s.family is Family.NETWORK]
    assert {s.module for s in network} == set(LOOPBACK_BOUNDED), network


@pytest.mark.parametrize("url", [
    "https://api.example.com/v1", "http://10.0.0.5:11434/v1",
    "http://user:pw@127.0.0.1:11434/v1", "http://example.com/",
])
def test_the_loopback_bound_refuses_a_non_local_endpoint(url):
    """Behavioural, not trusted: both validators actually refuse a public host."""
    from egregore.local_model import LocalModelConfig
    from foundry.research_sources import local_url

    with pytest.raises(Exception):
        LocalModelConfig(base_url=url)
    with pytest.raises(Exception):
        local_url(url)


def test_loopback_is_recorded_as_bounding_the_socket_not_the_effect():
    """The limit of the bound, stated so it is not mistaken for zero egress.

    Loopback validation bounds the institution's own socket. A local SearXNG
    instance is a metasearch proxy: it forwards each query to public search
    engines. So research queries DO leave the machine, through a process this
    institution starts nothing to contain. Not a defect in #136 — a fact any
    reader of "loopback-only" needs.
    """
    import inspect
    import foundry.research_sources as rs

    assert "SearX" in inspect.getsource(rs)


def test_process_spawn_sites_are_known_and_confined():
    """Named, not hidden. A subprocess can do anything, so these are the real
    review candidates. Main added two modules: foundry.research_consumers (runs
    peer-organ code in a scrubbed temporary environment) and tools.offline_test
    (a seccomp no-network launcher). Any further module fails here."""
    process = [s for s in inventory() if s.family is Family.PROCESS]
    modules = {s.module for s in process}
    assert modules == {"blueprint.peer_evidence", "handoff.conform",
                       "verifier.v2.verify", "foundry.research_consumers",
                       "tools.offline_test"}, modules
    assert all(s.mediation is Mediation.UNMEDIATED_BY_STATIC_READING
               for s in process)


def test_tests_and_scripts_are_excluded_and_the_reason_is_recorded():
    """Test code opens sockets deliberately; counting it would drown the signal."""
    from assurance.side_effects import EXCLUDED

    assert "tests" in EXCLUDED and "scripts" in EXCLUDED
    assert all(EXCLUDED.values()), "every exclusion must carry its reason"
    assert not any(s.module.startswith(("tests.", "scripts."))
                   for s in inventory())
