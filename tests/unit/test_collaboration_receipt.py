"""Tests for the collaboration receipt validator, its schema and its skeleton.

The validator is scripts/collaboration_receipt.py (standard library only); the
contract is contracts/collaboration-receipt.schema.json. Schema-sync tests below
derive mutated receipts from the schema so the two cannot drift apart silently.
"""
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / '.github/workflows/collaboration-receipt.yml'
SCRIPT = ROOT / 'scripts/collaboration_receipt.py'
SCHEMA = ROOT / 'contracts/collaboration-receipt.schema.json'
_spec = importlib.util.spec_from_file_location('collaboration_receipt_under_test', SCRIPT)
module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(module)
validate = module.validate
ReceiptError = module.ReceiptError
START, END = module.START, module.END
A, B, C = 'a' * 40, 'b' * 40, 'c' * 40
GUIDE = f'https://github.com/dababiyoda/uniimente-kernel/blob/{C}/docs/collaboration/START_HERE.md'

def receipt():
    return dict(version=2, repository='dababiyoda/example', base_sha=A, head_sha=B,
        protocol_ref=GUIDE, intent_refs=['intent-1'],
        read_set=[dict(path='AGENTS.md', revision=B), dict(path=GUIDE, revision=C)],
        scope='Only contributor metadata', classification='constitutional',
        deliberation_ref='docs/collaboration/decision.json',
        validation=[dict(command='unit tests', result='pass', evidence='local execution')],
        limitations=['Not production proof'], rollback='Revert the scoped commit',
        coordination=dict(task_ref='https://github.com/dababiyoda/example/issues/1',
            session_id='worker-session-01', files=['docs/example.md'], interfaces=[],
            recheck_at='2026-10-22T12:00:00Z',
            overlap=dict(status='clear', inspected_refs=['https://github.com/dababiyoda/example/pulls'], acknowledgment_refs=[]),
            integration=dict(repository='dababiyoda/example', branch='main', base_sha=A, owner='unassigned')),
        handoff=dict(owner='reviewer', next_action='Review draft', stop_condition='No merge permission',
            acknowledgment=dict(status='pending', receiver_session=None, reference=None)),
        review=dict(status='pending', reference=None))

def event(data=None):
    data = receipt() if data is None else data
    return dict(repository=dict(full_name='dababiyoda/example'), pull_request=dict(
        base=dict(sha=A), head=dict(sha=B), draft=True,
        body=f'{START}\n```json\n{json.dumps(data)}\n```\n{END}'))

