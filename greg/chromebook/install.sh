#!/usr/bin/env bash
# One command from a fresh clone to a designated, supervised GREG Body 1 inside
# ChromeOS's Linux environment (Crostini).
#
#   git clone -b claude/greg-full-machine-completion-whgiee https://github.com/dababiyoda/uniimente-kernel
#   cd uniimente-kernel && bash greg/chromebook/install.sh
#
# It only composes existing greg commands (doctor, init, founder keygen/enroll,
# service install, body designate). Re-running preserves the body's identity,
# history, enrollment and designation; it refreshes the wrapper and service files.
# It never handles your passphrase (greg asks for it directly), never
# uses sudo, and grants GREG no capability or permission. Designation names this
# machine as your first body; it is accepted by the running body, not by this script.
#
# It also installs GREG's open-source reasoning engines (Z3, OR-Tools, SciPy, NetworkX,
# SymPy; about 550 MB, binary wheels only). That step is best-effort: if this machine has
# no wheel for an engine, Body 1 is still created, `greg doctor --chromebook` lists what is
# missing, and GREG asks before any function needs it. Skip it with --no-engines. GREG
# itself never installs or downloads anything; this script runs only when you run it.
#
# Ported mechanisms (INTENT-2026-09-30-DEVELOPMENTAL-INHERITANCE): Python 3.11+
# selection and a durable greg command come from the Mac runbook repairs in PR #122
# (commit ea95ebb); the command is a wrapper on PATH instead of a shell alias.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
GREG_HOME_DIR="${GREG_HOME:-$HOME/.uniimente/greg}"
VENV="$HOME/.uniimente/venv"
KEY="$HOME/.greg-founder.pem"
BIN_DIR="$HOME/.local/bin"
READ_ROOT="$HOME/src"
DELIVER_ROOT="$HOME/GREG"
PYTHON_CHOICE=""
SERVICE="yes"
SKIP_DEPS=0
NO_PASSPHRASE=0
ALLOW_OTHER_LINUX=0
ENGINES=1
CONFINE=1

usage() {
  cat <<'EOF'
Usage: bash greg/chromebook/install.sh [options]
  --home DIR            body home (default ~/.uniimente/greg)
  --venv DIR            virtual environment (default ~/.uniimente/venv)
  --key FILE            founder key file (default ~/.greg-founder.pem)
  --bin-dir DIR         where the greg command is written (default ~/.local/bin)
  --read-root DIR       folder GREG may read (default ~/src)
  --deliver-root DIR    folder GREG delivers into (default ~/GREG)
  --python PATH         a specific Python 3.11+ interpreter
  --no-service          do not install/enable the systemd user service (development only)
  --skip-deps           use the chosen interpreter as is, no venv or pip (development only)
  --no-engines          skip the open-source reasoning engines (Z3, OR-Tools, SciPy, NetworkX, SymPy)
  --no-confined-egress  do not confine GREG's network behind its egress relay (on by default when this machine can)
  --no-passphrase       UNPROTECTED founder key (tests only; never for Alfonso's key)
  --allow-other-linux   run outside ChromeOS Linux (the body will not be your Chromebook)
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --home) GREG_HOME_DIR="$2"; shift 2 ;;
    --venv) VENV="$2"; shift 2 ;;
    --key) KEY="$2"; shift 2 ;;
    --bin-dir) BIN_DIR="$2"; shift 2 ;;
    --read-root) READ_ROOT="$2"; shift 2 ;;
    --deliver-root) DELIVER_ROOT="$2"; shift 2 ;;
    --python) PYTHON_CHOICE="$2"; shift 2 ;;
    --no-service) SERVICE="no"; shift ;;
    --skip-deps) SKIP_DEPS=1; shift ;;
    --no-engines) ENGINES=0; shift ;;
    --no-confined-egress) CONFINE=0; shift ;;
    --no-passphrase) NO_PASSPHRASE=1; shift ;;
    --allow-other-linux) ALLOW_OTHER_LINUX=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1" >&2; usage >&2; exit 64 ;;
  esac
done

step() { printf '\n== %s\n' "$*"; }
fail() { printf 'STOP: %s\n' "$1" >&2; exit "${2:-1}"; }

