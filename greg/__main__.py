import sys

if sys.version_info < (3, 11):   # stock macOS python3 is 3.9: fail with the fix, not a TypeError deep in an import
    sys.exit(f"GREG needs Python 3.11 or later; this is {sys.version.split()[0]} ({sys.executable}). "
             "Install one (brew install python@3.12, or python.org), then recreate the venv with it: "
             "see greg/FIRST_MISSION.md step 0.")


def _doctor_only(argv: list[str]) -> bool:
    """``doctor --chromebook`` (optionally after ``--home DIR``): the pre-install check runbook step 0 has the founder
    run with the system python3, before any dependency is installed. It must not import the CLI, whose import chain
    needs the installed dependencies (cryptography, rfc3161-client); greg.doctor needs only the standard library."""
    if argv[:1] == ["--home"]:
        argv = argv[2:]
    elif argv[:1] and argv[0].startswith("--home="):
        argv = argv[1:]
    return argv == ["doctor", "--chromebook"]


if _doctor_only(sys.argv[1:]):
    import json  # noqa: E402

    from greg.doctor import chromebook  # noqa: E402
    report = chromebook()
    print(json.dumps(report, indent=1))
    sys.exit(0 if report["ready_for_linux_service"] else 2)


def _stopped_run(argv: list[str]) -> bool:
    """``--home DIR run`` on a home with a STOP file, as the supervisor starts it. Standard library only: it is asked
    when the command line could not even be imported (a broken dependency after an upgrade)."""
    from pathlib import Path
    home, rest = (argv[1:2], argv[2:]) if argv[:1] == ["--home"] else \
        ([argv[0].partition("=")[2]], argv[1:]) if argv[:1] and argv[0].startswith("--home=") else ([], argv)
    return bool(home) and rest[:1] == ["run"] and "--clear-stop" not in rest and (Path(home[0]) / "STOP").exists()


try:
    from greg.cli import main  # noqa: E402
except Exception as exc:
    if not _stopped_run(sys.argv[1:]):
        raise
    import time
    print(f"greg: stopped (STOP file). GREG could not be loaded either: {type(exc).__name__}: {exc}", file=sys.stderr)
    time.sleep(1.5)      # longer than supervisord's startsecs (greg.service.START_SECONDS): a stop, not a failed start
    sys.exit(0)

sys.exit(main())
