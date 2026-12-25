#!/usr/bin/env bash
# Founder Merge & Ruleset Queue (WO-0005 / Option A-Prime)
#
# Default mode is --dry-run (prints exact status/plan without mutating GitHub).
# Optional --execute mode ONLY runs read-only verification calls and explicitly
# refuses LIVE=true and any held/forbidden PR (#182, #196, #549, #551, #577, #578).
set -euo pipefail

REPO="dababiyoda/uniimente-kernel"
WHGIEE_BRANCH="claude/greg-full-machine-completion-whgiee"
MAIN_BRANCH="main"
WO0004_BRANCH="fix/wo0004-owned-process-registry"
RULESET_MAIN_ID="21875390"
RULESET_TAGS_ID="30362853"
FORBIDDEN_PR="182"
HELD_PRS=("182" "196" "549" "551" "577" "578")

trim_ws() {
  local s="$1"
  s="${s#"${s%%[![:space:]]*}"}"
  s="${s%"${s##*[![:space:]]}"}"
  printf '%s' "$s"
}

lower() {
  printf '%s' "$1" | tr '[:upper:]' '[:lower:]'
}

MODE="dry-run"
SAW_DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) SAW_DRY_RUN=1 ;;
    --execute) MODE="execute" ;;
    -h|--help)
      echo "Usage: $0 [--dry-run | --execute]"
      echo "  --dry-run   Print planned checks and hold notices without mutating GitHub (default)."
      echo "  --execute   Run read-only verification commands only; refuses LIVE=true and held PRs."
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $arg" >&2
      exit 2
      ;;
  esac
done
if [[ "$SAW_DRY_RUN" -eq 1 ]]; then
  MODE="dry-run"
fi

# Hard safety guards: normalize inputs before checking; refuse non-false LIVE and SR-002 / founder-held PRs.
LIVE_NORM="$(lower "$(trim_ws "${LIVE:-}")")"
if [[ "$LIVE_NORM" != "" && "$LIVE_NORM" != "false" && "$LIVE_NORM" != "0" ]]; then
  echo "REFUSED: LIVE=${LIVE} is strictly prohibited by Option A-Prime (only unset, false, or 0 allowed)." >&2
  exit 1
fi