class ReceiptTests(unittest.TestCase):
    def test_receiver_placeholder_is_refused(self):
        d = receipt()
        d['handoff']['acknowledgment'] = dict(status='accepted', receiver_session='<receiver>', reference='ack-1')
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_file_claims_stay_repository_relative(self):
        for path in ('/etc/passwd', '../../other-repo/a', 'docs/../a', 'C:\\a', '<file>', 'docs//a'):
            d = receipt(); d['coordination']['files'] = [path]
            with self.subTest(path=path), self.assertRaises(ReceiptError): validate(event(d))
        d = receipt(); d['coordination']['files'] = ['docs/']
        validate(event(d))

    def test_obvious_session_placeholder_is_refused(self):
        d = receipt(); d['coordination']['session_id'] = '<actual session ID>'
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_valid_draft(self):
        self.assertEqual(validate(event())['head_sha'], B)
    def test_lightweight_needs_no_deliberation(self):
        d = receipt(); d.update(classification='lightweight', deliberation_ref=None)
        e = event(d); e['pull_request']['draft'] = False
        validate(e)
    def test_negative_and_unrun_checks_are_preserved(self):
        for result in ('fail', 'not_run'):
            d = receipt(); d['validation'][0]['result'] = result
            self.assertEqual(validate(event(d))['validation'][0]['result'], result)
    def test_missing_receipt(self):
        e = event(); e['pull_request']['body'] = 'no receipt'
        with self.assertRaises(ReceiptError): validate(e)
    def test_duplicate_receipt(self):
        e = event(); e['pull_request']['body'] *= 2
        with self.assertRaises(ReceiptError): validate(e)
    def test_duplicate_json_key(self):
        e = event(); e['pull_request']['body'] = e['pull_request']['body'].replace('"version": 2', '"version": 2, "version": 2')
        with self.assertRaises(ReceiptError): validate(e)
    def test_reversed_markers(self):
        e = event(); e['pull_request']['body'] = END + '\n{}\n' + START
        with self.assertRaises(ReceiptError): validate(e)
    def test_stale_base(self):
        e = event(); e['pull_request']['base']['sha'] = C
        with self.assertRaises(ReceiptError): validate(e)
    def test_stale_head(self):
        e = event(); e['pull_request']['head']['sha'] = C
        with self.assertRaises(ReceiptError): validate(e)
    def test_other_repository(self):
        e = event(); e['repository']['full_name'] = 'other/repo'
        with self.assertRaises(ReceiptError): validate(e)
    def test_floating_guide(self):
        d = receipt(); d['protocol_ref'] = GUIDE.replace(C, 'main')
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_missing_required_read(self):
        d = receipt(); d['read_set'][0]['path'] = 'README.md'
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_inconsistent_guide_revision(self):
        d = receipt(); d['read_set'][1]['revision'] = A
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_no_material_deliberation(self):
        d = receipt(); d['deliberation_ref'] = None
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_unknown_field(self):
        d = receipt(); d['self_authorized'] = True
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_empty_handoff(self):
        d = receipt(); d['handoff']['next_action'] = ''
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_non_draft_pending_review(self):
        e = event(); e['pull_request']['draft'] = False
        with self.assertRaises(ReceiptError): validate(e)
    def test_complete_review_is_metadata_only(self):
        d = receipt(); d['review'] = dict(status='complete', reference='https://github.com/owner/repo/pull/1#review')
        e = event(d); e['pull_request']['draft'] = False
        validate(e)  # Existence/independence is explicitly not authenticated.
    def test_shell_text_is_inert(self):
        d = receipt(); d['scope'] = '$(touch /tmp/DO_NOT_EXECUTE); __import__("os")'
        self.assertEqual(validate(event(d))['scope'], d['scope'])
    def test_boolean_version_is_not_integer_version(self):
        d = receipt(); d['version'] = True
        with self.assertRaises(ReceiptError): validate(event(d))
    def test_malformed_json(self):
        e = event(); e['pull_request']['body'] = f'{START}\n```json\n{{\n```\n{END}'
        with self.assertRaises(ReceiptError): validate(e)
    def test_wrong_event(self):
        with self.assertRaises(ReceiptError): validate({})
    def test_non_finite_json(self):
        e = event(); e['pull_request']['body'] = e['pull_request']['body'].replace('"version": 2', '"version": NaN')
        with self.assertRaises(ReceiptError): validate(e)
    def test_oversized_body(self):
        e = event(); e['pull_request']['body'] += 'x' * 65537
        with self.assertRaises(ReceiptError): validate(e)

    def test_v1_is_not_silently_grandfathered(self):
        d = receipt(); d['version'] = 1
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_agents_revision_must_match_current_head(self):
        d = receipt(); d['read_set'][0]['revision'] = A
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_missing_coordination_or_fields(self):
        d = receipt(); del d['coordination']
        with self.assertRaises(ReceiptError): validate(event(d))
        for key in receipt()['coordination']:
            with self.subTest(key=key):
                d = receipt(); del d['coordination'][key]
                with self.assertRaises(ReceiptError): validate(event(d))

    def test_blank_or_placeholder_session_identity(self):
        for value in (None, [], '', '   ', 'unassigned', 'UNKNOWN'):
            with self.subTest(value=value):
                d = receipt(); d['coordination']['session_id'] = value
                with self.assertRaises(ReceiptError): validate(event(d))

    def test_claimed_files_cannot_be_empty_duplicate_or_malformed(self):
        for value in (None, 'docs/a.md', [], [''], ['x', ' x '], [False]):
            with self.subTest(value=value):
                d = receipt(); d['coordination']['files'] = value
                with self.assertRaises(ReceiptError): validate(event(d))

    def test_bad_recheck_dates_and_non_utc_are_refused(self):
        for value in ('tomorrow', '2026-02-30T12:00:00Z', '2026-10-22T25:00:00Z',
                      '2026-10-22T12:00:00+00:00', '2026-10-22T12:00:00', '', None, 1):
            with self.subTest(value=value):
                d = receipt(); d['coordination']['recheck_at'] = value
                with self.assertRaises(ReceiptError): validate(event(d))

    def test_historical_receipt_is_not_a_live_lock(self):
        d = receipt(); d['coordination']['recheck_at'] = '2020-01-01T00:00:00Z'
        validate(event(d))  # Syntax check only; a worker must refresh expired claims.

    def test_overlap_search_reference_required(self):
        d = receipt(); d['coordination']['overlap']['inspected_refs'] = []
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_split_needs_counterpart_acknowledgment_reference(self):
        d = receipt(); d['coordination']['overlap']['status'] = 'split'
        with self.assertRaises(ReceiptError): validate(event(d))
        d['coordination']['overlap']['acknowledgment_refs'] = ['https://github.com/dababiyoda/example/issues/1#issuecomment-2']
        validate(event(d))  # Reference authentication remains the reviewer's job.

    def test_clear_overlap_cannot_claim_a_split(self):
        d = receipt(); d['coordination']['overlap']['acknowledgment_refs'] = ['split-ack']
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_blocked_overlap_remains_draft_even_with_completed_review(self):
        d = receipt(); d['coordination']['overlap']['status'] = 'blocked'
        d['review'] = dict(status='complete', reference='review')
        validate(event(d))
        e = event(d); e['pull_request']['draft'] = False
        with self.assertRaises(ReceiptError): validate(e)

    def test_blocked_overlap_refuses_even_lightweight_non_draft(self):
        d = receipt(); d.update(classification='lightweight', deliberation_ref=None)
        d['coordination']['overlap']['status'] = 'blocked'
        e = event(d); e['pull_request']['draft'] = False
        with self.assertRaises(ReceiptError): validate(e)

    def test_integration_requires_pinned_destination(self):
        for key, value in [('repository', ''), ('branch', None), ('base_sha', 'main'), ('owner', '')]:
            with self.subTest(key=key):
                d = receipt(); d['coordination']['integration'][key] = value
                with self.assertRaises(ReceiptError): validate(event(d))

    def test_real_receiver_metadata_acceptance(self):
        d = receipt(); d['handoff']['acknowledgment'] = dict(
            status='accepted', receiver_session='receiver-session-02', reference='handoff-comment')
        validate(event(d))

    def test_self_handoff_is_refused(self):
        for receiver in ('worker-session-01', ' WORKER-SESSION-01 '):
            d = receipt(); d['handoff']['acknowledgment'] = dict(
                status='accepted', receiver_session=receiver, reference='handoff-comment')
            with self.assertRaises(ReceiptError): validate(event(d))

    def test_accepted_handoff_needs_actual_receiver_and_reference(self):
        for receiver, reference in [(None, 'ack'), ('unassigned', 'ack'), ('receiver', None), ('receiver', '')]:
            with self.subTest(receiver=receiver, reference=reference):
                d = receipt(); d['handoff']['acknowledgment'] = dict(
                    status='accepted', receiver_session=receiver, reference=reference)
                with self.assertRaises(ReceiptError): validate(event(d))

    def test_pending_handoff_does_not_fabricate_acknowledgment(self):
        d = receipt(); d['handoff']['acknowledgment']['reference'] = 'pretend-ack'
        with self.assertRaises(ReceiptError): validate(event(d))

    def test_pending_handoff_can_name_receiver_without_claiming_acceptance(self):
        d = receipt(); d['handoff']['acknowledgment']['receiver_session'] = 'receiver-session-02'
        validate(event(d))

    def test_pending_handoff_does_not_block_reviewed_pr(self):
        d = receipt(); d['review'] = dict(status='complete', reference='review')
        e = event(d); e['pull_request']['draft'] = False
        validate(e)  # Receiver acceptance is not mandatory before every PR's work is done.

    def test_event_type_errors_are_receipt_errors(self):
        for key, value in [('repository', None), ('repository', []), ('pull_request', []), ('pull_request', None)]:
            with self.subTest(key=key, value=value):
                e = event(); e[key] = value
                with self.assertRaises(ReceiptError): validate(e)
        for key, value in [('base', None), ('head', 'sha'), ('draft', 'true'), ('draft', None)]:
            with self.subTest(key=key, value=value):
                e = event(); e['pull_request'][key] = value
                with self.assertRaises(ReceiptError): validate(e)

    def test_nested_type_errors_are_receipt_errors(self):
        cases = [('coordination',), ('coordination', 'overlap'), ('coordination', 'integration'),
                 ('handoff',), ('handoff', 'acknowledgment'), ('review',)]
        for path in cases:
            for value in (None, [], 'not-an-object', True):
                with self.subTest(path=path, value=value):
                    d = receipt(); target = d
                    for key in path[:-1]: target = target[key]
                    target[path[-1]] = value
                    with self.assertRaises(ReceiptError): validate(event(d))

    def test_workflow_runs_the_script_with_least_privilege(self):
        workflow = WORKFLOW.read_text()
        self.assertIn('permissions:\n  contents: read\njobs:', workflow)
        for forbidden in ('pull_request_target:', '${{', 'secrets.', 'contents: write',
                          'shell: python', 'def validate', 'write-all', 'pip install', 'secrets:'):
            self.assertNotIn(forbidden, workflow)
        checkouts = workflow.count('uses: actions/checkout@')
        self.assertGreaterEqual(checkouts, 1)
        self.assertEqual(workflow.count('persist-credentials: false'), checkouts)
        self.assertEqual(workflow.count('sparse-checkout: scripts/collaboration_receipt.py'), checkouts)
        self.assertIn('run: python3 scripts/collaboration_receipt.py check --event "$GITHUB_EVENT_PATH"', workflow)
        self.assertIn('workflow_call:', workflow)
        self.assertIn('timeout-minutes: 2', workflow)
        self.assertIn('types: [opened, reopened, synchronize, edited, ready_for_review, converted_to_draft]', workflow)

    def test_script_uses_standard_library_only(self):
        imports = set(re.findall(r'^(?:import|from) (\w+)', SCRIPT.read_text(), re.M))
        self.assertLessEqual(imports, {'argparse', 'json', 're', 'subprocess', 'sys', 'datetime', 'pathlib'})


