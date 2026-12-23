"""Content store, versioned artifacts and the ledger view."""
import sqlite3

import pytest

from provenance.artifacts import ArtifactHistory
from provenance.content_store import ContentCorrupted, ContentStore
from provenance.ledger import EvidenceLedger
from provenance.view import LedgerView


@pytest.fixture
def store(tmp_path):
    return ContentStore(tmp_path / "cas")


@pytest.fixture
def ledger():
    return EvidenceLedger("sha256:" + "a" * 64)


def test_the_address_is_the_content(store):
    a = store.put(b"one")
    assert store.put(b"one") == a and store.get(a) == b"one" and a in store
    assert store.put(b"two") != a


def test_damaged_content_is_refused(store):
    a = store.put(b"one")
    with open(store._path(a), "wb") as fh:
        fh.write(b"0ne")
    with pytest.raises(ContentCorrupted):
        store.get(a)
    with pytest.raises(ContentCorrupted):
        store.put(b"one")


@pytest.mark.parametrize("bad", ["../../etc/passwd", "sha256:../x", "sha256:" + "A" * 64,
                                 "sha256:" + "a" * 64 + "\n"])
def test_an_address_cannot_name_a_path(store, bad):
    with pytest.raises(ValueError):
        store.get(bad)


def test_a_rollback_is_a_new_version(ledger, store):
    h = ArtifactHistory(ledger, store)
    v1 = h.record("policy", b"a\n", author="Alfonso Lopez", reason="first")
    v2 = h.record("policy", b"b\n", author="Alfonso Lopez", reason="second",
                  expected_parent=v1.content)
    v3 = h.rollback("policy", 1, author="Alfonso Lopez", reason="second was wrong")
    assert (v3.version, v3.content, v3.parent, v3.rollback_of) == (3, v1.content, v2.content, 1)
    assert h.versions("policy") == [v1, v2, v3]
    assert "-a" in h.diff("policy", 1, 2) and "+b" in h.diff("policy", 1, 2)


def test_a_concurrent_edit_is_refused_not_overwritten(ledger, store):
    h = ArtifactHistory(ledger, store)
    v1 = h.record("policy", b"a", author="x", reason="r")
    h.record("policy", b"b", author="x", reason="r", expected_parent=v1.content)
    with pytest.raises(ValueError, match="is at"):
        h.record("policy", b"c", author="y", reason="r", expected_parent=v1.content)


def test_the_view_answers_queries_and_refreshes_incrementally(ledger):
    view = LedgerView()
    ledger.append("event", {"type": "action.refused", "action_id": "A1"})
    assert view.refresh(ledger) == {"added": 2, "rebuilt": False}
    ledger.append("event", {"type": "action.recorded", "action_id": "A2"})
    assert view.refresh(ledger) == {"added": 1, "rebuilt": False}
    assert view.query("SELECT action_id FROM records WHERE event_type=?",
                      ("action.recorded",)) == [("A2",)]


def test_a_view_that_disagrees_with_the_chain_is_rebuilt(ledger, tmp_path):
    path = str(tmp_path / "v.db")
    ledger.append("event", {"type": "x.y"})
    view = LedgerView(path)
    view.refresh(ledger)
    view.close()
    with sqlite3.connect(path) as db:
        db.execute("UPDATE records SET hash='forged' WHERE seq=1")
    view = LedgerView(path)
    assert view.refresh(ledger) == {"added": 2, "rebuilt": True}


def test_a_query_cannot_write(ledger):
    view = LedgerView()
    view.refresh(ledger)
    with pytest.raises(sqlite3.OperationalError):
        view.query("DELETE FROM records")
