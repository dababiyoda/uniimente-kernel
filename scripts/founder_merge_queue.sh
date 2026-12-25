#!/usr/bin/env bash
# Founder Merge, Ruleset & Release Queue (WO-0005 / WO-0014 / Option A-Prime)
#
# Default mode is --dry-run (prints exact status, decision briefs, and commented
# founder-only commands without mutating GitHub or the local repository).
# Optional --execute mode ONLY runs read-only verification calls and explicitly
# refuses LIVE=true, TARGET_BRANCH=main, and every held/forbidden PR.
set -euo pipefail

REPO="dababiyoda/uniimente-kernel"
WHGIEE_BRANCH="claude/greg-full-machine-completion-whgiee"
MAIN_BRANCH="main"
RULESET_MAIN_ID="21875390"
RULESET_TAGS_ID="30362853"
FORBIDDEN_PR="182"
HELD_PRS=("182" "196" "549" "551" "577" "578" "579" "580" "581" "582" "584")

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
      echo "  --dry-run   Print planned checks, decision briefs, and founder commands (default)."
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

# Hard safety guards: normalize inputs before checking; refuse non-false LIVE and held PRs.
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

echo "=== UNIIMENTE / GREG Founder Merge, Ruleset & Release Queue (mode=$MODE) ==="
echo "Held PRs: ${HELD_PRS[*]}"
echo ""

echo "[1] Kernel Draft Lanes (#577-#581, #584) — Merge ONLY After Independent S3/S4 Sign-Off"
echo "    - #577 (factory/wave1-alignment-and-ci) — repaired head aa6cb20c merged into #584."
echo "      HOLD scripts/alchemy_archive.py --close-prs (now requires --allowlist-file & protects #582) until #577 S3/S4 sign-off completes."
echo "    - #578 (fix/wo0004-owned-process-registry) — repaired head 05147e61 merged into #584."
echo "    - #579 (feat/wo0011-governed-tool-adapters) — head 094921ee merged into #584; audit of 37031734..094921ee"
echo "      confirmed ZERO deleted secret/key blobs exist; only 6 synthetic concatenated test"
echo "      fixture strings remain at HEAD in tests/unit/test_greg_tool_adapters.py (lines"
echo "      109, 324, 326, 814, 1036, 1626). Squash-merging #579 does NOT remove those strings."
echo "    - #580 (feat/wo0010-capital-metabolism) — head f0ca7816 merged into #584; reuses provenance.digests.compact_json_bytes."
echo "    - #581 (feat/wo0009-autonomy-grading) — repaired head 6ead6bfb merged into #584; cryptographic founder+device reject fold."
echo "    - #582 — explicitly held in HELD_PRS and alchemy_archive.py PROTECTED_PRS."
echo "    - #584 (feat/wo0012-turnkey-greg-app) — turnkey app, WS3.2-WS3.3, WS4 OSS gates."
echo "    - Commented founder-only merge commands (never auto-executed):"
echo "      # gh pr merge 577 -R $REPO --merge"
echo "      # gh pr merge 578 -R $REPO --merge"
echo "      # gh pr merge 579 -R $REPO --merge"
echo "      # gh pr merge 580 -R $REPO --merge"
echo "      # gh pr merge 581 -R $REPO --merge"
echo "      # gh pr merge 584 -R $REPO --merge"
echo "    - Read-only status checks:"
for pr in 549 551 577 578 579 580 581 584; do
  run_or_print gh pr view "$pr" -R "$REPO" --json number,state,isDraft,headRefOid,mergeable
done
echo ""

