#!/usr/bin/env bash
# Founder-only GitHub settings. Prints what each one means; changes something only with --apply:
#
#   scripts/setup_github_pro_controls.sh
#   scripts/setup_github_pro_controls.sh --apply
#
# Run it from a checkout of main, with the GitHub CLI signed in as the owner. It reads every setting first, and if one
# cannot be read it stops with nothing changed. What exists already is left as it is, so it is safe to run again, also
# after a stop half way. It adds protection only. It deletes, merges and unprotects nothing.
set -euo pipefail

owner=dababiyoda
kernel=uniimente-kernel
line=claude/greg-full-machine-completion-whgiee
title="Dev-Team SOP: read this before any work"
sop=$(dirname "$0")/../docs/collaboration/GITHUB_DEV_TEAM_SOP.md
nl=$'\n'
err=$(mktemp)
trap 'rm -f "$err"' EXIT

stop() {
  echo "Stopped: $1" >&2
  exit 1
}

case "$*" in
  "") apply= ;;
  --apply) apply=1 ;;
  *) echo "Usage: $0 [--apply]" >&2; exit 2 ;;
esac

# Reading. Nothing in this part writes.

read_all() { # path, jq filter: every page, or a stop
  gh api --paginate "repos/$owner/$1" --jq "$2" || stop "could not read $1. Nothing was changed."
}

environment() { # repository, name: "missing", or which branches may use it ("all", "protected", "listed") and its rules
  local found
  if found=$(gh api "repos/$owner/$1/environments/$2" --jq '(.deployment_branch_policy |
      if . == null then "all" elif .custom_branch_policies then "listed" else "protected" end) + " " +
      ([.protection_rules[]?.type | select(. != "branch_policy")] | join(","))' 2>"$err"); then
    echo "$found"
  elif grep -q "HTTP 404" "$err"; then
    echo missing
  else
    cat "$err" >&2
    stop "could not read the environment $2 of $1. Nothing was changed."
  fi
}

n=0
hand=       # set when something is left that only the founder can put right
plan() { # what it does, method, path, JSON
  what[n]=$1 method[n]=$2 path[n]=$3 json[n]=$4
  n=$((n + 1))
  echo "   - $1: to do"
}

ruleset() { # repository, name, branch, what GitHub calls that branch in a ruleset, the kinds of rule, the rules
  local have now kind missing=
  now=$(read_all "$1/rules/branches/$3?per_page=100" '.[].type')      # from every ruleset that is on, whatever its name
  for kind in $5; do
    [[ "$nl$now$nl" == *"$nl$kind$nl"* ]] || missing="$missing $kind"
  done
  if [[ -z $missing ]]; then
    echo "   - $1: already there"
    return
  fi
  echo "   - $1: missing on $3:$missing"
  have=$(read_all "$1/rulesets?per_page=100" '.[] | .name + " is " + .enforcement')
  case "$nl$have$nl" in
    *"$nl$2 is "*)
      hand=1
      echo "   - $1: LOOK BY HAND: \"$2\" exists without them. See Settings > Rules > Rulesets." ;;
    *) plan "$1: add the ruleset \"$2\"" POST "$1/rulesets" "{\"name\":\"$2\",\"target\":\"branch\",
      \"enforcement\":\"active\",\"conditions\":{\"ref_name\":{\"include\":[\"$4\"],\"exclude\":[]}},\"rules\":[$6]}" ;;
  esac
}

command -v gh >/dev/null || stop "the GitHub CLI (gh) is not installed. Nothing was changed."
[[ -s $sop ]] || stop "$sop is missing. Run this from a full checkout. Nothing was changed."
me=$(gh api user --jq '.login + " " + (.id | tostring)') ||
  stop "the GitHub CLI is not signed in, or GitHub did not answer. Nothing was changed."
[[ ${me% *} == "$owner" ]] || stop "signed in as ${me% *}, not $owner. Nothing was changed."

