"""Institutional State Fabric (Final Build Order 4.6), on SQLite.

Organs keep their own stores; the fabric never writes to them. It materializes
read-only views over the sources that already exist — evidence ledgers (the
hash-chained JSONL files), organ manifests, implementation-router state and
decisions, and versioned objects — into one SQLite database, and records the
digest of every source it ingested.

``reconcile()`` re-reads every registered source, compares digests, and reports
each drift explicitly (changed, vanished, chain broken) before rebuilding that
source's rows. The fabric is a projection, never truth: deleting the database
loses nothing, because ``rebuild()`` regenerates it from the sources.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3

import yaml

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    source_id TEXT PRIMARY KEY, kind TEXT NOT NULL, locator TEXT NOT NULL,
    digest TEXT NOT NULL, rows INTEGER NOT NULL, ingested_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ledger_records (
    source_id TEXT NOT NULL, seq INTEGER NOT NULL, record_type TEXT NOT NULL,
    hash TEXT NOT NULL, prev_hash TEXT NOT NULL, ts_utc TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (source_id, seq));
CREATE TABLE IF NOT EXISTS organs (
    source_id TEXT NOT NULL, organ_id TEXT PRIMARY KEY, name TEXT, repository TEXT,
    commit_sha TEXT);
CREATE TABLE IF NOT EXISTS organ_capabilities (
    source_id TEXT NOT NULL, organ_id TEXT NOT NULL, capability_id TEXT NOT NULL,
    lifecycle TEXT, implementation_path TEXT, PRIMARY KEY (organ_id, capability_id));
CREATE TABLE IF NOT EXISTS contract_edges (
    source_id TEXT NOT NULL, organ_id TEXT NOT NULL, capability_id TEXT NOT NULL,
    contract TEXT NOT NULL, direction TEXT NOT NULL CHECK (direction IN ('produces','consumes')));
CREATE TABLE IF NOT EXISTS implementations (
    source_id TEXT NOT NULL, capability TEXT NOT NULL, implementation_id TEXT NOT NULL,
    lifecycle TEXT, origin TEXT, evidence TEXT, PRIMARY KEY (capability, implementation_id));
CREATE TABLE IF NOT EXISTS routing_decisions (
    source_id TEXT NOT NULL, n INTEGER NOT NULL, capability TEXT, chosen TEXT, origin TEXT,
    reason TEXT, at TEXT, PRIMARY KEY (source_id, n));
CREATE TABLE IF NOT EXISTS versions (
    source_id TEXT NOT NULL, sha TEXT PRIMARY KEY, kind TEXT, name TEXT, reason TEXT,
    author TEXT, parent TEXT, rollback_target TEXT, evidence TEXT);
"""

_TABLES = ("ledger_records", "organs", "organ_capabilities", "contract_edges",
           "implementations", "routing_decisions", "versions")


