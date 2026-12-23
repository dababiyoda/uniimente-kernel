#!/usr/bin/env python3
"""Append-only corrections of a collaboration receipt's inspection claims (root cause 7, #346).

A receipt says which sources were read and which checks ran. When such a claim turns out wrong, editing the PR body
erases what was claimed. A correction is instead its own comment on the PR, bound to the exact receipt it corrects by
digest, and it repeats the claim it corrects. The receipt's v2 shape is unchanged (scripts/collaboration_receipt.py).

    receipt_corrections.py digest --body BODY.md                     the digest a correction must name
    receipt_corrections.py check  --body BODY.md --correction C.md   validate before posting
    receipt_corrections.py show   --pr N [--repo OWNER/REPO]         claims as they stand, with every correction

This records what a session says about its own claims. It does not prove that anything was read, and it grants
nothing. ``show`` reads GitHub through ``gh api`` and refuses to answer from a partial read. Standard library only.
"""
import argparse
import copy
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collaboration_receipt as contract  # noqa: E402

START = '<!-- uniimente:receipt-correction -->'
END = '<!-- /uniimente:receipt-correction -->'
VERSION = 1
# What a named source's entry rests on. A v2 read_set entry claims ``read``; the rest are weaker.
BASES = {'read': 'the content was opened at that revision',
         'summarized': 'another model or document described it',
         'inferred': 'its content was guessed from other evidence',
         'linked': 'only a reference to it was seen',
         'present': 'it was in the checkout and not opened'}
# The receipt's identity is not a claim about inspection: changing it makes another receipt.
IDENTITY = ('version', 'repository', 'base_sha', 'head_sha', 'protocol_ref')
OPS = {'basis': 'op path was now', 'changed': 'op path was now', 'correct': 'op pointer was now',
       'withdraw': 'op pointer was'}
WITHDRAWN = {'withdrawn': True}


class CorrectionError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise CorrectionError(message)


def one_block(body, start, end, label):
    require(isinstance(body, str) and body.count(start) == 1 and body.count(end) == 1, f'exactly one {label} required')
    inner = body[body.index(start) + len(start):body.index(end)] if body.index(start) < body.index(end) else ''
    block = re.fullmatch(r'\s*```json\s*\n(.*?)\n```\s*', inner, re.S)
    require(block is not None, f'{label} must be one fenced JSON object')
    try:
        data = json.loads(block.group(1), object_pairs_hook=contract.unique_object,
                          parse_constant=contract.reject_constant)
    except (ValueError, RecursionError) as exc:
        raise CorrectionError(f'invalid {label} JSON') from exc
    require(isinstance(data, dict), f'{label} must be a JSON object')
    return data


def receipt_of(body):
    return one_block(body, contract.START, contract.END, 'receipt')