SCHEMA_DOC = json.loads(SCHEMA.read_text())
DEFS = SCHEMA_DOC['$defs']
STRAY = object()


def resolve(node):
    while '$ref' in node:
        node = DEFS[node['$ref'].rsplit('/', 1)[1]]
    return node


def allowed_types(node):
    node = resolve(node)
    if 'anyOf' in node:
        return set().union(*(allowed_types(option) for option in node['anyOf']))
    kind = node['type']
    return set(kind) if isinstance(kind, list) else {kind}


def schema_nodes(node=None, path=()):
    """Yield (path, node) for every property; array items appear as index 0."""
    node = resolve(SCHEMA_DOC if node is None else node)
    for name, child in node.get('properties', {}).items():
        child_path = path + (name,)
        yield child_path, child
        resolved = resolve(child)
        if resolved.get('type') == 'object':
            yield from schema_nodes(resolved, child_path)
        if resolved.get('type') == 'array':
            item = resolve(resolved['items'])
            if item.get('type') == 'object':
                yield from schema_nodes(item, child_path + (0,))


def object_nodes():
    yield (), SCHEMA_DOC
    for path, node in schema_nodes():
        resolved = resolve(node)
        if resolved.get('type') == 'object':
            yield path, resolved
        if resolved.get('type') == 'array' and resolve(resolved['items']).get('type') == 'object':
            yield path + (0,), resolve(resolved['items'])


