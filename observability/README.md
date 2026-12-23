# observability

Is it healthy, as opposed to `provenance/`: why was this allowed.

`python -m observability STATE_DIR [metrics|traces|logs]` reads the ledger and
prints Prometheus text, one trace per action, or one log line per record. It
takes no lock, writes nothing and never prints a payload. Nothing collects,
stores or alerts on the output yet.

Tests: `tests/unit/test_observability.py`.
