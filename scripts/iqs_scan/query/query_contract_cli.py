"""Fixed offline query validator; file paths are trusted process configuration."""
import json
import types
from argparse import Namespace
from pathlib import Path

from iqs_scan.foundation import api as module_contract

from . import (
    query_capabilities_contract,
    query_capabilities_vendor_contract,
    query_pool_assessment_contract,
    query_pool_contract,
    query_pool_scope_contract,
    query_vendor_contract,
)
from . import (
    query_contract as contract,
)
from . import (
    query_facts_contract as facts,
)
from . import (
    query_research_contract as research,
)
from . import (
    query_review_lead_contract as leads,
)
from . import (
    subject_dispatch_contract as subjects,
)
from ._contract_arguments import parse_query_args
from .query_field_assessment import (
    assess_originals,
    assess_pool_inputs,
    assess_vendor_originals,
)

PROTOCOL='iqs.query_validation/1.0.0'
MAX_BYTES=80*1024*1024


def main(argv=None):
    return module_contract.run_cli_entrypoint(
        lambda: execute(parse_query_args(argv)),
        stage="iqs.query",
    )


def _read_fields(document, *fields):
    """Project required inputs for a read operation, without editing its wire."""
    return {field: document[field] for field in fields}


def _request_version(document):
    request = document['request']
    if not isinstance(request, dict):
        raise ValueError('query_contract_input_fields')
    return request.get('schema_version')


