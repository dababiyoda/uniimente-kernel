#!/usr/bin/env python3
"""List the CI runs that test a commit nobody is waiting for, and cancel them when told to.

    python scripts/ci/obsolete_runs.py             list them
    python scripts/ci/obsolete_runs.py --cancel    cancel them (needs a token that may write to Actions)

A run is obsolete when it was started by a pull request, has not finished, and its commit is not the head of any open PR
on that branch: the PR was given a newer commit, or was closed. The workflows cancel a PR's older run when a newer one
starts; this finds what that cannot reach: runs of closed PRs, and runs started before the workflows had that rule.

Only the workflows in ``PER_PR`` are looked at, and the integration line's runs are left alone. Each run and its PRs are
read again just before it is cancelled, and anything unclear is left running.

To get a result again, re-run only the run of a PR's newest commit. A re-run of an older one joins the same group as the
newest, and by GitHub's documented rule cancels it. Exit 1 when GitHub could not be read or refused a cancel.
"""
import argparse
from collections import Counter
import json
import subprocess
import sys
from urllib.parse import quote

REPO = 'dababiyoda/uniimente-kernel'
LINE = 'claude/greg-full-machine-completion-whgiee'
PER_PR = tuple(f'.github/workflows/{name}.yml' for name in (
    'canonical-ci', 'directive-completion', 'build-frontier', 'railscout-consumer', 'user-supervisor',
    'collaboration-receipt'))
UNFINISHED = ('in_progress', 'queued', 'pending', 'waiting', 'requested')


class Unread(Exception):
    pass


def api(path, *flags):
    done = subprocess.run(['gh', 'api', *flags, path], capture_output=True, text=True, timeout=120)
    if done.returncode:
        raise Unread(f'{path}: {(done.stderr or done.stdout).strip()[-200:]}')
    return json.loads(done.stdout or 'null')


def pages(path, key=None):
    """Every row of a list, read until GitHub returns a short page."""
    rows, page = [], 1
    while True:
        batch = api(f'{path}&per_page=100&page={page}')
        batch = batch[key] if key else batch
        rows += batch
        if len(batch) < 100:
            return rows
        page += 1


def branch_of(side):
    """(repository, branch); a deleted fork has no repository and matches nothing."""
    return ((side.get('repo') or {}).get('full_name'), side['ref'])


def why_obsolete(run, open_prs):
    """'closed', 'replaced' or None, from a run and the open PRs, both as GitHub returned them."""
    where = (run.get('head_repository') or {}).get('full_name'), run['head_branch']
    if (run['event'] != 'pull_request' or run['path'].split('@')[0] not in PER_PR or run['status'] not in UNFINISHED
            or not all(where) or where[1] == LINE):
        return None
    heads = {pr['head']['sha'] for pr in open_prs if branch_of(pr['head']) == where}
    return 'closed' if not heads else None if run['head_sha'] in heads else 'replaced'


def find(repo):
    # The PRs are read last. Read first, a push made in between would make the newest run look obsolete.
    runs = {run['id']: run for status in UNFINISHED
            for run in pages(f'repos/{repo}/actions/runs?status={status}', 'workflow_runs')}
    prs = pages(f'repos/{repo}/pulls?state=open')
    return [(run, why) for run in runs.values() if (why := why_obsolete(run, prs))]


def cancel(repo, run):
    """Whether the run was cancelled, after reading it and the open PRs of its branch once more."""
    now = api(f'repos/{repo}/actions/runs/{run["id"]}')
    owner = now['head_repository']['full_name'].split('/')[0]
    if not why_obsolete(now, pages(f'repos/{repo}/pulls?state=open&head={owner}:{quote(now["head_branch"])}')):
        return False
    api(f'repos/{repo}/actions/runs/{run["id"]}/cancel', '-X', 'POST')
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--repo', default=REPO)
    parser.add_argument('--cancel', action='store_true')
    args = parser.parse_args(argv)
    try:
        found = find(args.repo)
    except (Unread, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f'could not read GitHub: {exc}', file=sys.stderr)
        return 1
    refused = 0
    for run, why in sorted(found, key=lambda row: row[0]['id']):
        result = ''
        if args.cancel:
            try:
                result = 'cancelled' if cancel(args.repo, run) else 'left: it changed while this was running'
            except (Unread, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
                refused, result = refused + 1, f'not cancelled: {exc}'
        print(run['id'], run['name'], run['status'], why, run['head_branch'], run['head_sha'][:8], result)
    print(json.dumps({'obsolete': len(found), 'by_reason': Counter(why for _, why in found),
                      'by_status': Counter(run['status'] for run, _ in found), 'refused': refused}))
    return 1 if refused else 0


if __name__ == '__main__':
    raise SystemExit(main())