def _digest(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


class StateFabric:
    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        self._readers: dict[str, tuple[str, str, object]] = {}

    # -- source registration (read-only readers; the fabric never writes back) --
    def add_ledger(self, source_id: str, path: str, constitution_hash: str | None = None) -> None:
        """Ledgers are verified with main's ``EvidenceLedger`` (full hash recomputation).

        With no expected ``constitution_hash`` the file's own genesis anchors it:
        internal consistency is checked, the anchor itself is not.
        """
        self._readers[source_id] = ("ledger", path, (path, constitution_hash))

    def add_manifests(self, source_id: str, directory: str) -> None:
        self._readers[source_id] = ("manifests", directory, directory)

    def add_router(self, source_id: str, router) -> None:
        self._readers[source_id] = ("router", f"router:{id(router)}", router)

    def add_object_store(self, source_id: str, store, objects: list[tuple[str, str]]) -> None:
        self._readers[source_id] = ("versions", store.path, (store, objects))

    # -- reading sources ---------------------------------------------------------
    @staticmethod
    def _read(kind: str, handle) -> tuple[object, list[str]]:
        problems: list[str] = []
        if kind == "ledger":
            from provenance.ledger import EvidenceLedger
            path, anchor = handle
            with open(path, encoding="utf-8") as fh:
                recs = [json.loads(line) for line in fh if line.strip()]
            if anchor is None and recs:
                anchor = recs[0]["payload"].get("constitution_hash") or "unanchored"
            try:
                EvidenceLedger(anchor, path=path, read_only=True).close()
            except ValueError as exc:
                problems.append(str(exc))
            return recs, problems
        if kind == "manifests":
            data = {}
            for f in sorted(os.listdir(handle)):
                if f.endswith(".manifest.yaml"):
                    with open(os.path.join(handle, f), encoding="utf-8") as fh:
                        data[f] = yaml.safe_load(fh)
            return data, problems
        if kind == "router":
            return handle.describe(), problems
        store, objects = handle
        return [[v.__dict__ for v in store.history(k, n)] for k, n in objects], problems

    def _load(self, source_id: str, kind: str, data) -> int:
        x = self.db.execute
        for table in _TABLES:
            x(f"DELETE FROM {table} WHERE source_id = ?", (source_id,))
        n = 0
        if kind == "ledger":
            for r in data:
                x("INSERT INTO ledger_records VALUES (?,?,?,?,?,?,?)",
                  (source_id, r["seq"], r["record_type"], r["hash"], r["prev_hash"],
                   r["ts_utc"], json.dumps(r["payload"], sort_keys=True)))
                n += 1
        elif kind == "manifests":
            for m in data.values():
                oid = m["organ_id"]
                x("INSERT OR REPLACE INTO organs VALUES (?,?,?,?,?)",
                  (source_id, oid, m.get("name"), m.get("repository"),
                   (m.get("source") or {}).get("commit")))
                for c in m.get("capabilities", []):
                    x("INSERT OR REPLACE INTO organ_capabilities VALUES (?,?,?,?,?)",
                      (source_id, oid, c["capability_id"], c.get("lifecycle"),
                       c.get("implementation_path")))
                    for direction in ("produces", "consumes"):
                        for contract in c.get(direction) or []:
                            x("INSERT INTO contract_edges VALUES (?,?,?,?,?)",
                              (source_id, oid, c["capability_id"], contract, direction))
                n += 1
        elif kind == "router":
            for cap, impls in data["capabilities"].items():
                for i in impls:
                    x("INSERT OR REPLACE INTO implementations VALUES (?,?,?,?,?,?)",
                      (source_id, cap, i["implementation"], i["lifecycle"], i["origin"],
                       i["evidence"]))
                    n += 1
            for k, d in enumerate(data["decisions"]):
                x("INSERT INTO routing_decisions VALUES (?,?,?,?,?,?,?)",
                  (source_id, k, d["capability"], d["chosen"], d["origin_of_chosen"],
                   d["reason"], d["at"]))
                n += 1
        else:
            for chain in data:
                for v in chain:
                    x("INSERT OR REPLACE INTO versions VALUES (?,?,?,?,?,?,?,?,?)",
                      (source_id, v["sha"], v["kind"], v["name"], v["reason"], v["author"],
                       v["parent"], v["rollback_target"], json.dumps(list(v["evidence"]))))
                    n += 1
        return n

    # -- public operations -------------------------------------------------------
    def rebuild(self) -> dict:
        report = {}
        for sid, (kind, locator, handle) in self._readers.items():
            data, problems = self._read(kind, handle)
            rows = self._load(sid, kind, data)
            self.db.execute("INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?,datetime('now'))",
                            (sid, kind, locator, _digest(data), rows))
            report[sid] = {"rows": rows, "problems": problems}
        self.db.commit()
        return report

    def reconcile(self) -> dict:
        """Compare every source with what was materialized; report and repair drift."""
        drift = {}
        for sid, (kind, locator, handle) in self._readers.items():
            known = self.db.execute("SELECT digest FROM sources WHERE source_id=?",
                                    (sid,)).fetchone()
            try:
                data, problems = self._read(kind, handle)
            except (OSError, ValueError) as exc:
                drift[sid] = {"status": "vanished_or_unreadable", "error": repr(exc)}
                continue
            if problems:
                drift[sid] = {"status": "integrity_failure", "problems": problems}
            if known is None or known[0] != _digest(data):
                drift.setdefault(sid, {"status": "changed" if known else "new"})
                rows = self._load(sid, kind, data)
                self.db.execute(
                    "INSERT OR REPLACE INTO sources VALUES (?,?,?,?,?,datetime('now'))",
                    (sid, kind, locator, _digest(data), rows))
        self.db.commit()
        return drift

    def query(self, sql: str, params: tuple = ()) -> list[tuple]:
        if not sql.lstrip().lower().startswith(("select", "with")):
            raise PermissionError("the fabric is read-only to callers")
        return self.db.execute(sql, params).fetchall()