def get(data, path):
    for key in path:
        data = data[key]
    return data


def put(data, path, value):
    get(data, path[:-1])[path[-1]] = value
    return data


def rejected(data, draft=True):
    e = event(data); e['pull_request']['draft'] = draft
    try:
        validate(e)
    except ReceiptError:
        return True
    return False


# Cross-field context an enum value needs before the validator can accept it.
ENUM_CONTEXT = {
    ('coordination', 'overlap', 'status'): {
        'split': lambda d: put(d, ('coordination', 'overlap', 'acknowledgment_refs'), ['ack-1'])},
    ('handoff', 'acknowledgment', 'status'): {
        'accepted': lambda d: d['handoff'].update(acknowledgment=dict(
            status='accepted', receiver_session='receiver-02', reference='ack-1'))},
    ('review', 'status'): {
        'complete': lambda d: put(d, ('review', 'reference'), 'review-1')},
}
ENUM_CONSTANTS = {
    ('classification',): 'CLASSIFICATIONS',
    ('validation', 0, 'result'): 'VALIDATION_RESULTS',
    ('coordination', 'overlap', 'status'): 'OVERLAP_STATUSES',
    ('handoff', 'acknowledgment', 'status'): 'ACKNOWLEDGMENT_STATUSES',
    ('review', 'status'): 'REVIEW_STATUSES',
}
KEY_CONSTANTS = {
    (): 'RECEIPT_KEYS', ('read_set', 0): 'READ_KEYS', ('coordination',): 'COORDINATION_KEYS',
    ('coordination', 'overlap'): 'OVERLAP_KEYS', ('coordination', 'integration'): 'INTEGRATION_KEYS',
    ('validation', 0): 'VALIDATION_KEYS', ('handoff',): 'HANDOFF_KEYS',
    ('handoff', 'acknowledgment'): 'ACKNOWLEDGMENT_KEYS', ('review',): 'REVIEW_KEYS',
}


