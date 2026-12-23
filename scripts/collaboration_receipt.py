#!/usr/bin/env python3
"""Collaboration receipt v2: validator, skeleton generator and contract doc.

Validate a self-reported collaboration receipt; never execute PR content.

This is a metadata/completeness check, not proof of reading, testing, consent,
review independence or runtime authorization. Standard library only: the
workflow runs it with no installs, no secrets and no network.

The receipt's shape is published as contracts/collaboration-receipt.schema.json.
The rules below are the enforcing implementation; the schema is a necessary,
not sufficient, description of them and tests/unit/test_collaboration_receipt.py
keeps the two in step. Cross-field rules the schema cannot express live only
here and are listed in the schema under x-uniimente-python-only-rules.

Usage:
  collaboration_receipt.py check --event EVENT.json
  collaboration_receipt.py check --body BODY.md --base SHA --head SHA [--draft]
                                 [--repository OWNER/REPO]
  collaboration_receipt.py skeleton --checkin-url URL --session ID [--files PATH ...]
                                    [--base SHA] [--guide-sha SHA]
  collaboration_receipt.py docs [--check]
"""
import argparse
import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / 'contracts' / 'collaboration-receipt.schema.json'
DOC_PATH = ROOT / 'docs' / 'collaboration' / 'RECEIPT-CONTRACT.md'
DEFAULT_INTEGRATION_BRANCH = 'claude/greg-full-machine-completion-whgiee'
DEFAULT_REPOSITORY = 'dababiyoda/uniimente-kernel'

START = '<!-- uniimente:receipt -->'
END = '<!-- /uniimente:receipt -->'
SHA_PATTERN = r'[0-9a-f]{40}'
SHA = re.compile(SHA_PATTERN)
PROTOCOL_PATTERN = (
    r'https://github\.com/dababiyoda/uniimente-kernel/blob/'
    r'([0-9a-f]{40})/docs/collaboration/START_HERE\.md'
)
PROTOCOL = re.compile(PROTOCOL_PATTERN)
RECHECK_PATTERN = r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z'
MAX_BODY = 65536
VERSION = 2

RECEIPT_KEYS = ('version repository base_sha head_sha protocol_ref intent_refs read_set '
                'scope classification deliberation_ref validation limitations rollback coordination handoff review')
READ_KEYS = 'path revision'
COORDINATION_KEYS = 'task_ref session_id files interfaces recheck_at overlap integration'
OVERLAP_KEYS = 'status inspected_refs acknowledgment_refs'
INTEGRATION_KEYS = 'repository branch base_sha owner'
VALIDATION_KEYS = 'command result evidence'
HANDOFF_KEYS = 'owner next_action stop_condition acknowledgment'
ACKNOWLEDGMENT_KEYS = 'status receiver_session reference'
REVIEW_KEYS = 'status reference'

CLASSIFICATIONS = ('lightweight', 'standard', 'constitutional')
OVERLAP_STATUSES = ('clear', 'split', 'blocked')
VALIDATION_RESULTS = ('pass', 'fail', 'not_run')
ACKNOWLEDGMENT_STATUSES = ('pending', 'accepted')
REVIEW_STATUSES = ('pending', 'complete')
PLACEHOLDER_IDENTITIES = ('unknown', 'unassigned', 'none', 'pending')


class ReceiptError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ReceiptError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def strings(value, minimum=0):
    return isinstance(value, list) and len(value) >= minimum and all(text(x) for x in value)


def distinct_strings(value, minimum, label):
    require(strings(value, minimum), label + ': text array required')
    require(len(value) == len({v.strip() for v in value}), label + ': duplicate entries')


def full_sha(value, label):
    require(isinstance(value, str) and SHA.fullmatch(value) is not None,
            label + ': full SHA required')


def keys(value, names, label):
    require(isinstance(value, dict) and set(value) == set(names.split()),
            label + ': missing or unexpected fields')


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'duplicate JSON key')
        result[key] = value
    return result


def reject_constant(value):
    raise ReceiptError('non-finite JSON number')