echo "[2] PR #445 WebRTC Leak Prerequisite BEFORE #196 -> main (--no-ff)"
echo "    - HARD HOLD: KEEP #196 ($WHGIEE_BRANCH -> integration / main) OUT OF main until:"
echo "      (a) BOTH fixes from #445#issuecomment-8013119170 are verified on #445 (raw afae62af"
echo "          is INSUFFICIENT!):"
echo "          1. Chrome flag --force-webrtc-ip-handling-policy=disable_non_proxied_udp"
echo "             (afae62af line 407 only passes --webrtc-ip-handling-policy=...);"
echo "          2. Guard plain-HTTP 403/502 writes with 'if tunnel:' in _Line._handle"
echo "             (afae62af lines 776, 781 currently write 403/502 unconditionally)."
echo "      (b) #549 STOP holes (8038843320) & #577-#584 S3/S4 sign-off pass;"
echo "      (c) Independent checker signs off and founder lifts the hold."
echo "    - Commented founder-only sequence (only after (a)-(c) are satisfied):"
echo "      # gh pr merge 445 -R $REPO --merge"
echo "      # git fetch origin main $WHGIEE_BRANCH && git checkout main && git merge --no-ff origin/$WHGIEE_BRANCH"
echo "    - Read-only check:"
run_or_print gh pr view 445 -R "$REPO" --json number,state,isDraft,headRefOid
run_or_print gh pr view 196 -R "$REPO" --json number,state,isDraft,headRefOid
echo ""

echo "[3] Hard Exclusion — Manual Founder Ratification of PR #$FORBIDDEN_PR (policy/consequence_gate.py / SR-002)"
echo "    - NEVER queue, rebase, approve, or merge PR #$FORBIDDEN_PR autonomously."
echo "    - NEVER modify constitution/*, authority/*, identity/*, or governance/integrity/*."
echo "    - Manual founder review URL: https://github.com/$REPO/pull/$FORBIDDEN_PR"
echo "    - Commented founder-only command (after manual legal/constitutional review):"
echo "      # gh pr view $FORBIDDEN_PR -R $REPO"
echo "      # gh pr merge $FORBIDDEN_PR -R $REPO --merge"
echo ""

echo "[4] Founder Decision Brief — Held Lockstep Pair: DALEOBANKS #112 + WealthMachineIntelligence #53"
echo "    - DO NOT merge either PR alone; both remain Draft & untouched."
echo "    - DALEOBANKS #112: m3/lockstep-13a68372-convergence @ e4dd7245890fe5caad2d3a4f9095e710f54df47a (base main@18c292e7)"
echo "    - WMI #53:        m3/lockstep-13a68372-convergence @ da1a86277583472c0203e82ccde09e996ede9a07 (base main@33de1e0b, pins DALEOBANKS e4dd7245)"
echo "    - Semantic divergence:"
echo "      * WMI #48 (on main@33de1e0b): caps Wire 1.1 packets at 'needs_more_evidence' (no trust-bearing verification receipt)."
echo "      * WMI #45/#47 + Kernel Job 8 (test_organ_staffing_figures.py:160): assert go_no_go == 'go'."
echo "      * Empirical temp-union result: 3 failed, 132 passed (assert 'needs_more_evidence' == 'go')."
echo "    - Kernel pin divergence (verified live via gh api compare/8b465cb9...13a68372):"
echo "      * 13a68372 vs whgiee@8b465cb9: ahead_by: 13, behind_by: 1017, status: diverged (NOT ancestor!)."
echo "      * Cross-organ note: test_greg_cross_organ_mission.py passes on pinned WMI (0e80582d) and fails on WMI main (33de1e02)."
echo "    - Founder resolution options:"
echo "      * Option A (Recommended — epistemic rigor): Keep needs_more_evidence ceiling (WMI #48 wins);"
echo "        update WMI #45/#47 and Kernel Job 8 until signed evidence receipts exist."
echo "      * Option B: Allow 'go' via explicit structured staffing predicate; update #48 tests."
echo "      * Option C: Bump schema to Wire 1.2 with signed verification_receipt unlocking 'go'."
echo "      * Separate pin prerequisite: cherry-pick/merge the 13 13a68372-only commits onto whgiee before landing lockstep pair."
echo "    - Companion organ Draft PRs (keep unmerged until S3/S4 sign-off):"
echo "      * DALEOBANKS #110 @ 4742626f (deadline_after_call fix applied; 836/836 passed)"
echo "      * DALEOBANKS #113 @ 3a581e2f (stacked on #112; 875 passed)"
echo "      * WMI #54 @ c66b5ad4 (stacked on #53; 206/206 passed)"
echo "      * RAILSCOUT #13 @ 8ca06540 (7/7 unittest, 54/54 pytest w/ Kernel 4999acff)"
echo "      * PumpStation #28 @ 2f92b7a2 (HTTPS origin refusal) & #29 @ 6c57f22a (#15+#22 dry-run reconcile; keeps main GPLv3 LICENSE / MIT package.json for legal reconciliation)"
echo "      * RESEARCH-IN #24 @ 42a544ac (pnpm/action-setup fix) & #26 @ f9d92eba (Docker Compose + read-only BM25 API)"
echo ""