class SchemaSyncTests(unittest.TestCase):
    """Every key, type, enum, pattern and cardinality in the schema is enforced, and vice versa."""

    def test_required_keys_match_validator_exactly(self):
        seen = set()
        for path, node in object_nodes():
            seen.add(path)
            with self.subTest(path=path):
                required = set(node['required'])
                self.assertEqual(required, set(node['properties']))
                self.assertIs(node.get('additionalProperties'), False)
                self.assertEqual(required, set(get(receipt(), path)))
                self.assertEqual(required, set(getattr(module, KEY_CONSTANTS[path]).split()))
                for key in sorted(required):
                    d = receipt(); del get(d, path)[key]
                    self.assertTrue(rejected(d), 'validator accepts a receipt without ' + key)
                d = receipt(); get(d, path)['unexpected'] = 'x'
                self.assertTrue(rejected(d))
        self.assertEqual(seen, set(KEY_CONSTANTS), 'every validator key set has a schema object')

    def test_wrong_types_are_rejected(self):
        samples = {'null': None, 'boolean': True, 'integer': 7, 'array': [], 'object': {}, 'number': 1.5}
        for path, node in schema_nodes():
            types = allowed_types(node)
            if 'integer' in types:
                types = types | {'number'}
            for kind, value in samples.items():
                if kind in types:
                    continue
                with self.subTest(path=path, value=value):
                    d = receipt(); put(d, path, value)
                    self.assertTrue(rejected(d), 'validator accepts %r at %s' % (value, path))

    def test_enums_match_validator(self):
        enums = {path: resolve(node)['enum'] for path, node in schema_nodes() if 'enum' in resolve(node)}
        self.assertEqual(set(enums), set(ENUM_CONSTANTS))
        for path, values in enums.items():
            self.assertEqual(tuple(values), getattr(module, ENUM_CONSTANTS[path]))
            for value in values:
                with self.subTest(path=path, value=value):
                    d = receipt(); put(d, path, value)
                    ENUM_CONTEXT.get(path, {}).get(value, lambda d: d)(d)
                    self.assertFalse(rejected(d))
                for wrong in (value.upper(), value + '_x', ' ' + value, ''):
                    with self.subTest(path=path, value=wrong):
                        d = receipt(); put(d, path, wrong)
                        self.assertTrue(rejected(d))

    def test_patterns_and_cardinality_are_enforced(self):
        for path, node in schema_nodes():
            resolved = resolve(node)
            options = [resolve(o) for o in resolved.get('anyOf', [resolved])]
            for option in options:
                if option.get('type') != 'string' or 'pattern' not in option:
                    continue
                for bad in ('', '   ', '<placeholder>' if path[-1] == 'session_id' else 'A' * 40):
                    if re.search(option['pattern'], bad):
                        continue
                    with self.subTest(path=path, value=bad):
                        d = receipt(); put(d, path, bad)
                        self.assertTrue(rejected(d))
            if resolved.get('type') != 'array':
                continue
            current = get(receipt(), path)
            if resolved.get('minItems'):
                with self.subTest(path=path, rule='minItems'):
                    d = receipt(); put(d, path, current[:resolved['minItems'] - 1])
                    self.assertTrue(rejected(d))
            item = resolve(resolved['items'])
            if item.get('type') == 'string' and 'pattern' in item:
                with self.subTest(path=path, rule='item pattern'):
                    d = receipt(); put(d, path, list(current) + ['   '])
                    self.assertTrue(rejected(d))
            if resolved.get('uniqueItems'):
                with self.subTest(path=path, rule='uniqueItems'):
                    d = receipt(); put(d, path, ['same-ref', 'same-ref'])
                    self.assertTrue(rejected(d))

    def test_schema_patterns_are_the_validator_patterns(self):
        props = SCHEMA_DOC['properties']
        self.assertEqual(DEFS['sha']['pattern'], '^' + module.SHA_PATTERN + '$')
        self.assertEqual(props['protocol_ref']['pattern'], '^' + module.PROTOCOL_PATTERN + '$')
        self.assertEqual(DEFS['coordination']['properties']['recheck_at']['pattern'],
                         '^' + module.RECHECK_PATTERN + '$')
        self.assertEqual(props['version']['const'], module.VERSION)

    def test_file_claim_pattern_agrees_with_validator(self):
        pattern = re.compile(DEFS['coordination']['properties']['files']['items']['pattern'])
        corpus = ['docs/a.md', 'docs/', 'docs//', 'a', '.hidden', '...', 'a/.b/c', 'a b/c',
                  '/etc/passwd', '../x', 'docs/../a', 'docs/./a', '.', '..', './', 'docs//a',
                  'C:\\a', 'a:b', '<file>', ' a', 'a ', 'a\t', '/', '//', 'a/./', 'a/..']
        for path in corpus:
            d = receipt(); d['coordination']['files'] = [path]
            with self.subTest(path=path):
                self.assertEqual(pattern.search(path) is not None, not rejected(d))

    def test_python_only_rules_are_documented(self):
        rules = SCHEMA_DOC['x-uniimente-python-only-rules']
        self.assertTrue(rules and all(isinstance(r, str) and r.strip() for r in rules))

    def test_generated_doc_is_current(self):
        doc = ROOT / 'docs/collaboration/RECEIPT-CONTRACT.md'
        self.assertEqual(doc.read_text(), module.render_doc(), 'run: python scripts/collaboration_receipt.py docs')

    @unittest.skipUnless(importlib.util.find_spec('jsonschema'), 'jsonschema not installed')
    def test_examples_validate_against_schema(self):
        import jsonschema
        jsonschema.Draft202012Validator.check_schema(SCHEMA_DOC)
        checker = jsonschema.Draft202012Validator(SCHEMA_DOC)
        variants = [receipt()]
        for path, values in ENUM_CONTEXT.items():
            for value, fix in values.items():
                d = receipt(); put(d, path, value); fix(d); variants.append(d)
        light = receipt(); light.update(classification='lightweight', deliberation_ref=None)
        variants.append(light)
        for d in variants:
            validate(event(d))
            self.assertEqual(list(checker.iter_errors(d)), [])
        self.assertFalse(checker.is_valid(skeleton_receipt()))