def validate(event):
    """Return the receipt object of a pull_request event, or raise ReceiptError."""
    require(isinstance(event, dict), 'invalid event')
    pr = event.get('pull_request')
    require(isinstance(pr, dict), 'pull_request event required')
    require(type(pr.get('draft')) is bool, 'draft must be a boolean')
    body = pr.get('body') or ''
    require(isinstance(body, str) and len(body) <= MAX_BODY, 'invalid or oversized PR body')
    require(body.count(START) == 1 and body.count(END) == 1, 'exactly one receipt required')
    start, end = body.index(START) + len(START), body.index(END)
    require(start < end, 'receipt markers out of order')
    block = re.fullmatch(r'\s*```json\s*\n(.*?)\n```\s*', body[start:end], re.S)
    require(block is not None, 'receipt must be one fenced JSON object')
    try:
        data = json.loads(block.group(1), object_pairs_hook=unique_object,
                          parse_constant=reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ReceiptError('invalid receipt JSON') from exc
    keys(data, RECEIPT_KEYS, 'receipt')
    require(type(data['version']) is int and data['version'] == VERSION, 'unsupported receipt version')
    require(isinstance(event.get('repository'), dict), 'repository event object required')
    repo = event['repository'].get('full_name')
    require(text(repo) and data['repository'] == repo, 'repository mismatch')
    for label, pr_key in [('base_sha', 'base'), ('head_sha', 'head')]:
        value = data[label]
        full_sha(value, label)
        require(isinstance(pr.get(pr_key), dict), pr_key + ': event revision object required')
        require(value == pr[pr_key].get('sha'), label + ': stale or mismatched revision')
    require(isinstance(data['protocol_ref'], str), 'protocol_ref must be text')
    protocol = PROTOCOL.fullmatch(data['protocol_ref'])
    require(protocol is not None, 'protocol_ref must name the pinned canonical START_HERE file')
    require(strings(data['intent_refs'], 1), 'intent lineage required')
    require(text(data['scope']) and text(data['rollback']), 'scope and rollback required')
    require(strings(data['limitations']), 'limitations must be a text array; retain negative evidence')
    require(data['classification'] in CLASSIFICATIONS, 'invalid classification')
    if data['classification'] != 'lightweight':
        require(text(data['deliberation_ref']), 'material changes require a two-pass deliberation reference')
    else:
        require(data['deliberation_ref'] is None or text(data['deliberation_ref']), 'invalid deliberation reference')
    reads = data['read_set']
    require(isinstance(reads, list) and len(reads) >= 2, 'read_set must include AGENTS and canonical guide')
    paths = set()
    for read in reads:
        keys(read, READ_KEYS, 'read_set entry')
        require(text(read['path']) and isinstance(read['revision'], str)
                and SHA.fullmatch(read['revision']) is not None, 'read_set requires full revisions')
        require(read['path'] not in paths, 'duplicate read_set path')
        paths.add(read['path'])
    require('AGENTS.md' in paths and data['protocol_ref'] in paths, 'missing required startup sources')
    guide = next(r for r in reads if r['path'] == data['protocol_ref'])
    require(guide['revision'] == protocol.group(1), 'canonical read revision mismatch')
    agents = next(r for r in reads if r['path'] == 'AGENTS.md')
    require(agents['revision'] == data['head_sha'], 'AGENTS must be reread at current PR head')
    coordination = data['coordination']
    keys(coordination, COORDINATION_KEYS, 'coordination')
    require(text(coordination['task_ref']) and text(coordination['session_id']),
            'task reference and actual session identifier required')
    require(coordination['session_id'].strip().casefold() not in
            PLACEHOLDER_IDENTITIES, 'actual session identifier required')
    require('<' not in coordination['session_id'] and '>' not in coordination['session_id'],
            'replace session identifier placeholders')
    distinct_strings(coordination['files'], 1, 'claimed files')
    for path in coordination['files']:
        require(path == path.strip() and not path.startswith('/') and '\\' not in path
                and ':' not in path and '<' not in path and '>' not in path
                and all(part not in ('', '.', '..') for part in path.rstrip('/').split('/')),
                'claimed files must be repository-relative paths or directory prefixes')
    distinct_strings(coordination['interfaces'], 0, 'claimed interfaces')
    recheck = coordination['recheck_at']
    require(isinstance(recheck, str) and re.fullmatch(
            RECHECK_PATTERN, recheck) is not None,
            'recheck_at must be a UTC timestamp YYYY-MM-DDTHH:MM:SSZ')
    try:
        datetime.strptime(recheck, '%Y-%m-%dT%H:%M:%SZ')
    except ValueError as exc:
        raise ReceiptError('invalid recheck_at calendar date') from exc
    # Historical receipts remain inspectable; the worker must recheck live claims.
    # A timestamp or self-reported acknowledgment is never a distributed lock.
    overlap = coordination['overlap']
    keys(overlap, OVERLAP_KEYS, 'overlap')
    require(overlap['status'] in OVERLAP_STATUSES, 'invalid overlap status')
    distinct_strings(overlap['inspected_refs'], 1, 'inspected work references')
    distinct_strings(overlap['acknowledgment_refs'], 0, 'split acknowledgment references')
    if overlap['status'] == 'split':
        require(bool(overlap['acknowledgment_refs']), 'split requires counterpart acknowledgment references')
    if overlap['status'] == 'clear':
        require(not overlap['acknowledgment_refs'], 'clear overlap cannot declare split acknowledgments')
    if pr['draft'] is not True:
        require(overlap['status'] != 'blocked', 'unresolved overlap must remain draft')
    integration = coordination['integration']
    keys(integration, INTEGRATION_KEYS, 'integration')
    require(all(text(integration[k]) for k in ('repository', 'branch', 'owner')),
            'integration repository, branch and owner (or unassigned) required')
    full_sha(integration['base_sha'], 'integration base_sha')
    checks = data['validation']
    require(isinstance(checks, list) and len(checks) >= 1, 'validation result required, including not_run')
    for check in checks:
        keys(check, VALIDATION_KEYS, 'validation entry')
        require(text(check['command']) and text(check['evidence']), 'validation command and evidence required')
        require(check['result'] in VALIDATION_RESULTS, 'invalid validation result')
    keys(data['handoff'], HANDOFF_KEYS, 'handoff')
    require(all(text(data['handoff'][k]) for k in ('owner', 'next_action', 'stop_condition')),
            'handoff fields required')
    acknowledgment = data['handoff']['acknowledgment']
    keys(acknowledgment, ACKNOWLEDGMENT_KEYS, 'handoff acknowledgment')
    require(acknowledgment['status'] in ACKNOWLEDGMENT_STATUSES, 'invalid handoff acknowledgment status')
    receiver = acknowledgment['receiver_session']
    require(receiver is None or text(receiver), 'invalid receiver session')
    if acknowledgment['status'] == 'accepted':
        require(text(receiver) and text(acknowledgment['reference']),
                'accepted handoff requires receiver session and acknowledgment reference')
        require(receiver.strip().casefold() != coordination['session_id'].strip().casefold(),
                'a worker cannot acknowledge its own handoff')
        require(receiver.strip().casefold() not in PLACEHOLDER_IDENTITIES,
                'accepted handoff requires an actual receiver session')
        require('<' not in receiver and '>' not in receiver,
                'replace receiver session placeholders')
    else:
        require(acknowledgment['reference'] is None, 'pending handoff cannot claim an acknowledgment reference')
    keys(data['review'], REVIEW_KEYS, 'review')
    review = data['review']
    require(review['status'] in REVIEW_STATUSES, 'invalid review status')
    require(review['reference'] is None or text(review['reference']), 'invalid review reference')
    if review['status'] == 'complete':
        require(text(review['reference']), 'completed review needs a reference; human must verify it')
    if pr.get('draft') is not True and data['classification'] != 'lightweight':
        require(review['status'] == 'complete', 'material changes remain draft until review is recorded')
    return data


# Exceptions the workflow has always converted into a refusal (exit 1).
REFUSALS = (ReceiptError, OSError, KeyError, TypeError, AttributeError, ValueError, RecursionError)
ACCEPTED_NOTE = ('Receipt shape and event revisions checked. '
                 'Reading, truth, authorization and review are NOT attested.')


def build_event(body, base, head, draft=False, repository=DEFAULT_REPOSITORY):
    """The subset of a GitHub pull_request event that validate() reads."""
    return {'repository': {'full_name': repository},
            'pull_request': {'body': body, 'draft': bool(draft),
                             'base': {'sha': base}, 'head': {'sha': head}}}


def body_for(receipt):
    """Wrap a receipt object in the markers and fence a PR body must carry."""
    return f'{START}\n```json\n{json.dumps(receipt, indent=2)}\n```\n{END}\n'


# ---------------------------------------------------------------- skeleton

PLACEHOLDER_KEY = '$placeholder'


def placeholder(hint):
    """A self-describing value of the wrong type: every validator rule refuses it."""
    return {PLACEHOLDER_KEY: hint}


def _git(*args, cwd=ROOT):
    return subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def _origin_repository(cwd=ROOT):
    try:
        url = _git('remote', 'get-url', 'origin', cwd=cwd)
    except (OSError, subprocess.CalledProcessError):
        return None
    match = re.search(r'github\.com[/:]([^/]+/[^/]+?)(?:\.git)?/?$', url)
    return match.group(1) if match else None


def skeleton(checkin_url, session, files=None, base=None, head=None, guide_sha=None,
             repository=None, integration_branch=None, cwd=ROOT):
    """A receipt with git-derived facts filled and every other field a placeholder.

    Filled: version, repository, base_sha, head_sha, the AGENTS.md read at head,
    the START_HERE guide read (at guide_sha, default head when the file exists
    there), coordination.task_ref/session_id, files when given, and the
    integration repository/branch/base when the base was derived from the
    integration branch. Everything else is placeholder(), which the validator
    rejects, so a forgotten field cannot pass.
    """
    head = head or _git('rev-parse', 'HEAD', cwd=cwd)
    if base is None:
        branch = integration_branch or DEFAULT_INTEGRATION_BRANCH
        base = _git('merge-base', 'HEAD', 'origin/' + branch, cwd=cwd)
        integration_branch = branch
    repository = repository or _origin_repository(cwd) or placeholder('owner/repo of the PR')
    if guide_sha is None:
        try:
            _git('cat-file', '-e', head + ':docs/collaboration/START_HERE.md', cwd=cwd)
            guide_sha = head
        except (OSError, subprocess.CalledProcessError):
            guide_sha = None
    if guide_sha is not None:
        full_sha(guide_sha, 'guide SHA')
        protocol_ref = ('https://github.com/dababiyoda/uniimente-kernel/blob/'
                        f'{guide_sha}/docs/collaboration/START_HERE.md')
        guide_read = {'path': protocol_ref, 'revision': guide_sha}
    else:
        protocol_ref = placeholder('pinned START_HERE.md URL at the kernel commit you read')
        guide_read = {'path': placeholder('same URL as protocol_ref'),
                      'revision': placeholder('40-character guide SHA')}
    full_sha(base, 'base'); full_sha(head, 'head')
    ph = placeholder
    return {
        'version': VERSION,
        'repository': repository,
        'base_sha': base,
        'head_sha': head,
        'protocol_ref': protocol_ref,
        'intent_refs': [ph('intent ID or source; at least one')],
        'read_set': [{'path': 'AGENTS.md', 'revision': head}, guide_read],
        'scope': ph('bounded outcome'),
        'classification': ph('one of: ' + ', '.join(CLASSIFICATIONS)),
        'deliberation_ref': ph('two-pass deliberation reference; null only when lightweight'),
        'validation': [{'command': ph('actual command or check'),
                        'result': ph('one of: ' + ', '.join(VALIDATION_RESULTS)),
                        'evidence': ph('result or reason not run')}],
        'limitations': [ph('unknown or unverified claim; [] only if truly none')],
        'rollback': ph('scoped reversible steps preserving evidence'),
        'coordination': {
            'task_ref': checkin_url,
            'session_id': session,
            'files': list(files) if files else [ph('repo-relative path or directory prefix')],
            'interfaces': [ph('shared interface claimed; [] if none')],
            'recheck_at': ph('next recheck as YYYY-MM-DDTHH:MM:SSZ'),
            'overlap': {
                'status': ph('one of: ' + ', '.join(OVERLAP_STATUSES)),
                'inspected_refs': [ph('open work and board inspected; at least one')],
                'acknowledgment_refs': [ph('counterpart acknowledgments for split; [] otherwise')],
            },
            'integration': {
                'repository': repository,
                'branch': integration_branch or ph('destination branch the PR targets'),
                'base_sha': base,
                'owner': ph('integration owner, or unassigned'),
            },
        },
        'handoff': {
            'owner': ph('next owner, or unassigned'),
            'next_action': ph('specific next action'),
            'stop_condition': ph('boundary'),
            'acknowledgment': {
                'status': ph('one of: ' + ', '.join(ACKNOWLEDGMENT_STATUSES) + ' (pending until another session accepts)'),
                'receiver_session': ph('null, or the receiving session ID'),
                'reference': ph('null while pending; acknowledgment reference when accepted'),
            },
        },
        'review': {
            'status': ph('one of: ' + ', '.join(REVIEW_STATUSES)),
            'reference': ph('null, or the review reference when complete'),
        },
    }


# ---------------------------------------------------------------- docs

def load_schema(path=SCHEMA_PATH):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _type_of(node, defs=None):
    defs = defs or {}
    if '$ref' in node:
        node = defs.get(node['$ref'].rsplit('/', 1)[1], {})
    if 'anyOf' in node:
        return ' | '.join(_type_of(option, defs) for option in node['anyOf'])
    if 'const' in node:
        return 'const ' + json.dumps(node['const'])
    kind = node.get('type', '')
    kind = ' | '.join(kind) if isinstance(kind, list) else kind
    if kind == 'array' and isinstance(node.get('items'), dict):
        item = node['items']
        kind = 'array of ' + ('object' if item.get('type') == 'object' else _type_of(item, defs))
    return kind


def _constraints(node, defs=None):
    defs = defs or {}
    if '$ref' in node:
        node = defs.get(node['$ref'].rsplit('/', 1)[1], {})
    parts = []
    for option in node.get('anyOf', ()):
        inner = _constraints(option, defs)
        if inner:
            parts.append(inner)
    if 'enum' in node:
        parts.append('one of ' + ', '.join('`%s`' % json.dumps(v) for v in node['enum']))
    if 'pattern' in node:
        parts.append('pattern `%s`' % node['pattern'])
    if 'format' in node:
        parts.append('format `%s`' % node['format'])
    if 'minItems' in node:
        parts.append('at least %d item(s)' % node['minItems'])
    if node.get('uniqueItems'):
        parts.append('unique items')
    item = node.get('items')
    if isinstance(item, dict) and item.get('type') != 'object':
        inner = _constraints(item, defs)
        if inner:
            parts.append('each item: ' + inner)
    return '; '.join(parts)


def _rows(node, prefix, defs):
    if '$ref' in node:
        node = defs[node['$ref'].rsplit('/', 1)[1]]
    required = set(node.get('required', ()))
    for name, child in node.get('properties', {}).items():
        resolved = defs[child['$ref'].rsplit('/', 1)[1]] if '$ref' in child else child
        path = prefix + name
        yield (path, _type_of(resolved, defs), 'yes' if name in required else 'no',
               _constraints(resolved, defs), child.get('description', resolved.get('description', '')))
        if resolved.get('type') == 'object':
            yield from _rows(resolved, path + '.', defs)
        item = resolved.get('items')
        if isinstance(item, dict):
            item = defs[item['$ref'].rsplit('/', 1)[1]] if '$ref' in item else item
            if item.get('type') == 'object':
                yield from _rows(item, path + '[].', defs)


def render_doc(schema=None):
    schema = schema or load_schema()
    defs = schema.get('$defs', {})
    cell = lambda value: str(value).replace('|', '\\|').replace('\n', ' ')
    lines = [
        '# Collaboration receipt contract (generated)',
        '',
        '<!-- Generated by `python scripts/collaboration_receipt.py docs` from',
        '     contracts/collaboration-receipt.schema.json. Do not edit by hand. -->',
        '',
        schema['description'],
        '',
        'Source of truth: `contracts/collaboration-receipt.schema.json` (shape) and',
        '`scripts/collaboration_receipt.py` (enforcement, including the rules below that',
        'JSON Schema cannot express). `tests/unit/test_collaboration_receipt.py` keeps',
        'them in step. How to fill a receipt: `docs/collaboration/RECEIPT.md`.',
        '',
        '## Commands',
        '',
        '```sh',
        '# Validate a GitHub event file (what CI runs)',
        'python scripts/collaboration_receipt.py check --event "$GITHUB_EVENT_PATH"',
        '# Validate a local PR body against the revisions the PR will carry',
        'python scripts/collaboration_receipt.py check --body pr-body.md \\',
        '    --base "$(git merge-base HEAD origin/%s)" --head "$(git rev-parse HEAD)" --draft' % DEFAULT_INTEGRATION_BRANCH,
        '# Print a receipt with git facts filled and every other field a rejected placeholder',
        'python scripts/collaboration_receipt.py skeleton --checkin-url <task URL> --session <session ID> --files <path> ...',
        '# Regenerate this file',
        'python scripts/collaboration_receipt.py docs',
        '```',
        '',
        'Skeleton placeholders are objects of the form `{"%s": "<hint>"}`; every' % PLACEHOLDER_KEY,
        'validator rule refuses them, so any field left unfilled fails the check.',
        '',
        '## Fields',
        '',
        '| Path | Type | Required | Constraints | Meaning |',
        '| --- | --- | --- | --- | --- |',
    ]
    for row in _rows(schema, '', defs):
        lines.append('| `%s` | %s |' % (row[0], ' | '.join(cell(v) for v in row[1:])))
    lines += ['', '## Rules enforced only by the validator', '']
    lines += ['%d. %s' % (i, rule) for i, rule in
              enumerate(schema['x-uniimente-python-only-rules'], 1)]
    lines += ['', '## What a passing check does not attest', '', schema['x-uniimente-not-attested'], '']
    return '\n'.join(lines)


# ---------------------------------------------------------------- CLI

def _check(args):
    if args.event:
        event = json.loads(Path(args.event).read_text(encoding='utf-8'))
    else:
        body = Path(args.body).read_text(encoding='utf-8')
        event = build_event(body, args.base, args.head, args.draft, args.repository)
    validate(event)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    check = sub.add_parser('check', help='validate a receipt')
    source = check.add_mutually_exclusive_group(required=True)
    source.add_argument('--event', help='GitHub pull_request event JSON (e.g. $GITHUB_EVENT_PATH)')
    source.add_argument('--body', help='PR body markdown file; builds the event locally')
    check.add_argument('--base', help='PR base SHA (with --body)')
    check.add_argument('--head', help='PR head SHA (with --body)')
    check.add_argument('--draft', action='store_true', help='treat the PR as draft (with --body)')
    check.add_argument('--repository', default=DEFAULT_REPOSITORY, help='owner/repo (with --body)')
    skel = sub.add_parser('skeleton', help='print a receipt skeleton')
    skel.add_argument('--checkin-url', required=True, help='task/check-in reference')
    skel.add_argument('--session', required=True, help='actual session identifier')
    skel.add_argument('--files', nargs='*', default=None, help='claimed repo-relative paths')
    skel.add_argument('--base', help='PR base SHA (default: merge-base with origin/<integration branch>)')
    skel.add_argument('--integration-branch', default=None,
                      help='destination branch (default %s)' % DEFAULT_INTEGRATION_BRANCH)
    skel.add_argument('--guide-sha', help='kernel commit at which START_HERE.md was read (default HEAD)')
    skel.add_argument('--repository', help='owner/repo (default: origin remote)')
    docs = sub.add_parser('docs', help='regenerate %s' % DOC_PATH.relative_to(ROOT))
    docs.add_argument('--check', action='store_true', help='fail if the file is stale instead of writing')
    args = parser.parse_args(argv)

    if args.command == 'check':
        if args.body and not (args.base and args.head):
            parser.error('--body requires --base and --head')
        try:
            _check(args)
        except REFUSALS as exc:
            print('Collaboration receipt refused: ' + str(exc), file=sys.stderr)
            return 1
        print(ACCEPTED_NOTE)
        return 0
    if args.command == 'skeleton':
        data = skeleton(args.checkin_url, args.session, args.files, base=args.base,
                        guide_sha=args.guide_sha, repository=args.repository,
                        integration_branch=args.integration_branch)
        print(json.dumps(data, indent=2))
        return 0
    rendered = render_doc()
    if args.check:
        current = DOC_PATH.read_text(encoding='utf-8') if DOC_PATH.exists() else ''
        if current != rendered:
            print('%s is stale; run: python scripts/collaboration_receipt.py docs'
                  % DOC_PATH.relative_to(ROOT), file=sys.stderr)
            return 1
        return 0
    DOC_PATH.write_text(rendered, encoding='utf-8')
    print('wrote ' + str(DOC_PATH.relative_to(ROOT)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