echo "[5] Live Ruleset & Branch Protection Truth Table (15 dababiyoda Repos)"
echo "    - Kernel ruleset $RULESET_MAIN_ID (Protect main trunk): ALREADY dropped required_linear_history"
echo "      at 2026-12-24T16:17:17.800Z (keeps deletion, non_fast_forward, pull_request, copilot_code_review)."
echo "    - All 4 tag rulesets currently cover ONLY v*, milestone-*, vepmc-* (MISSING refs/tags/archive/lineage/*):"
echo "      * uniimente-kernel:          $RULESET_TAGS_ID"
echo "      * DALEOBANKS:                30362870"
echo "      * WealthMachineIntelligence: 30362859"
echo "      * RAILSCOUT:                 30362871"
echo "      # Example founder command to extend tag ruleset (repeat for 30362870, 30362859, 30362871):"
echo "      # gh api -X PUT repos/$REPO/rulesets/$RULESET_TAGS_ID --input - <<'JSON'"
echo '      # {"name":"Immutable milestone tags","target":"tag","enforcement":"active","conditions":{"ref_name":{"exclude":[],"include":["refs/tags/v*","refs/tags/milestone-*","refs/tags/vepmc-*","refs/tags/archive/lineage/*"]}},"rules":[{"type":"deletion"},{"type":"non_fast_forward"}],"bypass_actors":[]}'
echo "      # JSON"
echo "    - 10 public repos currently UNPROTECTED (0 rulesets, 0 branch protection):"
echo "      1. PumpStation (default: main)"
echo "      2. RESEARCH-IN (default: main)"
echo "      3. gods-eye-view-EGGREGORE-TOOL (default: main)"
echo "      4. VoiceStudio (default: main)"
echo "      5. hyperframes (default: main)"
echo "      6. REA-Reverse-Engineering-Anything (default: main)"
echo "      7. build-your-own-x (default: master)"
echo "      8. agent-skills (default: main)"
echo "      9. knowledge-work-plugins (default: main)"
echo "      10. egregore (default: main)"
echo "    - Private repo uniimente-context: HTTP 403 (GitHub Pro required to enable rulesets on private repos)."
echo "    - Read-only Kernel ruleset checks:"
run_or_print gh api "repos/$REPO/rulesets/$RULESET_MAIN_ID" --jq '{id, name, enforcement, updated_at, rules: [.rules[].type]}'
run_or_print gh api "repos/$REPO/rulesets/$RULESET_TAGS_ID" --jq '{id, name, enforcement, updated_at, include: .conditions.ref_name.include}'
echo ""

echo "[6] Founder-Only Governance Apply, #539 Identity Split, v1.0.0 Tag & LIVE=true Transition"
echo "    - (a) Install .github/CODEOWNERS from staged proposal (in FOUNDER_ONLY_PATHS; no signature route):"
echo "      # cp docs/collaboration/CODEOWNERS.proposed .github/CODEOWNERS"
echo "      # git add .github/CODEOWNERS && git commit -m 'chore(governance): install founder CODEOWNERS locks'"
echo "    - (b) Execute #539 identity split (separate founder offline key from builder/reviewer/integrator apps;"
echo "          see docs/collaboration/PRODUCTION_LINE_SOP.md section 9)."
echo "    - (c) After 72-hour continuous wall-clock soak on dedicated always-on hardware + H.G7 macOS pass:"
echo "      # python -m greg.lab soak --duration-hours 72 --out artifacts/soak-72h.json"
echo "      # git tag -a v1.0.0 -m 'UNIIMENTE / GREG v1.0.0 (72h soak verified)'"
echo "      # git push origin v1.0.0"
echo "    - (d) Explicit founder-only LIVE=true transition (NEVER performed autonomously; requires signed envelope):"
echo "      # Verify: python -m governance.integrity --check"
echo "      # Sign graduation envelope with offline founder Ed25519 key before setting LIVE=true in host config."
echo ""
echo "=== Queue check complete (mode=$MODE) ==="