def skeleton_receipt(**kw):
    return module.skeleton('https://github.com/dababiyoda/example/issues/1', 'worker-session-01',
                           kw.get('files'), base=A, head=B, guide_sha=C,
                           repository='dababiyoda/example', integration_branch='main')


def placeholder_paths(value, path=()):
    if isinstance(value, dict) and set(value) == {module.PLACEHOLDER_KEY}:
        yield path
    elif isinstance(value, dict):
        for key, child in value.items():
            yield from placeholder_paths(child, path + (key,))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from placeholder_paths(child, path + (index,))


class SkeletonTests(unittest.TestCase):
    def test_git_facts_are_filled(self):
        s = skeleton_receipt(files=['docs/a.md'])
        self.assertEqual((s['base_sha'], s['head_sha']), (A, B))
        self.assertEqual(s['read_set'][0], dict(path='AGENTS.md', revision=B))
        self.assertEqual(s['read_set'][1], dict(path=GUIDE, revision=C))
        self.assertEqual(s['protocol_ref'], GUIDE)
        self.assertEqual(s['coordination']['files'], ['docs/a.md'])
        self.assertEqual(s['coordination']['integration']['base_sha'], A)

    def test_unfilled_skeleton_is_refused(self):
        with self.assertRaises(ReceiptError):
            validate(event(skeleton_receipt()))

    def test_every_placeholder_is_individually_refused(self):
        s = skeleton_receipt()
        paths = list(placeholder_paths(s))
        self.assertGreaterEqual(len(paths), 20)
        for path in paths:
            if isinstance(path[-1], int):  # a placeholder item stands for the whole list
                path = path[:-1]
            with self.subTest(path=path):
                d = receipt(); put(d, path, get(s, path))
                self.assertTrue(rejected(d), 'placeholder accepted at %s' % (path,))
                self.assertTrue(rejected(d, draft=False))

    def test_skeleton_has_exactly_the_receipt_shape(self):
        s = skeleton_receipt(); filled = receipt()
        for path in list(placeholder_paths(s)):
            if isinstance(path[-1], int):
                path = path[:-1]
            put(s, path, get(filled, path))
        self.assertEqual(s, filled)
        validate(event(s))

    def test_skeleton_cli_uses_git_head(self):
        try:
            head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, check=True,
                                  capture_output=True, text=True).stdout.strip()
        except (OSError, subprocess.CalledProcessError):
            self.skipTest('git checkout unavailable')
        out = subprocess.run([sys.executable, str(SCRIPT), 'skeleton', '--checkin-url', 'task-1',
                              '--session', 'worker-session-01', '--base', head, '--files', 'docs/a.md'],
                             check=True, capture_output=True, text=True).stdout
        data = json.loads(out)
        self.assertEqual(data['head_sha'], head)
        self.assertEqual(data['read_set'][0], dict(path='AGENTS.md', revision=head))