# The body's evidence ledger must live where this machine's view of its file is the file. On a shared or network
# folder (ChromeOS's /mnt/chromeos is 9p or virtio-fs, a FUSE filesystem; also NFS, SMB and cluster filesystems)
# Linux can keep using its cached copy after the other side replaces or deletes the file, so evidence GREG recorded
# could vanish without notice. The filesystem types are statfs's, the list greg/body.py refuses (greg init does too).
FS_DIR="$GREG_HOME_DIR"
case "$FS_DIR" in "~") FS_DIR="$HOME" ;; "~/"*) FS_DIR="$HOME/${FS_DIR#"~/"}" ;; esac   # as greg expands it
case "$FS_DIR" in /*) ;; *) FS_DIR="$PWD/$FS_DIR" ;; esac
while [ "$FS_DIR" != / ] && [ ! -e "$FS_DIR" ]; do FS_DIR="$(dirname "$FS_DIR")"; done
case "$(stat -f -c %t "$FS_DIR" 2>/dev/null || true)" in
  1021997) FS_NAME="9p" ;;
  65735546) FS_NAME="FUSE: virtio-fs, sshfs and the like" ;;
  6969) FS_NAME="NFS" ;;
  517b) FS_NAME="SMB" ;;
  ff534d42) FS_NAME="CIFS" ;;
  fe534d42) FS_NAME="SMB2" ;;
  c36400) FS_NAME="Ceph" ;;
  5346414f) FS_NAME="AFS" ;;
  6b414653) FS_NAME="kAFS" ;;
  bd00bd0) FS_NAME="Lustre" ;;
  1161970) FS_NAME="GFS2" ;;
  7461636f) FS_NAME="OCFS2" ;;
  73757245) FS_NAME="Coda" ;;
  20030528) FS_NAME="OrangeFS" ;;
  *) FS_NAME="" ;;
esac
[ -z "$FS_NAME" ] || fail "The body home $GREG_HOME_DIR is on a shared or network filesystem ($FS_NAME). Keep it on this machine's own disk, inside Linux files (the default is ~/.uniimente/greg)." 15

step "1/8 This is ChromeOS Linux"
[ "$(uname -s)" = "Linux" ] || fail "GREG Body 1 runs inside ChromeOS's Linux environment (Settings > About ChromeOS > Developers)." 10
if [ -e /dev/.cros_milestone ] || [ -d /opt/google/cros-containers ]; then
  echo "ChromeOS Linux environment detected."
elif [ "$ALLOW_OTHER_LINUX" = 1 ]; then
  echo "WARNING: not ChromeOS Linux. This body can run missions, but it is not your Chromebook."
else
  fail "No ChromeOS Linux markers found. On the Chromebook, turn on Linux in Settings > About ChromeOS > Developers. For another Linux machine pass --allow-other-linux." 10
fi

step "2/8 Python 3.11+ and git"
PY=""
for candidate in "$PYTHON_CHOICE" python3.13 python3.12 python3.11 python3; do
  [ -n "$candidate" ] || continue
  if command -v "$candidate" >/dev/null 2>&1 \
     && "$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1; then
    PY="$(command -v "$candidate")"; break
  fi
done
[ -n "$PY" ] || fail "No Python 3.11+ found. In the Linux terminal: sudo apt install -y python3 python3-venv git" 11
command -v git >/dev/null 2>&1 || fail "git is missing. In the Linux terminal: sudo apt install -y git" 11
echo "Using $PY ($("$PY" -c 'import sys; print(sys.version.split()[0])'))"
# The acceptance report binds to this commit (greg acceptance: code.commit); the review candidate is named in
# greg/chromebook/REVIEW_BRANCH.
CODE_COMMIT="$(git -C "$REPO" -c core.fsmonitor=false rev-parse HEAD 2>/dev/null || echo unknown)"
CODE_BRANCH="$(git -C "$REPO" -c core.fsmonitor=false rev-parse --abbrev-ref HEAD 2>/dev/null || echo unknown)"
REVIEW_BRANCH="$(cat "$REPO/greg/chromebook/REVIEW_BRANCH" 2>/dev/null || echo unknown)"
echo "Installing code $CODE_COMMIT (branch $CODE_BRANCH)."
[ "$CODE_BRANCH" = "$REVIEW_BRANCH" ] || echo "NOTE: the review candidate is $REVIEW_BRANCH; this checkout is $CODE_BRANCH."

step "3/8 Environment"
if [ "$SKIP_DEPS" = 1 ]; then
  GREG_PY="$PY"
  echo "Skipping venv and dependency install (--skip-deps)."
else
  "$PY" -c 'import ensurepip' >/dev/null 2>&1 || fail "Python venv support is missing. In the Linux terminal: sudo apt install -y python3-venv" 12
  [ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --quiet --upgrade pip
  "$VENV/bin/python" -m pip install --quiet -r "$REPO/requirements-dev.txt"
  GREG_PY="$VENV/bin/python"
  if [ "$ENGINES" = 1 ]; then
    # Binary wheels only: never compile an engine on the Chromebook. A failure never stops Body 1.
    # One pip call per engine, every call under the same pins: a machine with no wheel for one engine still gets
    # all the others. (One call for all of them installed none on an ARM Chromebook: the pinned Z3's Linux ARM64
    # wheel needs glibc 2.38, and Debian 12, ChromeOS Linux's base, has 2.36. PyPI files, checked 2026-10-28.)
    PINS="$(mktemp)"
    "$VENV/bin/python" - "$REPO/requirements-cognition.txt" > "$PINS" <<'PY'
import sys
from pathlib import Path

def specs(path):
    for raw in Path(path).read_text().splitlines():
        line = raw.split("#", 1)[0].strip()
        if line.startswith("-r "):
            yield from specs(Path(path).parent / line[3:].strip())
        elif line:
            yield line

print("\n".join(specs(sys.argv[1])))
PY
    MISSED=()
    while IFS= read -r spec; do
      [ -n "$spec" ] || continue
      if ! WHY="$("$VENV/bin/python" -m pip install --quiet --only-binary=:all: -c "$PINS" "$spec" 2>&1)"; then
        MISSED+=("$spec")
        echo "  not installed: $spec ($(printf '%s\n' "$WHY" | grep -v '^\s*$' | tail -n 1 | cut -c1-160))"
      fi
    done < "$PINS"
    rm -f "$PINS"
    if [ "${#MISSED[@]}" -eq 0 ]; then
      echo "Open-source reasoning engines installed (Z3, OR-Tools, SciPy, NetworkX, SymPy)."
    else
      echo "WARNING: ${#MISSED[@]} reasoning engine requirement(s) did not install: ${MISSED[*]}. Every other engine did."
      echo "Body 1 continues; 'greg doctor --chromebook' lists what is missing and why, and GREG asks before a function needs it."
    fi
  else
    echo "Skipping the open-source reasoning engines (--no-engines)."
  fi
fi

step "4/8 The greg command"
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/greg" <<EOF
#!/bin/sh
# Written by greg/chromebook/install.sh. Runs GREG from $REPO for the body at $GREG_HOME_DIR.
export PYTHONPATH="$REPO\${PYTHONPATH:+:\$PYTHONPATH}"
exec "$GREG_PY" -m greg --home "$GREG_HOME_DIR" "\$@"
EOF
chmod 755 "$BIN_DIR/greg"
GREG="$BIN_DIR/greg"
case ":$PATH:" in
  *":$BIN_DIR:"*) echo "greg is on your PATH." ;;
  *) echo "Wrote $GREG. Open a new terminal (or run: export PATH=\"$BIN_DIR:\$PATH\") to use 'greg'." ;;
esac

step "5/8 Prerequisite check (greg doctor --chromebook)"
DOCTOR="$("$GREG" doctor --chromebook || true)"
MISSING="$(printf '%s' "$DOCTOR" | "$GREG_PY" -c 'import json,sys; print(" ".join(json.load(sys.stdin).get("missing", [])))')"
if [ "$SERVICE" = "no" ]; then
  MISSING="$(printf '%s\n' $MISSING | grep -v -e '^systemctl_available$' -e '^user_service_available$' | tr '\n' ' ' || true)"
fi
MISSING="$(echo "$MISSING" | xargs || true)"
if [ -n "$MISSING" ]; then
  printf '%s\n' "$DOCTOR"
  fail "Missing prerequisites: $MISSING" 13
fi
echo "Ready."
printf '%s' "$DOCTOR" | "$GREG_PY" -c 'import json,sys; e=json.load(sys.stdin).get("engines",{}); print("Reasoning engines present: %s of %s%s" % (e.get("present"), e.get("total"), (" (missing: " + ", ".join(e.get("missing", [])) + ")") if e.get("missing") else ""))' || true

printf '%s' "$DOCTOR" | "$GREG_PY" -c 'import json,sys; a=json.load(sys.stdin).get("acceptance_isolation", {}); a.get("code_missions_can_close", True) or print("WARNING: %s (%s)." % (a["effect"], a["why"]))' || true

step "6/8 Body"
mkdir -p "$READ_ROOT" "$DELIVER_ROOT"
# #26: GREG's network is confined behind its egress relay whenever this machine can do it (doctor probe).
CONFINABLE="$(printf '%s' "$DOCTOR" | "$GREG_PY" -c 'import json,sys; print(1 if json.load(sys.stdin).get("confined_egress", {}).get("available") else 0)' || echo 0)"
INIT_FLAGS=()
if [ "$CONFINE" = 1 ] && [ "$CONFINABLE" = 1 ]; then INIT_FLAGS+=(--confined-egress); fi
if [ -f "$GREG_HOME_DIR/body.json" ]; then
  echo "A body already exists at $GREG_HOME_DIR; keeping it."
else
  "$GREG" init --read-root "$READ_ROOT" --deliver-root "$DELIVER_ROOT" "${INIT_FLAGS[@]}" >/dev/null
  echo "Created a body at $GREG_HOME_DIR (reads $READ_ROOT, delivers into $DELIVER_ROOT)."
  if [ "${#INIT_FLAGS[@]}" -gt 0 ]; then
    echo "Network: confined. Every connection GREG makes is decided by its egress relay and journaled."
  elif [ "$CONFINE" = 1 ]; then
    printf '%s' "$DOCTOR" | "$GREG_PY" -c 'import json,sys; e=json.load(sys.stdin).get("confined_egress", {}); print("WARNING: this machine cannot confine GREG'"'"'s network (%s). The body runs unconfined; to fix: %s, then create the body again." % (e.get("why"), e.get("fix")))' || true
  else
    echo "Network confinement skipped (--no-confined-egress)."
  fi
fi

status_field() {  # $1: python expression over the status dict
  "$GREG" status 2>/dev/null | "$GREG_PY" -c "import json,sys; s=json.load(sys.stdin); print($1)" 2>/dev/null || true
}

step "7/8 Your founder key"
KEYGEN_FLAGS=()
[ "$NO_PASSPHRASE" = 1 ] && KEYGEN_FLAGS+=(--no-passphrase) && echo "WARNING: --no-passphrase leaves the key unprotected (tests only)."
# The public key is derived from the actual signing key (#138 b8a0ccd); a companion .pub that names another
# key, or a key that is not this body's currently enrolled founder key, stops before service or designation.
# Order matters: a key is proven to open with your passphrase before it is enrolled, and a body that already has an
# enrolled key never gets a new key file written next to it.
ENROLLED="$(status_field 'len(s.get("security", {}).get("founder_keys_enrolled", []))')"
[ -n "$ENROLLED" ] || fail "Cannot inspect this body's founder enrollment; keeping it unchanged. Resolve greg status before continuing." 14
if [ ! -f "$KEY" ] && [ "${ENROLLED:-0}" -gt 0 ] 2>/dev/null; then
  fail "This body already has an enrolled founder key, and there is no key file at $KEY. Nothing was created. Rerun with --key pointing at the enrolled key file (see greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")." 14
fi
if [ ! -f "$KEY" ] && [ -e "$KEY.pub" ]; then
  # A key moved aside without its companion: a new key would be generated, then refused for not matching it.
  fail "There is a public companion $KEY.pub but no key $KEY. Nothing was created. If you moved the key aside, move its companion with it (mv $KEY.pub <the name you gave the key>.pub), then run the installer again (see greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")." 14
fi
if [ -f "$KEY" ]; then
  echo "Keeping your existing key at $KEY."
else
  echo "Choose a passphrase you will remember; GREG cannot recover it. You type it twice. Never give this key to an agent."
  mkdir -p "$(dirname "$KEY")"
  GENERATED="$("$GREG" founder keygen --key "$KEY" "${KEYGEN_FLAGS[@]}")" || fail "No founder key was created (see the line above). Run the installer again." 16
fi
# A founder key without a passphrase never reaches the founder tier: every closure it signs stays a structural
# candidate, so N1 could never close. Only --no-passphrase (tests) may enrol one.
if [ "$NO_PASSPHRASE" != 1 ] && [ "$(head -n 1 "$KEY")" != "-----BEGIN ENCRYPTED PRIVATE KEY-----" ]; then
  if [ "${ENROLLED:-0}" -gt 0 ] 2>/dev/null; then
    # An earlier install (or --no-passphrase) enrolled this body's key; moving the file aside cannot help, because
    # the body keeps that enrollment. The enrolled key signs its own replacement by a protected key.
    UNPROTECTED_ID="$("$GREG" founder public --key "$KEY" --no-passphrase 2>/dev/null | { read -r hex; PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}" "$GREG_PY" -c 'from greg.founder import key_id; import sys; print(key_id(sys.argv[1]))' "$hex"; } 2>/dev/null || true)"
    case " $(status_field '" ".join(s.get("security", {}).get("founder_keys_enrolled", []))') " in
      *" ${UNPROTECTED_ID:-none} "*)
        fail "The founder key $KEY is enrolled on this body but is not protected by a passphrase, so nothing it signs reaches the founder tier. Keeping the key and the body unchanged. Rotate to a protected key: greg founder keygen --key $KEY.protected (type a new passphrase twice), then greg founder rotate --key $KEY --new-key $KEY.protected; once greg status lists only the new key, run the installer again with --key $KEY.protected (see greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")." 17 ;;
      *)
        fail "The founder key $KEY is not protected by a passphrase and is not this body's enrolled founder key. Keeping enrollment unchanged; rerun with --key pointing at the enrolled key file (see greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")." 17 ;;
    esac
  fi
  fail "The founder key $KEY is not protected by a passphrase, so nothing it signs could reach the founder tier. Nothing was enrolled with it here. Move it and its companion aside (mv $KEY $KEY.unprotected; and, if it exists, mv $KEY.pub $KEY.unprotected.pub) and run the installer again to create a protected key, or pass --no-passphrase for a test body (see greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")." 17
fi
# Self-test before enrolment: the key must open with the passphrase you type now. A key created with a typo would
# otherwise be enrolled and then refuse every signature.
echo "Checking that your passphrase opens $KEY (type it once more):"
PUBLIC="$("$GREG" founder public --key "$KEY" "${KEYGEN_FLAGS[@]}")" || fail "Your passphrase did not open $KEY (see the line above). Nothing was enrolled. Run the installer again and type the passphrase you chose; if you cannot recall it and this key was never enrolled, move it aside (mv $KEY $KEY.forgotten; and, if it exists, mv $KEY.pub $KEY.forgotten.pub) and run the installer again (greg/CHROMEBOOK_FIRST_MISSION.md, \"A key you cannot open\")." 16
if [ -n "${GENERATED:-}" ] && [ "$GENERATED" != "$PUBLIC" ]; then
  fail "The key at $KEY is not the one just generated. Nothing was enrolled." 16
fi
if [ -e "$KEY.pub" ]; then
  [ "$(cat "$KEY.pub")" = "$PUBLIC" ] || fail "The public companion $KEY.pub does not match $KEY. Keeping both unchanged; resolve the mismatch before enrolling or starting the body." 14
else
  printf '%s\n' "$PUBLIC" > "$KEY.pub"
  chmod 644 "$KEY.pub"
fi
SIGNER_ID="$(PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}" "$GREG_PY" -c 'from greg.founder import key_id; import sys; print(key_id(sys.argv[1]))' "$PUBLIC")"
if [ "${ENROLLED:-0}" -gt 0 ] 2>/dev/null; then
  ACTIVE_KEYS="$(status_field '" ".join(s.get("security", {}).get("founder_keys_enrolled", []))')"
  case " $ACTIVE_KEYS " in
    *" $SIGNER_ID "*) ;;
    *) fail "The key $KEY is not this body's currently enrolled founder key. Keeping enrollment unchanged; use the enrolled key or an explicitly signed key rotation." 14 ;;
  esac
  echo "A founder key is already enrolled."
else
  "$GREG" founder enroll --pubkey "$PUBLIC" >/dev/null
  echo "Enrolled your public key."
fi

step "8/8 Supervised service and first-body designation"
if [ "$SERVICE" = "yes" ]; then
  "$GREG" service install --platform linux >/dev/null
  systemctl --user daemon-reload
  systemctl --user enable --now greg-body.service
  if [ "$(status_field 's.get("security", {}).get("stop_file_present", False)')" = "True" ]; then
    echo "greg-body.service is enabled; the founder's persisted STOP remains active. The body is stopped until you explicitly start it."
  else
    echo "greg-body.service is enabled; inspect greg status to confirm the body is running. It restarts GREG after a crash while Linux runs."
  fi
else
  echo "Skipping the service (--no-service). Start the body yourself with: greg run"
fi
DESIGNATED="$(status_field 'len(s.get("designation", []))')"
if [ "${DESIGNATED:-0}" -gt 0 ] 2>/dev/null; then
  echo "This body is already designated as your first body."
  # A body designated before FOUNDER_TIER existed (or whose attestation was lost) stays silently unattested:
  # every closure would remain a structural candidate. Offer the attestation; never for an unprotected key.
  ATTESTED="$(status_field 's.get("founder_tier", {}).get("enrolled_key_attested", False)')"
  if [ "$ATTESTED" = "True" ]; then
    echo "Your founder key has claimed the founder tier on this body."
  elif ls "$GREG_HOME_DIR"/inbox/*founder_tier*.json >/dev/null 2>&1; then
    echo "A signed founder-tier attestation is already waiting in the inbox for the body to accept."
  elif [ "$NO_PASSPHRASE" = 1 ]; then
    echo "Founder tier: not attested. An unprotected (--no-passphrase) key never claims it; its closures stay structural candidates."
  else
    echo "Founder tier: not attested, so no closure would move greg path. Sign the attestation (your passphrase again):"
    if "$GREG" founder attest --key "$KEY" >/dev/null; then
      echo "Founder-tier attestation queued; the running body accepts it on its next tick."
    else
      echo "Not attested. Run later: greg founder attest --key $KEY"
    fi
  fi
elif ls "$GREG_HOME_DIR"/inbox/*body_designate*.json >/dev/null 2>&1; then
  echo "A signed designation is already waiting in the inbox for the body to accept."
else
  echo "Sign the designation of THIS machine as your first body (your passphrase again):"
  "$GREG" body designate --key "$KEY" "${KEYGEN_FLAGS[@]}" >/dev/null \
    || fail "The designation was not signed (see the line above). Nothing else changed; run the installer again to sign it." 16
  echo "Designation queued; the running body accepts it on its next tick."
fi

cat <<EOF

GREG's developmental files are installed. Designation must be accepted by the body before the first mission; this is not a verified Chromebook run.
Open Mission Control (greg/CHROMEBOOK_FIRST_MISSION.md, steps 2 and 4):
  greg console --key $KEY --no-model     then open the private link it prints in Chrome
  Ask: "Brief me on the state of my repositories." Review, sign, close the tab.
  greg status        note the PID, then: kill -9 <PID>   (the service restarts GREG)
  Approve the one waiting delivery in the console, read the brief in $DELIVER_ROOT/briefs/, accept or reject it.
  greg vepmc ; greg morning ; greg presence --hours 2 ; greg path
Then the Founder's First Mission from Mission Control (step 4), and: greg acceptance
To stop: greg stop --local && systemctl --user stop greg-body.service
To run again after a stop: greg start --local && systemctl --user start greg-body.service
EOF
