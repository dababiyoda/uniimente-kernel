# Work Orders (`work_orders/`)

Every active engineering task across the UNIIMENTE / GREG 6-Station Production Line is represented by one machine-validated YAML file (`WO-XXXX.yaml`) following [`SCHEMA.yaml`](SCHEMA.yaml).

- **Inspect live status:** `python3 scripts/factory_boot.py --status`
- **Find next unclaimed task:** `python3 scripts/factory_boot.py --next-task --station S1`
- **Check file-lock collisions:** `python3 scripts/ci/check_work_order_locks.py --verify-all` (add `--base-ref origin/<base> --branch <head>` to verify a PR diff)
- **Check station independence:** `python3 scripts/ci/check_station_gate.py --verify-all` (add `--base-ref origin/<base> --branch <head> --min-station S5` for merge gate)
- **Search reusable work first:** `python3 scripts/alchemy_search.py "<topic>"`

Do not edit paths locked by another active `S2..S6` Work Order in the same repository. Stale `S2` locks (>24h idle) are flagged for clean handoff — branches are never deleted; `S3..S6` locks remain active while unmerged. Newly added (`A`), schema-valid, non-colliding `work_orders/WO-*.yaml` files are self-covering so contributors can open new Work Orders without locking the `work_orders/` directory. Founder-only paths (`constitution`, `authority`, `identity`, `policy/consequence_gate.py`, `governance/integrity/manifest.json`, `governance/integrity/founder-keys.json`, `.github/CODEOWNERS`, and anything Python could load instead of the Gate) are refused whatever the station or session names say. The only key is a founder signature over the exact new bytes (`python -m governance.integrity authorize`) that verifies with the founder keys already on the base branch.

**Release your lock:** after the merge, the owning branch sets its own order to `DONE` (with its reviewers), or back to `S1` to give the work up, without changing its scope. No order file is ever deleted. An order may not overlap a lock another branch holds on the base.

- **Legacy pre-Wave-1 PRs:** Open PRs created before Wave 1 (e.g., `#549`, `#551`) need a Work Order or an explicit founder grandfather exemption before passing Tier 1 diff gates; the gate itself is not weakened.
- **Fleet alignment PRs:** Merge the 13 fleet alignment PRs **after** `#577` lands and repoint their doc links from `factory/wave1-alignment-and-ci` to a permanent ref.
