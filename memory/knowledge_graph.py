"""Provenance-aware institutional knowledge graph (Final Build Order 4.15).

A projection of the State Fabric into typed nodes and edges in the same SQLite
database, queried with recursive CTEs — commodity SQL, no graph engine. Every
edge records the fabric source it came from, so any path the graph answers can
be traced back to a ledger record, manifest, router state or object version.

The graph is derived, never edited: ``project()`` rebuilds it from the fabric.
It answers questions; it grants nothing.

Node ids are ``<type>:<key>``. Edge relations used:
  Organ -offers-> Capability; Capability -produces/consumes-> Contract;
  Contract -consumed_by-> Organ; Capability -implemented_by-> Implementation;
  RoutingDecision -chose-> Implementation; Version -version_of-> Object;
  Version -derived_from-> Version; LedgerRecord -follows-> LedgerRecord;
  LedgerRecord -mentions-> Implementation (when its payload names one).
"""
from __future__ import annotations

import json

from memory.state_fabric import StateFabric

GRAPH_SCHEMA = """
CREATE TABLE IF NOT EXISTS kg_nodes (id TEXT PRIMARY KEY, type TEXT NOT NULL, label TEXT);
CREATE TABLE IF NOT EXISTS kg_edges (
    src TEXT NOT NULL, rel TEXT NOT NULL, dst TEXT NOT NULL, source_id TEXT NOT NULL,
    PRIMARY KEY (src, rel, dst, source_id));
CREATE INDEX IF NOT EXISTS kg_edges_src ON kg_edges(src);
"""


class KnowledgeGraph:
    def __init__(self, fabric: StateFabric) -> None:
        self.fabric = fabric
        self.db = fabric.db
        self.db.executescript(GRAPH_SCHEMA)

    def _node(self, nid: str, ntype: str, label: str | None = None) -> str:
        self.db.execute("INSERT OR IGNORE INTO kg_nodes VALUES (?,?,?)", (nid, ntype, label))
        return nid

    def _edge(self, src: str, rel: str, dst: str, source_id: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO kg_edges VALUES (?,?,?,?)",
                        (src, rel, dst, source_id))

    def project(self) -> dict:
        self.db.execute("DELETE FROM kg_edges")
        self.db.execute("DELETE FROM kg_nodes")
        q = self.db.execute
        for sid, oid, name in q("SELECT source_id, organ_id, name FROM organs").fetchall():
            self._node(f"Organ:{oid}", "Organ", name)
        for sid, oid, cap in q("SELECT source_id, organ_id, capability_id "
                               "FROM organ_capabilities").fetchall():
            self._edge(f"Organ:{oid}", "offers", self._node(f"Capability:{cap}", "Capability"), sid)
        for sid, oid, cap, contract, direction in q(
                "SELECT source_id, organ_id, capability_id, contract, direction "
                "FROM contract_edges").fetchall():
            c = self._node(f"Contract:{contract}", "Contract")
            self._edge(f"Capability:{cap}", direction, c, sid)
            if direction == "consumes":
                self._edge(c, "consumed_by", f"Organ:{oid}", sid)
        for sid, cap, impl, lifecycle in q("SELECT source_id, capability, implementation_id, "
                                           "lifecycle FROM implementations").fetchall():
            self._node(f"Capability:{cap}", "Capability")
            self._edge(f"Capability:{cap}", "implemented_by",
                       self._node(f"Implementation:{impl}", "Implementation", lifecycle), sid)
        for sid, n, cap, chosen in q("SELECT source_id, n, capability, chosen "
                                     "FROM routing_decisions").fetchall():
            d = self._node(f"RoutingDecision:{sid}:{n}", "RoutingDecision", cap)
            if chosen:
                self._edge(d, "chose", f"Implementation:{chosen}", sid)
        for sid, sha, kind, name, parent in q("SELECT source_id, sha, kind, name, parent "
                                              "FROM versions").fetchall():
            v = self._node(f"Version:{sha}", "Version", f"{kind}/{name}")
            self._edge(v, "version_of", self._node(f"Object:{kind}/{name}", "Object"), sid)
            if parent:
                self._edge(v, "derived_from", f"Version:{parent}", sid)
        impl_ids = {r[0] for r in q("SELECT implementation_id FROM implementations")}
        prev = {}
        for sid, seq, rtype, payload in q("SELECT source_id, seq, record_type, payload "
                                          "FROM ledger_records ORDER BY source_id, seq").fetchall():
            r = self._node(f"LedgerRecord:{sid}:{seq}", "LedgerRecord", rtype)
            if sid in prev:
                self._edge(r, "follows", prev[sid], sid)
            prev[sid] = r
            text = payload
            for impl in impl_ids:
                if json.dumps(impl) in text:
                    self._edge(r, "mentions", f"Implementation:{impl}", sid)
        self.db.commit()
        return {"nodes": q("SELECT count(*) FROM kg_nodes").fetchone()[0],
                "edges": q("SELECT count(*) FROM kg_edges").fetchone()[0]}

    def neighbors(self, node: str) -> list[tuple[str, str, str]]:
        return self.db.execute("SELECT rel, dst, source_id FROM kg_edges WHERE src=? "
                               "ORDER BY rel, dst", (node,)).fetchall()

    def path(self, src: str, dst: str, *, max_depth: int = 8) -> list[tuple[str, str, str]] | None:
        """Shortest directed path, with the provenance source of every hop."""
        rows = self.db.execute("""
            WITH RECURSIVE walk(node, trail, depth) AS (
                SELECT ?, json_array(), 0
                UNION ALL
                SELECT e.dst,
                       json_insert(w.trail, '$[#]', json_array(e.src, e.rel, e.dst, e.source_id)),
                       w.depth + 1
                FROM walk w JOIN kg_edges e ON e.src = w.node
                WHERE w.depth < ?
                  AND instr(w.trail, json_quote(e.dst)) = 0
            )
            SELECT trail FROM walk WHERE node = ? ORDER BY depth LIMIT 1
        """, (src, max_depth, dst)).fetchone()
        if rows is None:
            return None
        return [(s, rel, d, sid) for s, rel, d, sid in json.loads(rows[0])]
