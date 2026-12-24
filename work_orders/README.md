# Work Orders (`work_orders/`)

Every active engineering task across the UNIIMENTE / GREG 6-Station Production Line is represented by one machine-validated YAML file (`WO-XXXX.yaml`) following [`SCHEMA.yaml`](SCHEMA.yaml).

- **Inspect live status:** `python3 scripts/factory_boot.py --status`
- **Find next unclaimed task:** `python3 scripts/factory_boot.py --next-task --station S1`
- **Check file-lock collisions:** `python3 scripts/ci/check_work_order_locks.py --verify-all` (add `--base-ref origin/<base> --branch <head>` to verify a PR diff)
- **Check station independence:** `python3 scripts/ci/check_station_gate.py --verify-all` (add `--base-ref origin/<base> --branch <head> --min-station S5` for merge gate)
- **Search reusable work first:** `python3 scripts/alchemy_search.py "<topic>"`

Do not edit paths locked by another active `S2` Work Order in the same repository. Stale locks (>24h idle) are flagged for clean handoff — branches are never deleted.
