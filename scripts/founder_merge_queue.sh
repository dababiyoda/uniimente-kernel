#!/usr/bin/env bash
# Founder Merge & Ruleset Queue (WO-0005 / Option A-Prime)
#
# Default mode is --dry-run (prints exact plan without mutating GitHub).
# Optional --execute mode ONLY runs non-constitutional, safe queue actions and
# explicitly refuses to touch PR #182 (policy/consequence_gate.py, SR-002) or
# set LIVE=true.
set -euo pipefail

REPO="dababiyoda/uniimente-kernel"
WHGIEE_BRANCH="claude/greg-full-machine-completion-whgiee"
MAIN_BRANCH="main"
WO0004_BRANCH="fix/wo0004-owned-process-registry"
RULESET_MAIN_ID="21875390"
RULESET_TAGS_ID="30362853"
FORBIDDEN_PR="182"

MODE="dry-run"
for arg in "$@"; do
  case "$arg" in
    --dry-run) MODE="dry-run" ;;
    --execute) MODE="execute" ;;
    -h|--help)
      echo "Usage: $0 [--dry-run | --execute]"
      echo "  --dry-run   Print planned checks and commands without mutating GitHub (default)."
      echo "  --execute   Run safe, non-constitutional read/verify commands; refuses #182 and LIVE=true."
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done

# Hard safety guards: never allow LIVE=true or touching SR-002 PR #182.
if [[ "${LIVE:-false}" == "true" ]]; then
  echo "REFUSED: LIVE=true is strictly prohibited by Option A-Prime." >&2
  exit 1
fi
if [[ "${TARGET_PR:-}" == "$FORBIDDEN_PR" ]]; then
  echo "REFUSED: PR #$FORBIDDEN_PR (policy/consequence_gate.py) is founder-only SR-002." >&2
  exit 1
fi

run_or_print() {
  if [[ "$MODE" == "execute" ]]; then
    echo "+ $*"
    "$@"
  else
    echo "[dry-run] $*"
  fi
}

echo "=== UNIIMENTE Kernel Founder Merge Queue (mode=$MODE) ==="
echo ""
echo "[1] Ruleset $RULESET_MAIN_ID (Protect main trunk): DONE (2026-12-24T16:17:17Z)"
echo "    - Removed ONLY {\"type\":\"required_linear_history\"} via HTTP 200 PUT."
echo "    - Preserved deletion, non_fast_forward, pull_request, copilot_code_review, conditions, bypass_actors."
echo "    - Verify: https://github.com/$REPO/rules/$RULESET_MAIN_ID"
echo "    - Settings: https://github.com/$REPO/settings/rules/$RULESET_MAIN_ID"
run_or_print gh api "repos/$REPO/rulesets/$RULESET_MAIN_ID" --jq '{id, name, enforcement, updated_at, rules: [.rules[].type]}'
echo ""

echo "[2] Optional Recommendation: Ruleset $RULESET_TAGS_ID (Immutable milestone tags)"
echo "    - Current includes: refs/tags/v*, refs/tags/milestone-*, refs/tags/vepmc-*"
echo "    - Recommended addition: refs/tags/archive/lineage/* (protects Zero-Deletion Mechanism Alchemy tags)."
echo "    - Browser URL: https://github.com/$REPO/settings/rules/$RULESET_TAGS_ID"
echo "    - Review command (manual founder decision, not executed automatically):"
echo "      gh api repos/$REPO/rulesets/$RULESET_TAGS_ID"
echo ""

echo "[3] Promotion PR Plan: $WHGIEE_BRANCH -> $MAIN_BRANCH (merge commit)"
echo "    - GUARDED: Open/merge ONLY AFTER M1 alignment, WO-0004 ($WO0004_BRANCH), and Canonical CI are green."
echo "    - NOTE: Existing PR #196 targets claude/greg-integration-178-184-20261021, NOT $MAIN_BRANCH."
echo "    - Manual commands once gates are green:"
echo "      # gh pr create -R $REPO --base $MAIN_BRANCH --head $WHGIEE_BRANCH --title \"Promote whgiee to main\" --body-file <RECEIPT_MD>"
echo "      # gh pr merge <PROMOTION_PR> -R $REPO --merge"
echo ""

echo "[4] M2 PR Review / Closure Plan ($WO0004_BRANCH, #549, #551)"
echo "    - $WO0004_BRANCH carries #549 history + 07-stop-evidence.patch + OwnedProcessRegistry"
echo "      + PR #549 comment 8038843320 fixes + #551 keeper port + 2026-12-18 H.G7 lineage line."
echo "    - Keep PR #549 and PR #551 OPEN until M3b integration, git merge-base --is-ancestor proof,"
echo "      immutable archive/lineage/* tag push, and docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json backfill."
echo "    - Manual ready/review steps after independent Forensic Audit + CI pass:"
echo "      # gh pr ready <WO0004_PR> -R $REPO"
echo "      # gh pr view 549 -R $REPO --json number,state,isDraft,headRefOid"
echo "      # gh pr view 551 -R $REPO --json number,state,isDraft,headRefOid"
echo ""

echo "[5] Hard Exclusion: PR #$FORBIDDEN_PR (policy/consequence_gate.py / SR-002)"
echo "    - NEVER queue, rebase, approve, or merge PR #$FORBIDDEN_PR in autonomous runs."
echo "    - NEVER modify constitution/* or enable LIVE=true."
echo "=== Queue check complete (mode=$MODE) ==="
