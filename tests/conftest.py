"""A throwaway PostgreSQL server for the transport tests.

Unix socket only, in a temporary directory, removed afterwards. Skipped where
the server binaries are absent; CI's runner image has them.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import tempfile
import uuid

import pytest


@pytest.fixture(scope="session")
def _postgres_server():
    psycopg = pytest.importorskip("psycopg")
    bins = sorted(glob.glob("/usr/lib/postgresql/*/bin/pg_ctl"))
    pg_ctl = shutil.which("pg_ctl") or (bins[-1] if bins else None)
    if pg_ctl is None:
        pytest.skip("no PostgreSQL server binaries on this machine")
    bindir = os.path.dirname(pg_ctl)
    # Short path: a unix socket path is limited to about 100 bytes.
    root = tempfile.mkdtemp(prefix="pg-", dir="/tmp")
    prefix = []
    if os.geteuid() == 0:                 # the server refuses to run as root
        shutil.chown(root, "postgres")
        prefix = ["runuser", "-u", "postgres", "--"]
    data = os.path.join(root, "data")

    def run(*cmd):
        subprocess.run([*prefix, *cmd], check=True, cwd="/", timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        run(os.path.join(bindir, "initdb"), "-D", data, "-U", "t", "-A", "trust", "-N")
        run(pg_ctl, "-D", data, "-w", "-l", os.path.join(root, "log"),
            "-o", f"-c listen_addresses='' -k {root}", "start")
        try:
            yield psycopg, root
        finally:
            run(pg_ctl, "-D", data, "-m", "immediate", "-w", "stop")
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def postgres(_postgres_server):
    """`connect()` for a fresh, empty database."""
    psycopg, root = _postgres_server
    name = "t" + uuid.uuid4().hex
    with psycopg.connect(host=root, user="t", dbname="postgres", autocommit=True) as db:
        db.execute(f"CREATE DATABASE {name}")
    return lambda: psycopg.connect(host=root, user="t", dbname=name)