# Read from main, so an SOP that is not approved yet, or an old copy, is never posted as the rules.
here=$(git hash-object "$sop") || stop "git does not work here. Nothing was changed."
there=$(gh api "repos/$owner/$kernel/contents/docs/collaboration/GITHUB_DEV_TEAM_SOP.md?ref=main" --jq .sha) ||
  stop "could not read the SOP on main. If #556 is not merged yet, merge it first. Nothing was changed."
[[ $here == "$there" ]] ||
  stop "the SOP here is not the one on main. Run this from an up-to-date checkout of main. Nothing was changed."

keep='{"type":"deletion"},{"type":"non_fast_forward"}'
# No approval is required. Almost all pull requests come from the founder's own account, and GitHub does not let an
# account approve its own: requiring an approval, or a code owner's review, would stop the founder from merging them.
# The cost: Artificial-Egregore-Uniimente, the egregore's own account, can merge too. Only the SOP forbids that.
pull='{"type":"pull_request","parameters":{"required_approving_review_count":0,"dismiss_stale_reviews_on_push":false,
  "require_code_owner_review":false,"require_last_push_approval":false,"required_review_thread_resolution":false}}'

echo "1. main in the three other repositories"
echo "   What it means: main changes only through a pull request. No force push, no deletion. This holds for everyone,"
echo "   you included. No approval is needed, so you can still merge your own pull requests."
echo "   To undo: in each repository, Settings > Rules > Rulesets > \"Protect main\" > delete it. A ruleset with another"
echo "   name does not come from this script, and it does not change one."
echo "   ($kernel's main has had such a ruleset since before this script.)"
for repo in DALEOBANKS WealthMachineIntelligence RAILSCOUT; do
  ruleset "$repo" "Protect main" main "~DEFAULT_BRANCH" "deletion non_fast_forward pull_request" "$keep,$pull"
done

echo
echo "2. The integration line, $line"
echo "   What it means: nobody can force-push or delete it, you included. Normal pushes and merges still work."
echo "   To undo: $kernel, Settings > Rules > Rulesets > \"Protect the integration line\" > delete it."
ruleset "$kernel" "Protect the integration line" "$line" "refs/heads/$line" "deletion non_fast_forward" "$keep"

echo
echo "3. The environment production-founder-gate in all four repositories"
echo "   What it means: nothing yet. No workflow uses it, so it protects nothing until a deploy job names it."
echo "   From then on, that job waits until you approve it."
echo "   To undo: in each repository, Settings > Environments > production-founder-gate > delete it."
for repo in "$kernel" DALEOBANKS WealthMachineIntelligence RAILSCOUT; do
  found=$(environment "$repo" production-founder-gate)
  case $found in
    missing) plan "$repo: add production-founder-gate, approved by $owner" PUT \
      "$repo/environments/production-founder-gate" "{\"reviewers\":[{\"type\":\"User\",\"id\":${me#* }}]}" ;;
    *required_reviewers*) echo "   - $repo: already there" ;;
    *)
      hand=1
      echo "   - $repo: LOOK BY HAND: already there but without a reviewer. Add yourself in Settings > Environments." ;;
  esac
done

echo
echo "4. The environment alignment-labels in $kernel"
echo "   What it means: a secret saved in it can be read only by a workflow that runs from main. The daily label job"
echo "   uses it, and nobody has to approve that job. It can label the other three repositories only after you save a"
echo "   fine-grained token for them (Issues and Pull requests: read and write) in Settings > Environments >"
echo "   alignment-labels > Add environment secret, named ORG_ALIGNMENT_TOKEN. Do not save it as a repository secret:"
echo "   a workflow on any branch could read that."
echo "   To undo: Settings > Environments > alignment-labels > delete it. That deletes the secret too."
labels=$kernel/environments/alignment-labels
found=$(environment "$kernel" alignment-labels)
branches=
case $found in
  listed*) branches=$(read_all "$labels/deployment-branch-policies?per_page=100" '.branch_policies[].name') ;;
  # "all": GitHub itself makes an environment, open to every branch, when a workflow names one that does not exist.
  missing | "all ") plan "$kernel: limit alignment-labels to listed branches" PUT "$labels" \
    '{"deployment_branch_policy":{"protected_branches":false,"custom_branch_policies":true}}' ;;
