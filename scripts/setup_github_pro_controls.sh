#!/usr/bin/env bash
# Founder-only GitHub settings. Prints what it would change; changes it only with --apply:
#
#   bash scripts/setup_github_pro_controls.sh --apply
#
# Needs the GitHub CLI signed in as the owner. Settings that already exist are left as they are.
# It adds protection only. It deletes, merges and unprotects nothing.
set -euo pipefail

owner=dababiyoda
line=claude/greg-full-machine-completion-whgiee
apply=${1:-}

change() { # what it does, method, path, JSON
  echo "$1"
  [[ $apply != --apply ]] || gh api -X "$2" "repos/$owner/$3" --input - <<<"$4" >/dev/null
}

ruleset() { # repository, name, branch, rules
  if [[ $'\n'$(gh api "repos/$owner/$1/rulesets" --jq '.[].name')$'\n' == *$'\n'"$2"$'\n'* ]]; then
    echo "$1: \"$2\" exists"
    return
  fi
  change "$1: add ruleset \"$2\"" POST "$1/rulesets" "{\"name\":\"$2\",\"target\":\"branch\",\"enforcement\":\"active\",\"conditions\":{\"ref_name\":{\"include\":[\"$3\"],\"exclude\":[]}},\"rules\":[$4]}"
}

keep='{"type":"deletion"},{"type":"non_fast_forward"}'
# No approval is required: every pull request comes from this one account, and GitHub does not let an account approve
# its own. Requiring one, or a code owner's review, would stop the founder from merging anything.
pull='{"type":"pull_request","parameters":{"required_approving_review_count":0,"dismiss_stale_reviews_on_push":false,"require_code_owner_review":false,"require_last_push_approval":false,"required_review_thread_resolution":false}}'

# The kernel's main is already protected by "UNIIMENTE — Main Branch SOP Gate".
for repo in DALEOBANKS WealthMachineIntelligence RAILSCOUT; do
  ruleset "$repo" "Protect main" "~DEFAULT_BRANCH" "$keep,$pull"
done
# The integrator merges into the line directly, so it gets no pull-request rule.
ruleset uniimente-kernel "Protect the integration line" "refs/heads/$line" "$keep"

founder=$(gh api "repos/$owner/uniimente-kernel" --jq .owner.id)
for repo in uniimente-kernel DALEOBANKS WealthMachineIntelligence RAILSCOUT; do
  if gh api "repos/$owner/$repo/environments/production-founder-gate" >/dev/null 2>&1; then
    echo "$repo: environment production-founder-gate exists"
  else
    change "$repo: add environment production-founder-gate, approved by $owner" PUT \
      "$repo/environments/production-founder-gate" "{\"reviewers\":[{\"type\":\"User\",\"id\":$founder}]}"
  fi
done

sop=$(dirname "$0")/../docs/collaboration/GITHUB_DEV_TEAM_SOP.md
title="Dev-Team SOP: read this before any work"
if [[ $'\n'$(gh api "repos/$owner/uniimente-kernel/discussions" --jq '.[].title')$'\n' == *$'\n'"$title"$'\n'* ]]; then
  echo "uniimente-kernel: Discussion \"$title\" exists"
else
  echo "uniimente-kernel: post the SOP as a Discussion under Announcements"
  [[ $apply != --apply ]] || gh api graphql -f repo="$(gh api "repos/$owner/uniimente-kernel" --jq .node_id)" \
    -f category=DIC_kwDOTdTFV84DEh3J -f title="$title" -f body="$(tail -n +3 "$sop")" --jq .data.createDiscussion.discussion.url \
    -f query='mutation($repo:ID!,$category:ID!,$title:String!,$body:String!){createDiscussion(input:{repositoryId:$repo,categoryId:$category,title:$title,body:$body}){discussion{url}}}'
fi

echo "uniimente-kernel: pin the Control Board (#554)"
[[ $apply != --apply ]] || gh issue pin 554 --repo "$owner/uniimente-kernel"
[[ $apply == --apply ]] || echo "Nothing was changed. Add --apply to make these changes."
