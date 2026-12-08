"""Fixed offline preview validator. Never authenticates a supplied owner JSON."""
import json
import sys
from argparse import Namespace
from pathlib import Path

from iqs_scan.foundation import api as module_contract

from . import refresh_contract as contract
from ._contract_arguments import parse_refresh_args

PROTOCOL='iqs.refresh_validation/1.0.0'


def main(argv=None):
    return module_contract.run_cli_entrypoint(
        lambda: execute(parse_refresh_args(argv)),
        stage="iqs.refresh",
    )


def _read_input(handle, max_bytes):
    if max_bytes is None:
        return handle.read()
    raw = handle.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("refresh_input_too_large")
    return raw


def execute(args: Namespace) -> int:
    try:
        max_bytes = None if args.operation == "inspect-preview" else contract.MAX_BYTES
        if args.input == Path('-'):
            raw = _read_input(sys.stdin.buffer, max_bytes)
        else:
            with args.input.open('rb') as handle:
                raw = _read_input(handle, max_bytes)
        value=json.loads(raw.decode('utf-8-sig'),object_pairs_hook=module_contract.unique_json_object)
        if not isinstance(value,dict):raise ValueError('refresh_object_required')
        if args.operation=='targets':
            if 'ordered_route_targets' not in value:
                raise ValueError('refresh_input_fields')
            result=contract.validate_route_targets(value['ordered_route_targets'],
                provider=value.get('provider'),model=value.get('model'))
        elif args.operation=='policy':
            if 'policy' not in value:raise ValueError('refresh_input_fields')
            result=contract.validate_policy(value['policy'])
        elif args.operation=='request':
            if 'request' not in value:raise ValueError('refresh_input_fields')
            contract.validate_request(value['request']);result=value['request']
        elif args.operation=='preview':
            fields: tuple[str, ...] = ('request','owner_state','created_at','expires_at')
            if not value.keys() >= set(fields):raise ValueError('refresh_input_fields')
            result=contract.create_preview(**{key:value[key] for key in fields})
        elif args.operation == 'frozen-record':
            fields = ('request', 'preview', 'owner_state')
            if not value.keys() >= set(fields):
                raise ValueError('refresh_input_fields')
            result = contract.validate_frozen_record(**{key: value[key] for key in fields})
        elif args.operation == 'inspect-preview':
            fields = ('preview', 'request', 'owner_state', 'now')
            if not value.keys() >= set(fields):
                raise ValueError('refresh_input_fields')
            result = contract.inspect_preview(**{key: value[key] for key in fields})
        else:
            required = ('preview', 'request', 'owner_state')
            if not value.keys() >= set(required):raise ValueError('refresh_input_fields')
            result=contract.validate_preview(
                value['preview'],
                request=value['request'],
                owner_state=value['owner_state'],
                now=value.get('now'),
            )
        print(module_contract.canonical_bytes(dict(protocol=PROTOCOL,status='validated',
            operation=args.operation,input_sha256=contract.digest(value),result=result,
            API_requests=0,database_writes=0,permission_authenticated=False)).decode('utf-8'))
        return 0
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, RecursionError) as error:
        module_contract.record_operation_failure(
            error, "refresh.contract", code="refresh_contract_rejected", refusal=True
        )
        print(json.dumps(dict(protocol=PROTOCOL, status='rejected', operation=args.operation,
            error_code='refresh_contract_rejected', API_requests=0, database_writes=0,
            permission_authenticated=False)))
        return 2