esac
case $found/$nl$branches$nl in
  "all "[a-z]* | protected*)
    hand=1
    echo "   - already there with rules of its own. LOOK BY HAND: limit it in Settings > Environments > alignment-labels >"
    echo "     Deployment branches > Selected branches > main." ;;
  *"$nl"main"$nl"*) echo "   - $kernel: already there" ;;
  *) plan "$kernel: list main for alignment-labels" POST "$labels/deployment-branch-policies" \
    '{"name":"main","type":"branch"}' ;;
esac
others=$(grep -vx main <<<"$branches" | paste -sd ' ' -) || true
open="Before you save a token in alignment-labels, remove these branches from it by hand: $others"
[[ -z $others ]] || echo "   - $open"
[[ $found != *required_reviewers* ]] ||
  echo "   - It asks for a reviewer, so the daily job waits for one. Remove that in Settings > Environments."

echo
echo "5. The SOP as a Discussion in $kernel, under Announcements"
echo "   What it means: everyone can read the rules there. It is a copy: later changes to the file do not reach it."
echo "   To undo: open the Discussion > Delete discussion."
have=$(read_all "$kernel/discussions?per_page=100" '.[].title')
node=$(read_all "$kernel" .node_id)
post=
case "$nl$have$nl" in
  *"$nl$title$nl"*) echo "   - already there" ;;
  *) post=1; echo "   - $kernel: post it: to do" ;;
esac

echo
echo "6. The Control Board, #554, pinned at the top of $kernel's issues"
echo "   To undo: open #554 > Unpin issue."
pinned=$(gh api graphql -f query="query{repository(owner:\"$owner\",name:\"$kernel\"){issue(number:554){isPinned}}}" \
  --jq .data.repository.issue.isPinned) || stop "could not read #554. Nothing was changed."
if [[ $pinned == true ]]; then echo "   - already pinned"; else echo "   - $kernel: pin it: to do"; fi

echo
if [[ $n == 0 && -z $post && $pinned == true ]]; then
  echo "Everything is in place${hand:+, except what says LOOK BY HAND above}. Nothing was changed."
  [[ -z $others ]] || echo "$open"
  exit 0
elif [[ -z $apply ]]; then
  echo "Nothing was changed. Add --apply to make the changes marked \"to do\"."
  exit 0
fi

# Writing.

half="What is listed as done above stays done. Run this again for the rest."
for ((i = 0; i < n; i++)); do
  gh api -X "${method[i]}" "repos/$owner/${path[i]}" --input - <<<"${json[i]}" >/dev/null ||
    stop "could not do this: ${what[i]}. $half"
  echo "Done: ${what[i]}"
done
if [[ -n $post ]]; then
  # Without its heading, which is the title there, and with links that also work outside the repository.
  files=https://github.com/$owner/$kernel/blob/main/docs/collaboration
  body=$(tail -n +3 "$sop" | sed -E "s#\]\(([^):]+)\)#]($files/\1)#g")
  url=$(gh api graphql -f repo="$node" -f category=DIC_kwDOTdTFV84DEh3J -f title="$title" -f body="$body" \
    --jq .data.createDiscussion.discussion.url \
    -f query='mutation($repo:ID!,$category:ID!,$title:String!,$body:String!){createDiscussion(
      input:{repositoryId:$repo,categoryId:$category,title:$title,body:$body}){discussion{url}}}') ||
    stop "could not post the SOP as a Discussion. $half"
  echo "Done: posted the SOP: $url"
fi
if [[ $pinned != true ]] && ! gh issue pin 554 --repo "$owner/$kernel"; then
  echo "Everything else is done. Only the Control Board could not be pinned. GitHub's reason is above; it allows three"
  echo "pinned issues at most. To pin it by hand: open #554 > Pin issue."
  exit 0
fi
echo "Everything is done${hand:+, except what says LOOK BY HAND above}."
[[ -z $others ]] || echo "$open"