PR_NORM="$(trim_ws "${TARGET_PR:-}")"
while [[ "$PR_NORM" == \#* ]]; do
  PR_NORM="${PR_NORM#\#}"
  PR_NORM="$(trim_ws "$PR_NORM")"
done
if [[ "$PR_NORM" =~ ^0+([0-9]+)$ ]]; then
  PR_NORM="${BASH_REMATCH[1]}"
fi
for held in "${HELD_PRS[@]}"; do
  if [[ "$PR_NORM" == "$held" ]]; then
    echo "REFUSED: PR #$held is under founder/gate hold and may NOT be merged or queued automatically." >&2
    exit 1
  fi
done

BRANCH_NORM="$(lower "$(trim_ws "${TARGET_BRANCH:-}")")"
while [[ "$BRANCH_NORM" == refs/heads/* || "$BRANCH_NORM" == */ ]]; do
  BRANCH_NORM="${BRANCH_NORM#refs/heads/}"
  BRANCH_NORM="${BRANCH_NORM%/}"
  BRANCH_NORM="$(trim_ws "$BRANCH_NORM")"
done
if [[ "$BRANCH_NORM" == "$MAIN_BRANCH" || "$BRANCH_NORM" == "origin/$MAIN_BRANCH" ]]; then
  echo "REFUSED: Direct promotion/merge to $MAIN_BRANCH is HELD BY FOUNDER (KEEP #196 OUT OF main)." >&2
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
echo "[1] Ruleset $RULESET_MAIN_ID (Protect main trunk): ALREADY UPDATED (2026-12-24T16:17:17.800Z)"
echo "    - HTTP 200 OK; ONLY {\"type\":\"required_linear_history\"} was removed."
echo "    - Preserved intact: deletion, non_fast_forward, pull_request (exact params),"
echo "      copilot_code_review (exact params), name, target, enforcement, conditions, bypass_actors."
echo "    - View:     https://github.com/$REPO/rules/$RULESET_MAIN_ID"
echo "    - Settings: https://github.com/$REPO/settings/rules/$RULESET_MAIN_ID"
echo "    - Optional REVERT command (commented out; restores required_linear_history if founder prefers"
echo "      while #196 is held out of main):"
echo "      # gh api -X PUT repos/$REPO/rulesets/$RULESET_MAIN_ID --input - <<'JSON'"
echo '      # {"name":"Protect main trunk","target":"branch","enforcement":"active","conditions":{"ref_name":{"exclude":[],"include":["~DEFAULT_BRANCH"]}},"rules":[{"type":"deletion"},{"type":"non_fast_forward"},{"type":"required_linear_history"},{"type":"pull_request","parameters":{"required_approving_review_count":0,"dismiss_stale_reviews_on_push":false,"required_reviewers":[],"require_code_owner_review":false,"require_last_push_approval":false,"required_review_thread_resolution":true,"require_extra_approval_for_unattributed_changes":true,"allowed_merge_methods":["merge","squash","rebase"]}},{"type":"copilot_code_review","parameters":{"review_on_push":false,"review_draft_pull_requests":false}}],"bypass_actors":[]}'
echo "      # JSON"
run_or_print gh api "repos/$REPO/rulesets/$RULESET_MAIN_ID" --jq '{id, name, enforcement, updated_at, rules: [.rules[].type]}'
echo ""

echo "[2] FOUNDER HOLD — KEEP #196 OUT OF main (2026-12-24T16:31Z directive)"
echo "    - PR #196 ($WHGIEE_BRANCH -> claude/greg-integration-178-184-20261021) AND any promotion"
echo "      of $WHGIEE_BRANCH -> $MAIN_BRANCH are STRICTLY HELD OUT OF $MAIN_BRANCH."
echo "    - Required before any reconsideration:"
echo "      (a) Both STOP holes from PR #549 comment 8038843320 fixed and verified;"
echo "      (b) All 5 gate problems in PR #577 fixed and verified;"
echo "      (c) Independent checker (Claude Code session_01Kucyfkccu5NcuvgdgkVN61) re-attacks & signs off;"
echo "      (d) Explicit founder lift of the hold."
echo "    - NO active merge command is enabled here."
echo ""

echo "[3] Optional Recommendation: Ruleset $RULESET_TAGS_ID (Immutable milestone tags)"
echo "    - Current includes: refs/tags/v*, refs/tags/milestone-*, refs/tags/vepmc-*"
echo "    - Recommended addition: refs/tags/archive/lineage/* (protects Zero-Deletion Mechanism Alchemy tags)."
echo "    - Browser URL: https://github.com/$REPO/settings/rules/$RULESET_TAGS_ID"
echo "    - Read-only check: gh api repos/$REPO/rulesets/$RULESET_TAGS_ID"
echo ""

echo "[4] M2 Draft PR Review / Hold Status ($WO0004_BRANCH, #549, #551, #577, #578)"
echo "    - Do NOT merge #549, #551, #577, or #578, and do NOT close #549/#551 before M3b integration,"
echo "      ancestry proof (git merge-base --is-ancestor), archive/lineage/* tag push (ruleset $RULESET_TAGS_ID"
echo "      does not yet cover refs/tags/archive/lineage/*), and docs/alchemy/MECHANISM_ALCHEMY_CATALOG.json backfill."
echo "    - Post claims/updates on issue #96 before starting each new piece of work."
echo "    - Read-only status checks:"
run_or_print gh pr view 549 -R "$REPO" --json number,state,isDraft,headRefOid
run_or_print gh pr view 551 -R "$REPO" --json number,state,isDraft,headRefOid
run_or_print gh pr view 577 -R "$REPO" --json number,state,isDraft,headRefOid
echo ""

echo "[5] Hard Exclusion: PR #$FORBIDDEN_PR (policy/consequence_gate.py / SR-002)"
echo "    - NEVER queue, rebase, approve, or merge PR #$FORBIDDEN_PR in autonomous runs."
echo "    - NEVER modify constitution/* or enable LIVE=true."
echo "=== Queue check complete (mode=$MODE) ==="
