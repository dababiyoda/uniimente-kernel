"""The runbook's signed commands work as written on the body install.sh creates.

Found rehearsing CHROMEBOOK_FIRST_MISSION.md on the installed body: the N3 and N6 commands omit
--key, and the CLI then asked for a passphrase and died with a TypeError; the N4 and N7 commands
named ~/greg-founder.pem while install.sh writes ~/.greg-founder.pem. Every signed step after N2
failed as written. Now every signed runbook step names --key with the installer's path, a missing or
unnamed key is one plain line before any passphrase prompt (the candidate's rule, kept over #168's default).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

from greg import cli
from tests.greg_fixtures import make_body

ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = ROOT / "greg" / "CHROMEBOOK_FIRST_MISSION.md"
PRACTICE = ROOT / "greg" / "CHROMEBOOK_PRACTICE_RUNS.md"       # run whole by tests/integration/test_greg_practice_runs.py


def installer_key() -> str:
    [path] = re.findall(r'^KEY="\$HOME/([^"]+)"', (ROOT / "greg/chromebook/install.sh").read_text(), re.M)
    return "~/" + path


def steps(text: str) -> list[tuple[str, str | None]]:
    """A runbook section as (command box, the box it promises or None), in reading order: a ```text box belongs to
    the ```bash box before it."""
    found: list[tuple[str, str | None]] = []
    for kind, box in re.findall(r"^```(bash|text)\n(.*?)^```$", text, re.S | re.M):
        if kind == "bash":
            found.append((box, None))
        else:
            assert found and found[-1][1] is None, f"a promised result without its command: {box!r}"
            found[-1] = (found[-1][0], box)
    return found


def section(text: str, heading: str) -> str:
    """One ``## heading`` section, up to the next one."""
    [body] = re.findall(rf"^## {re.escape(heading)}.*?$(.*?)(?=^## |\Z)", text, re.S | re.M)
    return body


def greg_cli(user_home, body_home, *args):
    return subprocess.run([sys.executable, "-m", "greg", "--home", str(body_home), *args], text=True, input="",
                          capture_output=True, cwd=ROOT, timeout=60,
                          env={**os.environ, "PYTHONPATH": str(ROOT), "HOME": str(user_home)})


def test_every_key_path_in_the_runbook_is_the_one_install_sh_writes():
    expected = installer_key()
    assert cli.DEFAULT_FOUNDER_KEY == expected
    text = RUNBOOK.read_text()
    named = re.findall(r"--key\s+([^\s`]+)", text)
    # One deliberate exception: the rotation recovery for an enrolled unprotected key makes a second key beside the
    # installer's, named <installer key>.protected, and only inside "A key you cannot open".
    rotated = expected + ".protected"
    assert named and set(named) <= {expected, rotated} and expected in named, sorted(set(named))
    start = text.index("A key you cannot open")
    end = text.find("\n#", start + 1)
    section = text[start:end if end != -1 else len(text)]
    assert rotated not in text[:start] + text[start + len(section):], "the rotation key escaped its section"


def test_a_signed_command_names_its_key_and_a_missing_key_is_one_line(tmp_path):
    """Joined with the candidate (founder decision recorded on the merge): a signing command signs only with the key
    file it names. #168 (1dfef4e1) signed with ~/.greg-founder.pem when --key was absent; the candidate refuses in
    one line naming that path, and the runbook names --key on every signed step (the test above), so the runbook
    still works as written. Both lineages' fixes hold: no traceback, nothing signed or dropped without a usable key."""
    body_home, *_ = make_body(tmp_path)
    user = tmp_path / "user"
    user.mkdir()
    draft = tmp_path / "data" / "draft.md"
    draft.write_text("a short draft\n")
    args = ("mission", "new", "word-limit", "--file", str(draft), "--max-words", "50", "--no-passphrase")

    unnamed = greg_cli(user, body_home, *args)
    assert unnamed.returncode == 2 and "Traceback" not in unnamed.stderr
    assert unnamed.stderr.strip().count("\n") == 0 and "add --key ~/.greg-founder.pem" in unnamed.stderr
    named = (*args, "--key", "~/.greg-founder.pem")
    missing = greg_cli(user, body_home, *named)
    assert missing.returncode == 2 and "Traceback" not in missing.stderr
    assert missing.stderr.strip() == ("greg: no founder key file at ~/.greg-founder.pem; "
                                      "the installer creates ~/.greg-founder.pem")
    assert not list((body_home / "inbox").glob("*.json"))                   # nothing signed, nothing dropped

    shutil.copy(tmp_path / "founder.pem", user / ".greg-founder.pem")
    os.chmod(user / ".greg-founder.pem", 0o600)
    still_unnamed = greg_cli(user, body_home, *args)                       # the key exists; it is still not named
    assert still_unnamed.returncode == 2 and not list((body_home / "inbox").glob("*.json"))
    signed = greg_cli(user, body_home, *named)                             # the runbook's form: --key named
    assert signed.returncode == 0, signed.stderr
    [dropped] = list((body_home / "inbox").glob("*.json"))
    assert json.loads(dropped.read_text())["kind"] == "MISSION"


def test_step_2_keeps_the_report_that_judges_its_own_closure():
    """C4: step 2 once kept `greg acceptance`, which judges only the step-4 First Mission and read NOT_YET even after a
    founder-tier N1 closure. Step 2 keeps `greg vepmc` (the N1 judge); `greg acceptance` runs after step 4."""
    text = RUNBOOK.read_text()
    step2 = text[text.index("## 2. Run and judge one bounded mission"):text.index("## After the first closure")]
    fenced = "\n".join(re.findall(r"```bash\n(.*?)```", step2, re.S))
    assert "greg vepmc > ~/GREG/vepmc.json" in fenced and "greg acceptance" not in fenced
    assert text.index("## 4. The Founder's First Mission") < text.index("```bash\ngreg acceptance\n```")


def test_every_signed_practice_command_names_the_installers_key_and_the_first_runbook_links_the_page():
    text = PRACTICE.read_text()
    assert set(re.findall(r"--key\s+([^\s`]+)", text)) == {installer_key()}
    assert f"]({PRACTICE.name})" in RUNBOOK.read_text() and f"]({RUNBOOK.name})" in text
    signed = re.compile(r"\bgreg (pause|resume|accept|decide|critique|lifecycle|mission new|gravity authorize)\b")
    commands = [line for box, _ in steps(text) for line in box.splitlines()]
    assert commands and all("--key" in line for line in commands if signed.search(line))
    # Every other box only looks, waits, hands GREG data or runs the practice tools: no command hides outside a rule.
    rest = [line for line in commands if "--key" not in line]
    known = re.compile(r"(greg (status|decisions --short|vepmc|morning|gravity goals|gravity evidence)\b|ls |cat |sleep \d+$"
                       r"|mkdir -p |cp |echo .* (\| greg intake |> ~/\.uniimente/)|~/src/greg-practice/interrupt-greg$)")
    assert [line for line in rest if not known.match(line)] == []