def digest(receipt):
    """Of the receipt's content, so reflowed JSON keeps its digest and any changed claim changes it."""
    return 'sha256:' + hashlib.sha256(
        json.dumps(receipt, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def _same(a, b):
    """Equal as JSON: 1 is not True."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def _locate(data, pointer):
    require(isinstance(pointer, str) and pointer.startswith('/'), 'pointer must be a JSON pointer such as /validation/0')
    parts = [p.replace('~1', '/').replace('~0', '~') for p in pointer[1:].split('/')]
    require(parts[0] not in IDENTITY, f'{parts[0]} is the receipt\'s identity: write a new receipt')
    parent, node = None, data
    for part in parts:
        parent = node
        if isinstance(node, list):
            require(re.fullmatch(r'0|[1-9]\d*', part) is not None and int(part) < len(node), f'nothing at {pointer}')
            part = int(part)
        else:
            require(isinstance(node, dict) and part in node, f'nothing at {pointer}')
        node = parent[part]
    return parent, part, node


def shape(data):
    contract_keys = 'version receipt session_id reason corrections'
    require(set(data) == set(contract_keys.split()), 'correction: missing or unexpected fields')
    require(type(data['version']) is int and data['version'] == VERSION, 'unsupported correction version')
    require(isinstance(data['receipt'], str) and re.fullmatch(r'sha256:[0-9a-f]{64}', data['receipt']) is not None,
            'receipt must be the digest of the receipt corrected')
    for name in ('session_id', 'reason'):
        require(contract.text(data[name]), name + ' required')
    require(isinstance(data['corrections'], list) and data['corrections'], 'at least one correction required')
    for item in data['corrections']:
        require(isinstance(item, dict) and item.get('op') in OPS, 'op must be one of ' + ', '.join(OPS))
        require(set(item) == set(OPS[item['op']].split()), f'{item["op"]}: fields are {OPS[item["op"]]}')
    return data


def initial(receipt):
    """The claims as the receipt makes them: every read_set entry says ``read``."""
    reads = receipt.get('read_set')
    require(isinstance(reads, list) and all(isinstance(r, dict) and contract.text(r.get('path')) for r in reads),
            'the receipt has no readable read_set')
    return {'claims': copy.deepcopy(receipt), 'changed': {}, 'basis': {r['path']: 'read' for r in reads}}


def apply(state, data):
    """``state`` with every item of one correction applied, or CorrectionError and no change at all."""
    new = copy.deepcopy(state)
    for item in data['corrections']:
        op = item['op']
        if op in ('basis', 'changed'):
            path = item['path']
            require(isinstance(path, str) and path in new['basis'], f'{path!r} is not in the read_set')
        if op == 'basis':
            require(item['now'] in BASES, 'basis must be one of ' + ', '.join(BASES))
            require(item['was'] == new['basis'][path], f'{path}: basis is {new["basis"][path]!r}, not {item["was"]!r}')
            require(item['now'] != item['was'], f'{path}: nothing changes')
            require(item['now'] != 'read', f'{path}: a correction cannot turn a source into one that was read; '
                                           'read it and write a new receipt')
            new['basis'][path] = item['now']
        elif op == 'changed':     # the read stands for its revision; the source has moved on since
            last = new['changed'].get(path) or next(r['revision'] for r in new['claims']['read_set'] if r['path'] == path)
            require(item['was'] == last, f'{path}: last known revision is {last}, not {item["was"]}')
            require(isinstance(item['now'], str) and contract.SHA.fullmatch(item['now']) is not None
                    and item['now'] != item['was'], f'{path}: now must be another full SHA')
            new['changed'][path] = item['now']
        else:
            parent, key, value = _locate(new['claims'], item['pointer'])
            require(_same(value, item['was']), f'{item["pointer"]}: was does not repeat the claim as it stands')
            require(not _same(value, WITHDRAWN), f'{item["pointer"]}: already withdrawn')
            top = item['pointer'].split('/')[1]
            require(top != 'read_set' or re.fullmatch(r'/read_set/\d+/revision', item['pointer']) is not None,
                    'a read_set entry is corrected with basis, changed or its /revision, so its path stays visible')
            if op == 'withdraw':
                require(top != 'read_set', 'withdraw a read with basis: say what it rested on instead')
                parent[key] = dict(WITHDRAWN)
            else:
                require(not _same(item['now'], item['was']), f'{item["pointer"]}: nothing changes')
                require(top != 'read_set' or isinstance(item['now'], str)
                        and contract.SHA.fullmatch(item['now']) is not None, 'revision must be a full SHA')
                parent[key] = item['now']
    return new


def fold(receipt, comments):
    """Claims as they stand after the corrections in ``comments`` (GitHub order: id, body, created_at, updated_at).

    Nothing is dropped: a correction that is malformed, edited after posting, by another session, or that no longer
    matches is returned with the reason it was not applied. One for another version of the receipt is listed apart:
    it holds the claim an edited PR body no longer shows."""
    state, mine = initial(receipt), digest(receipt)
    applied, refused, earlier = [], [], []
    author = (receipt.get('coordination') or {}).get('session_id')
    for c in sorted(comments, key=lambda c: (c['created_at'], c['id'])):
        if START not in (c.get('body') or ''):
            continue
        row = {'comment': c['id'], 'at': c['created_at']}
        try:
            data = shape(one_block(c['body'], START, END, 'correction'))
            row |= {k: data[k] for k in ('session_id', 'reason', 'corrections')}
            require(c['updated_at'] == c['created_at'], 'edited after posting: corrections are append-only')
            if data['receipt'] != mine:
                earlier.append(row | {'receipt': data['receipt']})
                continue
            require(data['session_id'] == author, f'a dispute: only {author} corrects its own claims')
            state = apply(state, data)
            applied.append(row)
        except CorrectionError as exc:
            refused.append(row | {'why': str(exc)})
    reads = [{'path': r['path'], 'revision': r['revision'], 'basis': state['basis'][r['path']],
              'changed_to': state['changed'].get(r['path'])} for r in state['claims']['read_set']]
    return {'receipt': mine, 'session_id': author, 'inspected': [r for r in reads if r['basis'] == 'read'],
            'not_inspected': [r for r in reads if r['basis'] != 'read'], 'claims': state['claims'],
            'applied': applied, 'not_applied': refused, 'for_other_versions': earlier,
            'note': 'What the session says about its own claims. Not proof of reading, and not authority.'}


def _gh(path):
    done = subprocess.run(['gh', 'api', path], capture_output=True, text=True, timeout=60)
    require(done.returncode == 0, 'could not read ' + path.split('?')[0])
    return json.loads(done.stdout)


def fetch(repo, number, get=_gh):
    """(PR body, every comment). GitHub's own count must match, so a short read never looks complete."""
    pr, comments, page = get(f'repos/{repo}/pulls/{number}'), [], 1
    while True:
        batch = get(f'repos/{repo}/issues/{number}/comments?per_page=100&page={page}')
        comments += batch
        if len(batch) < 100:
            break
        page += 1
    require(len(comments) >= pr['comments'], f'incomplete: read {len(comments)} of {pr["comments"]} comments')
    return pr['body'] or '', comments


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('digest', 'check'):
        p = sub.add_parser(name)
        p.add_argument('--body', required=True, help='PR body markdown file holding the receipt')
        if name == 'check':
            p.add_argument('--correction', required=True, help='the comment to post')
    show = sub.add_parser('show')
    show.add_argument('--pr', required=True, type=int)
    show.add_argument('--repo', default=contract.DEFAULT_REPOSITORY)
    args = parser.parse_args(argv)
    try:
        if args.command == 'show':
            print(json.dumps(fold(*(lambda b, c: (receipt_of(b), c))(*fetch(args.repo, args.pr))), indent=1,
                             ensure_ascii=False))
            return 0
        receipt = receipt_of(Path(args.body).read_text(encoding='utf-8'))
        if args.command == 'digest':
            print(digest(receipt))
            return 0
        now = '2000-01-01T00:00:00Z'
        out = fold(receipt, [{'id': 0, 'created_at': now, 'updated_at': now,
                              'body': Path(args.correction).read_text(encoding='utf-8')}])
        require(out['applied'] or out['not_applied'] or out['for_other_versions'], 'exactly one correction required')
        require(not out['for_other_versions'], 'the correction names another receipt; this one is ' + out['receipt'])
        require(not out['not_applied'], (out['not_applied'] or [{}])[0].get('why', ''))
        print('Correction shape and binding checked. Its truth is NOT attested.')
        return 0
    except (CorrectionError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print('Refused: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
