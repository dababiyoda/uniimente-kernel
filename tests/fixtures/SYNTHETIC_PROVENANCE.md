# Synthetic wire fixtures

`synthetic_wire_opportunity_packet.json` and `synthetic_wire_venture_assessment.json`
replace fixtures removed from `main` on 2026-09-17 (04b1b7e3, following the
2026-09-13 founder directive removing a venture and its scenario copies).

They keep the wire-protocol v1.1 *structure* — every field, the seven
adversarial cases, `requires_human_approval: true` — so Bridge A's composition
tests still exercise the real contract. Every venture-specific string is replaced
with synthetic text, and a generation check refuses the removed venture's
vocabulary. They describe no real market, customer or venture.
