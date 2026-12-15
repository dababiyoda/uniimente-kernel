"""Kernel contract owner. Strict JSON and full Draft 2020-12 validation.

Installed as the same pinned boundary distribution in both organ consumers.
No network reference resolution, permissive optional dependency, or mirror.
"""
import json
from functools import lru_cache
from importlib.resources import files

from jsonschema import Draft202012Validator, FormatChecker


class Resolved(dict):
    """A canonical object a resolver completed. To every consumer it is the plain canonical dict; it also carries
    ``resolutions`` ({canonical field: resolving identity}) so that a field the producer never said is never observed
    as the producer's. Copying it with ``dict(...)`` drops the attribution, and a consumer then sees an object that
    differs from the verified body: those fields are observed untrusted, still under the producer's source."""

    def __init__(self, data=(), resolutions=None):   # also built by generic copies (dataclasses.asdict)
        super().__init__(data)
        self.resolutions = dict(resolutions or {})


def strict_json(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError('duplicate JSON key')
            out[key] = value
        return out
    def invalid(value):
        raise ValueError('non-finite JSON value')
    try:
        return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise ValueError('malformed JSON bytes') from exc


@lru_cache
def validator(name):
    if name not in ('opportunity-packet', 'venture-assessment',
                    'wire-opportunity-packet', 'wire-venture-assessment',
                    'capability-grant', 'workflow-execution'):
        raise ValueError('unregistered contract')
    schema = strict_json(files('contracts').joinpath(name + '.schema.json').read_bytes())
    Draft202012Validator.check_schema(schema)
    checker = FormatChecker()
    def formats(node):
        if isinstance(node, dict):
            if 'format' in node:
                yield node['format']
            for value in node.values():
                yield from formats(value)
        elif isinstance(node, list):
            for value in node:
                yield from formats(value)
    missing = set(formats(schema)) - checker.checkers.keys()
    if missing:
        # jsonschema otherwise treats unavailable format implementations as
        # successful checks. A smaller environment must not weaken admission.
        raise ValueError('required schema format implementation unavailable: ' + ', '.join(sorted(missing)))
    return Draft202012Validator(schema, format_checker=checker)


def validate_contract(payload, name):
    # Re-encode to reject Python NaN/Infinity and non-JSON objects too.
    json.dumps(payload, allow_nan=False)
    errors = sorted(validator(name).iter_errors(payload), key=lambda e: str(list(e.path)))
    if errors:
        raise ValueError(f'{name}: {errors[0].message}')
    return payload