def execute(args: Namespace) -> int:
    try:
        with Path(args.input).open('rb') as handle:raw=handle.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise ValueError('query_input_too_large')
        value=json.loads(raw.decode('utf-8'),object_pairs_hook=module_contract.unique_json_object)
        if not isinstance(value,dict):raise ValueError('query_object_required')
        input_sha256 = module_contract.module_digest(value)
        if args.operation.startswith('capabilities-'):
            capabilities = (
                query_capabilities_vendor_contract
                if _request_version(value) == '1.2.0'
                else query_capabilities_contract
            )
            if args.operation=='capabilities-request':
                value = _read_fields(value, 'request')
                result=capabilities.validate_request(value['request'])
            elif args.operation=='capabilities-build':
                value = _read_fields(value, 'request', 'source_context', 'index', 'scope_context')
                result=capabilities.build_response(**value)
            else:
                value = _read_fields(value, 'response', 'request', 'source_context', 'index', 'scope_context')
                result=capabilities.validate_response(**value)
        elif args.operation.startswith('facts-'):
            if args.operation=='facts-capabilities':
                result=facts.capabilities()
            elif args.operation in {'facts-request','facts-query-hash'}:
                value = _read_fields(value, 'request')
                result=(facts.validate_request(value['request']) if args.operation=='facts-request'
                    else facts.query_sha256(value['request']))
            elif args.operation=='facts-build':
                value = _read_fields(value, 'profile_result', 'request', 'owner', 'read_at')
                result=facts.build_response(**value)
            elif args.operation=='facts-export-response':
                value = _read_fields(value, 'response', 'request', 'owner')
                result=facts.validate_export_response(response=value['response'],
                    request=value['request'],owner=value['owner'])
            else:
                value = _read_fields(value, 'response', 'request', 'owner')
                result=facts.validate_response(**value)
        elif args.operation.startswith('research-'):
            if args.operation in {'research-request','research-query-hash'}:
                value = _read_fields(value, 'request')
                result=(research.validate_request(value['request']) if args.operation=='research-request'
                    else research.query_sha256(value['request']))
            elif args.operation=='research-build':
                value = _read_fields(value, 'profile_response', 'request', 'owner')
                result=research.build_response(**value)
            else:
                value = _read_fields(value, 'response', 'request', 'owner')
                result=research.validate_response(**value)
        elif args.operation in {'review-lead-request','review-lead-response'}:
            if args.operation=='review-lead-request':
                value = _read_fields(value, 'request')
                result=leads.validate_request(value['request'])
            else:
                value = _read_fields(value, 'response', 'request', 'owner')
                result=leads.validate_response(**value)
        elif args.operation=='pool-field-assessment':
            value = _read_fields(value, 'inputs', 'store_id', 'at_utc', 'trusted_check_level_receipts',
                                 'field_policy')
            result=assess_pool_inputs(**value)
        elif args.operation.startswith('scoped-pool-'):
            if args.operation=='scoped-pool-index':
                value = _read_fields(value, 'index', 'store_id', 'assessment_context', 'scope_context')
                query_pool_scope_contract.validate_index(**value)
                result={'index_sha256':value['index']['content_sha256'],'validated':True}
            else:
                value = _read_fields(value, 'response', 'request', 'index', 'selected_rows', 'store_id',
                                     'assessment_context', 'scope_context')
                result=query_pool_scope_contract.validate_response(**value)
        elif args.operation.startswith('qualified-pool-'):
            if args.operation=='qualified-pool-index':
                value = _read_fields(value, 'index', 'store_id', 'assessment_context')
                query_pool_assessment_contract.validate_index(**value)
                result={'index_sha256':value['index']['content_sha256'],'validated':True}
            else:
                value = _read_fields(value, 'response', 'request', 'index', 'selected_rows', 'store_id',
                                     'assessment_context')
                result=query_pool_assessment_contract.validate_response(**value)
        elif args.operation=='field-assessment':
            selector=value.get('query_schema_version')
            if 'query_schema_version' not in value:
                selected_assessment = assess_originals
            elif selector=='2.6.0':
                selected_assessment = assess_vendor_originals
            else:raise ValueError('query_contract_input_fields')
            inputs = _read_fields(value, 'rows', 'store_id', 'at_utc',
                                  'trusted_check_level_receipts', 'field_policy')
            result=selected_assessment(**inputs)
        elif args.operation.startswith('pool-'):
            pool: types.ModuleType = query_pool_contract
            if args.operation in {'pool-request','pool-query-hash'}:
                value = _read_fields(value, 'request')
                request_version = _request_version(value)
                if request_version=='2.2.0':
                    pool = query_pool_assessment_contract
                elif request_version=='2.5.0':
                    pool = query_pool_scope_contract
                validated=pool.validate_request(value['request'])
                result=validated if args.operation=='pool-request' else pool.query_sha256(validated)
            elif args.operation=='pool-index':
                value = _read_fields(value, 'index', 'store_id')
                pool.validate_index(value['index'],store_id=value['store_id'])
                result={'index_sha256':value['index']['content_sha256'],'validated':True}
            else:
                value = _read_fields(value, 'response', 'request', 'index', 'selected_rows', 'store_id')
                result=pool.validate_response(**value)
        elif args.operation in ('request','query-hash'):
            value = _read_fields(value, 'request')
            selected = query_vendor_contract if _request_version(value) == '2.6.0' else contract
            selected.validate_request(value['request'])
            result=(value['request'] if args.operation=='request' else selected.query_sha256(value['request']))
        elif args.operation=='originals':
            if value.get('query_schema_version')=='2.6.0':
                selected = query_vendor_contract
            elif 'query_schema_version' in value:
                raise ValueError('query_contract_input_fields')
            else:
                selected = contract
            rows = value['rows']
            if not isinstance(rows,list):raise ValueError('query_contract_input_fields')
            result=[]
            for row in rows:
                original=selected.original_observation(row)
                result.append({'row_sha256':module_contract.module_digest(row),'original':original,
                    'variant_key':contract.observation_variant_key(original)})
        elif args.operation=='bindings':
            if set(value)!={'items'} or not isinstance(value['items'],list):raise ValueError('query_contract_input_fields')
            result=[]
            for item in value['items']:
                if set(item)!={'receipt','observation','payload_sha256','observation_sequence',
                    'ack_sequence','bound_at','store_id'}:raise ValueError('query_contract_input_fields')
                receipt=subjects.validate_receipt(item['receipt'],store_id=item['store_id'])
                binding_input={key:val for key,val in item.items() if key!='store_id'}
                binding=subjects.bind_original(**binding_input)
                result.append({'receipt_input_sha256':module_contract.module_digest({'receipt':item['receipt'],'store_id':item['store_id']}),
                    'receipt':receipt,'binding_input_sha256':module_contract.module_digest(binding_input),'binding':binding})
        else:
            value = _read_fields(value, 'response', 'request', 'owner')
            selected = query_vendor_contract if _request_version(value) == '2.6.0' else contract
            response=(selected.seal_response(value['response'],request=value['request'])
                if args.operation=='seal' else value['response'])
            selected.validate_response(response,expected_request=value['request'],expected_owner=value['owner'])
            result=response
        output={'protocol':PROTOCOL,'operation':args.operation,'status':'validated',
            'input_sha256':input_sha256,'result':result,
            'API_requests':0,'database_writes':0,'identity_attested':False}
        encoded=module_contract.canonical_bytes(output)
        if len(encoded)>MAX_BYTES:raise ValueError('query_output_too_large')
        print(encoded.decode('utf-8'));return 0
    except (ValueError, TypeError, KeyError, OSError, UnicodeError, RecursionError) as error:
        module_contract.record_operation_failure(
            error, "query.contract", code="query_contract_rejected", refusal=True
        )
        print(json.dumps({'protocol': PROTOCOL, 'operation': args.operation, 'status': 'rejected',
            'error_code': 'query_contract_rejected', 'API_requests': 0, 'database_writes': 0, 'identity_attested': False}))
        return 2
