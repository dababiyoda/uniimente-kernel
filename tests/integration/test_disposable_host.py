"""scripts/disposable_host.py: a destructive experiment cannot reach the machine it runs on, or it does not start.

The regression is the wipe of 2026-12-23 (docs/incidents/2026-12-23-shared-tmp-wipe.md): systemd ran in private
namespaces over a shared filesystem. Except for the last test, nothing here deletes anything but the launcher's own
sentinel files. The last test does the real thing, ``rm -rf`` of /tmp and of the source, so it runs only on a
throwaway CI runner (DISPOSABLE_HOST_REAL_WIPE=1, .github/workflows/disposable-host.yml), never on a contributor's
machine or container. Needs Linux and root; the workflow provides both and never skips.
"""
from __future__ import annotations

import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

from scripts import disposable_host as host

REQUIRED = os.environ.get("DISPOSABLE_HOST_REQUIRED") == "1"
pytestmark = pytest.mark.skipif(not REQUIRED and not (sys.platform.startswith("linux") and os.geteuid() == 0),
                                reason="needs Linux and root")


@pytest.fixture
def source(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    (project / "kept.txt").write_text("kept")
    return project


def traces() -> set[str]:
    places = (Path("/tmp"), Path("/var/tmp"), Path("/run"), Path("/etc"), Path("/var/lib"), Path.home())
    return ({str(p) for place in places for p in place.glob(".containment-sentinel-*")}
            | {str(p) for p in Path("/sys/fs/cgroup").glob("**/disposable-*")})


OTHERS: set[str] = set()


@pytest.fixture(autouse=True)
def others():
    """Another launcher may be running on this machine: its traces are not this test's."""
    OTHERS.clear()
    OTHERS.update(traces())


def left_behind() -> list[str]:
    """What this test's launcher left: sentinel files and control groups."""
    return sorted(traces() - OTHERS)


def test_writes_stay_inside_and_the_source_is_only_a_copy(source, tmp_path):
    marker = Path("/tmp") / f"{tmp_path.name}-inside"
    report = host.run(["sh", "-c", f"cat kept.txt && echo changed > kept.txt && echo x > {marker} && exit 7"],
                      source=source)
    assert report["exit_code"] == 7
    assert report["containment"] == {"probed": True, "reached": [], "sentinels": 7, "sentinels_damaged": []}
    assert report["sentinels_damaged_after"] == [] and left_behind() == []
    assert (source / "kept.txt").read_text() == "kept" and not marker.exists()


def test_the_incident_a_shared_tmp_is_refused_before_the_experiment_starts(source, tmp_path):
    """The 2026-12-23 fault, recreated: private namespaces, but /tmp is the machine's own."""
    ran = source / "ran"
    views = host.VIEWS + "mkdir /mnt/shared; mount --bind /tmp /mnt/shared\n"
    setup = host.SETUP.replace('mkdir "$R/run/old"', 'mount --bind /mnt/shared "$R/tmp"\nmkdir "$R/run/old"')
    assert setup != host.SETUP
    with pytest.raises(host.Refused, match="did not hold") as refusal:
        host.run(["touch", str(ran)], source=source, views=views, setup=setup)
    assert "/tmp/.containment-sentinel-" in str(refusal.value)
    assert not ran.exists() and left_behind() == []


@pytest.mark.parametrize("change,reached", [
    (lambda s: s.replace(' irq bus', '').replace('for p in sys sysrq-trigger', 'for p in none'), "could change /proc/sys"),
    (lambda s: s.replace('sysfs -o ro sysfs', 'sysfs sysfs'), "could change /sys"),
    (lambda s: s.replace("set -eu", "set -eu; false", 1), '"probed": false'),
])
def test_each_missing_wall_is_noticed(source, change, reached):
    setup = change(host.SETUP)
    assert setup != host.SETUP
    with pytest.raises(host.Refused) as refusal:
        host.run(["true"], source=source, setup=setup)
    assert reached in str(refusal.value)


def test_a_writable_view_of_the_machines_own_root_is_refused(source):
    """/etc and /var/lib are not hidden by a tmpfs, so only the copy-on-write root protects them."""
    views = host.VIEWS.replace("; mount -o remount,bind,ro /mnt/root", "")
    setup = host.SETUP.replace("mount -t overlay overlay -o lowerdir=/mnt/root,upperdir=up,workdir=work,userxattr root",
                               "mount --bind /mnt/root root")
    assert views != host.VIEWS and setup != host.SETUP
    with pytest.raises(host.Refused, match="sentinels_damaged.*/etc/.containment-sentinel"):
        host.run(["true"], source=source, views=views, setup=setup)
    assert left_behind() == []


def test_secrets_processes_and_the_network_are_out_of_sight(source, monkeypatch):
    monkeypatch.setenv("SOME_TOKEN", "outside-secret")
    report = host.run(["sh", "-c", "env | grep -q outside-secret && exit 1; [ -z \"$(ls -A /root)\" ] || exit 2; "
                       "[ $(ls -d /proc/[0-9]* | wc -l) -lt 6 ] || exit 3; "
                       "[ $(ls /sys/class/net) = lo ] || exit 4; ls /dev | grep -qE '^(sd|vd|nvme|loop)' && exit 5; "
                       "exit 0"], source=source)
    assert report["exit_code"] == 0


def test_memory_process_and_time_limits_end_the_experiment(source):
    hog = "x = []\nwhile True: x.append(bytearray(8 << 20))"
    assert host.run(["python3", "-c", hog], source=source, memory=256 << 20)["exit_code"] not in (0, host.TIMED_OUT)
    forks = "for i in $(seq 200); do sleep 5 & done 2>/dev/null; [ $(ls -d /proc/[0-9]* | wc -l) -lt 64 ]"
    assert host.run(["bash", "-c", forks], source=source, tasks=64)["exit_code"] != 1
    assert host.run(["sleep", "60"], source=source, timeout=1)["exit_code"] == host.TIMED_OUT


@pytest.mark.parametrize("shared", ["/", "/tmp", "/home", "/home/someone"])
def test_a_shared_directory_is_never_the_source(shared):
    with pytest.raises(host.Refused, match="shared or home directory"):
        host.run(["true"], source=Path(shared))


def test_systemd_boots_inside_and_the_machine_keeps_its_tmp(source):
    """What the incident was trying to do."""
    if not REQUIRED and not Path("/lib/systemd/systemd").exists():
        pytest.skip("no systemd here")
    report = host.run(["sh", "-c", "systemctl is-active user@0.service && systemctl --user show-environment >/dev/null "
                       "&& cat kept.txt && echo changed > kept.txt && echo x > new.txt"],
                      source=source, systemd=True, timeout=90)
    assert report["exit_code"] == 0 and report["sentinels_damaged_after"] == []
    assert (source / "kept.txt").read_text() == "kept" and not (source / "new.txt").exists()


def test_a_command_beside_systemd_is_held_to_the_same_limits(source):
    """Entering the namespaces is not entering the limits (review of 2026-12-23)."""
    if not REQUIRED and not Path("/lib/systemd/systemd").exists():
        pytest.skip("no systemd here")
    hog = "x = []\nwhile True: x.append(bytearray(8 << 20))"
    report = host.run(["python3", "-c", hog], source=source, systemd=True, memory=512 << 20, timeout=60)
    assert report["exit_code"] not in (0, host.TIMED_OUT)
    assert left_behind() == []


@pytest.mark.parametrize("ending", [signal.SIGTERM, signal.SIGKILL])
def test_ending_the_launcher_ends_the_experiment(source, ending):
    mark = f"9{os.getpid()}{int(ending)}"                              # a sleep length no other process has
    launcher = subprocess.Popen([sys.executable, host.__file__, "--source", str(source), "--", "sleep", mark],
                                stderr=subprocess.DEVNULL)
    running = lambda: subprocess.run(["pgrep", "-xf", f"sleep {mark}"], capture_output=True).returncode == 0
    until(running)
    launcher.send_signal(ending)
    launcher.wait(20)
    until(lambda: not running())
    if ending == signal.SIGTERM:                                       # after SIGKILL nobody is left to tidy up
        assert left_behind() == []
    for path in map(Path, left_behind()):
        host.release([path]) if path.is_dir() else path.unlink()


def until(condition, seconds=20):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.1)


@pytest.mark.skipif(os.environ.get("DISPOSABLE_HOST_REAL_WIPE") != "1", reason="only on a throwaway CI runner")
def test_a_real_wipe_inside_leaves_the_machine_alone(source):
    before = {p: sorted(os.listdir(p)) for p in ("/var/tmp", "/etc", str(source))}
    report = host.run(["sh", "-c", f"rm -rf /tmp/* /var/tmp/* /etc {source}/*; ls {source} | wc -l"], source=source)
    assert report["exit_code"] == 0 and report["sentinels_damaged_after"] == []
    assert {p: sorted(os.listdir(p)) for p in before} == before
    assert subprocess.run(["test", "-f", str(source / "kept.txt")]).returncode == 0