class CliTests(unittest.TestCase):
    def run_check(self, data, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            body = Path(tmp) / 'body.md'
            body.write_text(module.body_for(data))
            return subprocess.run([sys.executable, str(SCRIPT), 'check', '--body', str(body),
                                   '--base', A, '--head', B, '--repository', 'dababiyoda/example', *extra],
                                  capture_output=True, text=True)

    def test_body_check_accepts_and_refuses(self):
        ok = self.run_check(receipt(), '--draft')
        self.assertEqual(ok.returncode, 0, ok.stderr)
        self.assertIn('NOT attested', ok.stdout)
        refused = self.run_check(receipt())  # non-draft material change with pending review
        self.assertEqual(refused.returncode, 1)
        self.assertEqual(refused.stderr.strip(),
                         'Collaboration receipt refused: material changes remain draft until review is recorded')

    def test_event_check_and_unreadable_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'event.json'
            path.write_text(json.dumps(event()))
            ok = subprocess.run([sys.executable, str(SCRIPT), 'check', '--event', str(path)],
                                capture_output=True, text=True)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            missing = subprocess.run([sys.executable, str(SCRIPT), 'check', '--event', str(path) + '.absent'],
                                     capture_output=True, text=True)
            self.assertEqual(missing.returncode, 1)
            self.assertTrue(missing.stderr.startswith('Collaboration receipt refused: '))


if __name__ == '__main__':
    unittest.main(verbosity=2)

