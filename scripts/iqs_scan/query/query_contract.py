"""Private C06 v2 get_profiles boundary; production capability is not published."""

import base64
import copy
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry, Resource

from iqs_scan import REPO_ROOT
from iqs_scan.answers import api as standard_answers
from iqs_scan.foundation import api as module_contract
from iqs_scan.foundation.api import read_bundled_schema, validate_profile_descriptor

ROOT=REPO_ROOT
API_PROTOCOL = "iqs.query-contract-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "ProfileQueryDialect",
    "parse_utc_timestamp", "query_sha256", "seal_response",
    "observation_variant_key", "index_subject_refs", "original_observation",
    "validate_original_semantics", "validate_owner_observation_reference",
    "validate_subject_ref_shape", "validate_request", "validate_response",
    "profile_query_schema", "load_document",
})
_PROFILE_SCHEMA=read_bundled_schema("quick_scan/query-v2.schema.json")
_PROFILE_VALIDATOR=Draft202012Validator(_PROFILE_SCHEMA,format_checker=FormatChecker())
_SUBJECT_REF_VALIDATOR=Draft202012Validator(_PROFILE_SCHEMA['$defs']['SubjectRef'],format_checker=FormatChecker())
MAX_INPUT_BYTES=None
# Uncapped to match StockWiki; callers/tests may still monkeypatch a finite bound.
MAX_OBSERVATION_BYTES=None
_ANSWER_SCHEMA=read_bundled_schema("answer-content.schema.json")
_ANSWER_REGISTRY: Registry[Any] = Registry[Any]().with_resource(_ANSWER_SCHEMA['$id'], Resource.from_contents(_ANSWER_SCHEMA))


def _portable_schema(schema, schema_id):
    """Apply owner query identity bounds without modifying the archived schema."""
    portable = copy.deepcopy(schema)
    portable['$id'] = schema_id
    portable['properties']['entity_id'] = {'type': 'string', 'minLength': 1, 'maxLength': 160}
    return portable


_PORTABLE_SCHEMA=_portable_schema(read_bundled_schema("observation.schema.json"),
                                  'urn:iqs:stockwiki-portable-observation:1')
_ORIGINAL_VALIDATOR=Draft202012Validator(_PORTABLE_SCHEMA,registry=_ANSWER_REGISTRY,format_checker=FormatChecker())


def profile_query_schema():
    """Return the legacy profile-query schema for enclosing wire contracts."""
    return copy.deepcopy(_PROFILE_SCHEMA)


def _validate_shape(value,kind,*,validator):
    try:
        if MAX_INPUT_BYTES is not None and len(module_contract.canonical_bytes(value))>MAX_INPUT_BYTES:
            raise ValueError('query_input_too_large')
        validator.validate(value)
    except (ValidationError,TypeError,ValueError,RecursionError) as exc:
        raise ValueError('query_document_invalid') from exc
    if value['message_type']!=kind:
        raise ValueError('query_message_type_mismatch')


def load_document(path):
    try:
        with Path(path).open('rb') as handle:
            raw=handle.read() if MAX_INPUT_BYTES is None else handle.read(MAX_INPUT_BYTES+1)
        if MAX_INPUT_BYTES is not None and len(raw)>MAX_INPUT_BYTES:
            raise ValueError('query_input_too_large')
        value = module_contract.loads_strict_json(raw.decode('utf-8-sig'))
        if not isinstance(value,dict):
            raise ValueError('query_object_required')
        module_contract.canonical_bytes(value)
        return value
    except (OSError,UnicodeDecodeError,TypeError,ValueError,RecursionError) as exc:
        raise ValueError('query_json_invalid') from exc


def _subject_key(ref):
    return tuple(ref[name] for name in ('entity_id','analysis_subject_id','analysis_subject_revision',
                  'scope','scope_id','security_id','listing_id','segment_id'))


def index_subject_refs(refs):
    """Index a query's subject scopes and reject duplicates or conflicting scope IDs."""
    mapped={}
    for ref in refs:
        key=_subject_key(ref)
        if key in mapped:
            raise ValueError('query_duplicate_subject_scope')
        scope=ref['scope']
        if scope=='entity':
            if ref['scope_id']!=ref['entity_id'] or any(ref[n] is not None for n in ('security_id','listing_id','segment_id')):
                raise ValueError('query_entity_scope_mismatch')
        elif scope=='security':
            if not ref['security_id'] or ref['scope_id']!=ref['security_id'] or ref['segment_id'] is not None:
                raise ValueError('query_security_scope_mismatch')
        elif not ref['segment_id'] or ref['scope_id']!=ref['segment_id'] or any(ref[n] is not None for n in ('security_id','listing_id')):
            raise ValueError('query_segment_scope_mismatch')
        mapped[key]=ref
    return mapped


def validate_subject_ref_shape(ref):
    """Check a single SubjectRef against the shared query wire shape."""
    _SUBJECT_REF_VALIDATOR.validate(ref)


def validate_request(value):
    _LEGACY_DIALECT.validate_request(value)


def parse_utc_timestamp(value):
    """Parse the query wire's UTC Z-suffixed timestamp."""
    if not isinstance(value,str) or not value.endswith('Z'):
        raise ValueError('query_timestamp_must_be_utc')
    try:
        return datetime.fromisoformat(value[:-1]+'+00:00')
    except ValueError as exc:
        raise ValueError('query_timestamp_invalid') from exc


# Compatibility for existing callers of the 2.7/2.8 facts and capability wires.
_subject_map = index_subject_refs
_utc = parse_utc_timestamp
_digest = module_contract.module_digest


def query_sha256(request):
    payload={k:v for k,v in request['payload'].items() if k!='snapshot_id'}
    core={'consumer_id':request['consumer_id'],'operation':request['operation'],'payload':payload}
    if request.get('schema_version')=='2.6.0':core['schema_version']='2.6.0'
    return _digest(core)


def snapshot_content_sha256(result):
    core=copy.deepcopy(result)
    for key in ('snapshot_id','snapshot_content_sha256'):
        core['watermark'].pop(key,None)
    return _digest(core)


def seal_response(value,*,request):
    """Content-address a captured owner result; this is NOT authentication."""
    value=copy.deepcopy(value)
    w=value['result']['watermark']
    w['query_sha256']=query_sha256(request)
    w['snapshot_content_sha256']=snapshot_content_sha256(value['result'])
    w['snapshot_id']='snap2_'+w['snapshot_content_sha256']
    return value


def _read_original(row):
    try:
        raw = base64.b64decode(row['original_json_base64'], validate=True)
        if hashlib.sha256(raw).hexdigest() != row['raw_sha256']:
            raise ValueError('query_original_bytes_mismatch')
        observation = module_contract.loads_strict_json(raw.decode('utf-8'))
        if not isinstance(observation, dict):
            raise ValueError('query_original_observation_invalid')
        return observation
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise ValueError('query_original_observation_invalid') from exc


_PORTABLE_VALIDATOR_CACHE: dict[tuple[str, str], Draft202012Validator] = {}
_METRIC_REGISTRY_CACHE: dict[tuple[str, int, int], dict] = {}


def _cached_metric_registry():
    path = ROOT / 'questions/metric-registry.json'
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size)
    cached = _METRIC_REGISTRY_CACHE.get(key)
    if cached is None:
        cached = json.loads(path.read_bytes())
        _METRIC_REGISTRY_CACHE[key] = cached
    return cached


def _original(row, *, select_observation_schema=None):
    obs = _read_original(row)
    validator = _ORIGINAL_VALIDATOR
    if select_observation_schema is not None:
        schema = select_observation_schema(obs.get('schema_version'), row.get('observation_wire_profile'))
        if schema is not None:
            cache_key = (_digest(schema), 'urn:iqs:stockwiki-portable-observation:1.2')
            validator = _PORTABLE_VALIDATOR_CACHE.get(cache_key)
            if validator is None:
                portable = _portable_schema(schema, 'urn:iqs:stockwiki-portable-observation:1.2')
                validator = Draft202012Validator(portable, registry=_ANSWER_REGISTRY, format_checker=FormatChecker())
                _PORTABLE_VALIDATOR_CACHE[cache_key] = validator
    try:
        payload_sha256 = _digest(obs)
        validator.validate(obs)
        standard_answers.validate_visible_channels(obs["answer"])
        for field in ("entity_id", "security_id", "segment_id"):
            if field in obs["answer"] and obs["answer"][field] != obs.get(field):
                raise ValueError("query_original_answer_subject_mismatch")
        if row['payload_sha256']!=payload_sha256 or row['observation_id']!=obs['observation_id']:
            raise ValueError('query_original_reference_mismatch')
        if obs['observation_id']!='obs_'+_digest({k:v for k,v in obs.items() if k!='observation_id'}):
            raise ValueError('query_original_immutable_hash_mismatch')
        return obs
    except (ValueError,TypeError,UnicodeError,ValidationError,RecursionError) as exc:
        raise ValueError('query_original_observation_invalid') from exc


def original_observation(row):
    """Verify and decode an original observation in the legacy query dialect."""
    return _LEGACY_DIALECT.original_observation(row)


def validate_owner_observation_reference(row,expected_owner):
    """Verify a projected observation against its independent owner reference."""
    refs=expected_owner.get('observation_refs')
    if not isinstance(refs,dict) or row['observation_id'] not in refs:
        raise ValueError('query_independent_observation_reference_required')
    ref=refs[row['observation_id']]
    if not isinstance(ref,dict):
        raise ValueError('query_owner_observation_reference_invalid')
    expected={k:row[k] for k in ('payload_sha256','observation_sequence','ack_sequence',
                                  'ingest_status','qualification_status')}
    expected['binding_sha256']=_digest(row['subject_binding']) if row['subject_binding'] is not None else None
    if not expected.keys() <= ref.keys() or any(ref[k] != value for k, value in expected.items()):
        raise ValueError('query_owner_observation_reference_mismatch')
    # bool == 1 is not a valid sequence attestation.
    if any(type(ref[k]) is not int for k in ('observation_sequence','ack_sequence')):
        raise ValueError('query_owner_observation_sequence_invalid')
    return ref


_reference = validate_owner_observation_reference


def validate_original_semantics(obs,*,row,owner_ref,request,watermark,subject_ref,research_only=False):
    """Check a decoded original against its independent owner and query scope."""
    execution=obs['execution']
    answer=obs['answer']
    start,end=_utc(execution['started_at']),_utc(execution['answered_at'])
    if end<start or _utc(obs['observed_at'])!=end or end>_utc(watermark['read_at']):
        raise ValueError('query_original_time_mismatch')
    if obs['information_cutoff']>request['payload']['information_cutoff'] or obs['information_cutoff']>end.date().isoformat():
        raise ValueError('query_original_after_information_cutoff')
    if answer['question_id']!=obs['question_id']:
        raise ValueError('query_original_question_mismatch')
    # Reuse the answer owner's semantic validator. Fact contracts must come
    # from the independently retained frozen question, never the answer.
    contract=owner_ref.get('question_contract')
    if answer['response_kind']=='fact':
        if not isinstance(contract,dict) or contract.get('response_kind')!='fact':
            raise ValueError('query_fact_question_contract_required')
        question=contract
    else:
        question={'id':obs['question_id'],'response_kind':'score'}
    registry=_cached_metric_registry()
    try:
        standard_answers.validate_answer_content(answer,question,obs['information_cutoff'],
            answer_schema=_ANSWER_SCHEMA,metric_registry=registry,research_only=research_only)
    except (ValueError,ValidationError,TypeError,KeyError) as exc:
        raise ValueError('query_original_answer_semantics_invalid') from exc
    if execution['search_status']=='executed' and not execution['search_receipt_id']:
        raise ValueError('query_original_search_reference_missing')
    if answer['status'] in ('scored','answered') and execution['search_status']!='executed':
        raise ValueError('query_original_success_without_search')
    if obs['task_mode']=='comparison' and not obs['comparison_group_id']:
        raise ValueError('query_original_comparison_group_missing')
    if row['observation_sequence']>watermark['observation_sequence'] or row['ack_sequence']>watermark['ack_sequence']:
        raise ValueError('query_original_beyond_watermark')
    if obs['field_id'] not in request['payload']['field_ids']:
        raise ValueError('query_unrequested_observation_field')
    model_filter=request['payload']['model_filter']
    if model_filter is not None and any(execution[k]!=model_filter[k] for k in ('provider','model_resolved')):
        raise ValueError('query_original_model_filter_mismatch')
    if subject_ref is not None:
        if row['binding_status']!='bound' or row['subject_binding'] is None:
            raise ValueError('query_unbound_history_in_current_profile')
        binding=row['subject_binding']
        if obs.get('schema_version')=='1.2.0':
            if binding.get('protocol')!='stockwiki.observation_subject_binding/1.1.0':
                raise ValueError('query_vendor_subject_binding_required')
            validate_profile_descriptor(binding.get('execution_profile'))
            mapping={'execution_response_id':'response_id','execution_request_payload_sha256':'request_payload_sha256',
                     'execution_response_sha256':'response_sha256','execution_receipt_sha256':'receipt_sha256'}
            if any(binding.get(k)!=execution.get(v) for k,v in mapping.items()):
                raise ValueError('query_vendor_execution_binding_mismatch')
        elif binding.get('protocol')!='stockwiki.observation_subject_binding/1.0.0':
            raise ValueError('query_legacy_subject_binding_required')
        if binding['subject_ref']!=subject_ref:
            raise ValueError('query_original_subject_binding_mismatch')
        if (binding['observation_id']!=obs['observation_id'] or binding['payload_sha256']!=row['payload_sha256']
            or binding['execution_request_id']!=execution['request_id']
            or binding['execution_attempt_id']!=execution['attempt_id']
            or _utc(binding['recorded_before_send_at'])>start):
            raise ValueError('query_original_dispatch_binding_mismatch')
        if any(obs[k]!=subject_ref[k] for k in ('entity_id','security_id','segment_id','scope')):
            raise ValueError('query_original_scope_mismatch')
        if not isinstance(execution['model_resolved'],str) or not execution['model_resolved'].strip():
            raise ValueError('query_original_actual_model_required')
    else:
        if row['binding_status']!='legacy_unbound' or row['subject_binding'] is not None:
            raise ValueError('query_bound_answer_in_unbound_history')
        candidates=request['payload']['subject_refs']
        if not any(all(obs[k]==s[k] for k in ('entity_id','security_id','segment_id','scope')) for s in candidates):
            raise ValueError('query_foreign_unbound_history')
        if not request['payload']['include_history']:
            raise ValueError('query_unrequested_unbound_history')


# The facts wires still call the old name until their own migration.
_validate_original_semantics = validate_original_semantics


def _watermark(value,request):
    result=value['result']
    w=result['watermark']
    # A named frozen capture retains its original read time. Fresh queries
    # still require a capture at or after this request; content/query/id checks
    # below apply equally to the explicit replay and never allow live fallback.
    frozen=request['payload']['snapshot_id'] is not None
    if (not frozen and _utc(w['read_at'])<_utc(request['requested_at'])) or _utc(w['read_at'])>_utc(value['response_at']):
        raise ValueError('query_watermark_time_mismatch')
    if _utc(value['response_at'])<_utc(request['requested_at']):
        raise ValueError('query_response_before_request')
    if w['query_sha256']!=query_sha256(request) or w['snapshot_content_sha256']!=snapshot_content_sha256(result):
        raise ValueError('query_snapshot_content_mismatch')
    if w['snapshot_id']!='snap2_'+w['snapshot_content_sha256']:
        raise ValueError('query_snapshot_id_mismatch')
    if request['payload']['snapshot_id'] is not None and request['payload']['snapshot_id']!=w['snapshot_id']:
        raise ValueError('query_requested_snapshot_unavailable')
    source_names=[s['namespace'] for s in w['source_watermarks']]
    if len(source_names)!=len(set(source_names)) or not {'identity','observations'}<=set(source_names):
        raise ValueError('query_source_watermarks_incomplete')
    for source in w['source_watermarks']:
        if _utc(source['read_at'])>_utc(w['read_at']):
            raise ValueError('query_source_watermark_after_capture')
        if source['status']=='available':
            if source['content_sha256'] is None or source['schema_version'] is None:
                raise ValueError('query_available_source_without_watermark')
        elif source['content_sha256'] is not None:
            raise ValueError('query_failed_source_with_content_claim')
    return any(s['status']!='available' for s in w['source_watermarks'])


def observation_variant_key(obs):
    """Retain each distinct question, scope, model and accounting definition.

    Information/answer/import times and score values do not define a variant:
    a later observation within the SAME definition can supersede its history.
    The outer profile already binds the full owner SubjectRef independently.
    Missing dimensions remain distinct from explicit definitions.
    """
    answer=obs['answer']
    dimensions={key:answer.get(key) if answer.get(key) is not None else obs.get(key)
                for key in ('period_start','period_end','basis','metric_id','metric_version',
                            'comparability_scope','currency','unit')}
    return tuple(obs.get(k) for k in (
        'entity_id','field_id','question_id','construct_id','method_id','question_version',
        'template_version','module_package_id','module_release_id','question_definition_sha256',
        'question_semantic_sha256','scope','security_id','listing_id','segment_id',
        'task_mode','comparison_group_id'))+tuple(
        obs['execution'].get(k) for k in ('provider','model_requested','model_resolved','model_revision'))+(
        module_contract.canonical_bytes(obs.get('cohort')).decode('utf-8'),
        module_contract.canonical_bytes(dimensions).decode('utf-8'))


def _validate_semantics_compat(obs, **kwargs):
    """Accept stored research-only observations on the read path.

    They were admitted with research_only at import/bind time; response
    validation does not carry that flag, so retry once with the same
    research-only semantics. Scored/answered observations stay strict.
    """
    try:
        validate_original_semantics(obs, **kwargs)
    except ValueError:
        if kwargs.get("research_only"):
            raise
        validate_original_semantics(obs, research_only=True, **kwargs)


def validate_response(value,*,expected_request,expected_owner):
    return _LEGACY_DIALECT.validate_response(value,expected_request=expected_request,expected_owner=expected_owner)


def _validate_response(value,*,expected_request,expected_owner,read_original):
    if (not isinstance(expected_owner,dict) or not isinstance(expected_owner.get('store_id'),str)
        or not expected_owner['store_id'].strip()):
        raise ValueError('query_independent_owner_required')
    if any(value[n]!=expected_request[n] for n in ('schema_version','request_id','operation')):
        raise ValueError('query_request_binding_mismatch')
    result=value['result']
    if result['watermark']['store_id']!=expected_owner['store_id']:
        raise ValueError('query_owner_binding_mismatch')
    requested=_subject_map(expected_request['payload']['subject_refs'])
    profiles=_subject_map([p['subject_ref'] for p in result['profiles']])
    missing=_subject_map(result['missing_subject_refs'])
    if set(profiles)&set(missing) or set(profiles)|set(missing)!=set(requested):
        raise ValueError('query_subject_coverage_mismatch')
    for key,ref in {**profiles,**missing}.items():
        if ref!=requested[key]:
            raise ValueError('query_subject_binding_mismatch')
    source_failed=_watermark(value,expected_request)
    coverage=result['coverage']
    fields=set(expected_request['payload']['field_ids'])
    covered=set(coverage['covered_field_ids'])
    gaps=set(coverage['missing_field_ids'])
    if set(coverage['requested_field_ids'])!=fields or covered&gaps or covered|gaps!=fields:
        raise ValueError('query_field_coverage_mismatch')
    if coverage['status']=='complete' and (gaps or missing):
        raise ValueError('query_false_complete_coverage')
    if coverage['status']=='not_covered' and covered:
        raise ValueError('query_false_uncovered_fields')
    if not set(coverage['covered_markets'])<=set(coverage['requested_markets']):
        raise ValueError('query_unrequested_market_coverage')
    seen=set()
    field_sets=[]
    scores=facts=False
    for profile in result['profiles']:
        available=set()
        latest_keys=set()
        for row in profile['observations']:
            if row['observation_id'] in seen:
                raise ValueError('query_duplicate_original_observation')
            seen.add(row['observation_id'])
            obs=read_original(row)
            owner_ref=validate_owner_observation_reference(row,expected_owner)
            _validate_semantics_compat(obs,row=row,owner_ref=owner_ref,request=expected_request,
                watermark=result['watermark'],subject_ref=profile['subject_ref'])
            if not expected_request['payload']['include_history']:
                key=observation_variant_key(obs)
                if key in latest_keys:
                    raise ValueError('query_multiple_latest_answers_for_one_model')
                latest_keys.add(key)
            if row['qualification_status'] not in ('rejected','conflict') and obs['answer']['status'] in ('scored','answered'):
                available.add(obs['field_id'])
                scores|=obs['answer']['response_kind']=='score'
                facts|=obs['answer']['response_kind']=='fact'
        field_sets.append(available)
    for row in result['legacy_unbound_observations']:
        if row['observation_id'] in seen:
            raise ValueError('query_duplicate_original_observation')
        seen.add(row['observation_id'])
        obs=read_original(row)
        _validate_semantics_compat(obs,row=row,owner_ref=validate_owner_observation_reference(row,expected_owner),
            request=expected_request,watermark=result['watermark'],subject_ref=None)
    actual_covered=set.intersection(*field_sets) if field_sets and not missing else set()
    if covered!=actual_covered or coverage['scores_available']!=scores or coverage['facts_available']!=facts:
        raise ValueError('query_false_observation_coverage')
    if source_failed:
        if result['status']!='unavailable' or coverage['status']!='unknown' or scores or facts or seen:
            raise ValueError('query_read_failure_hidden_as_coverage')
    elif result['status']=='unavailable' or coverage['status']=='unknown':
        raise ValueError('query_unexplained_read_failure')
    elif covered==fields and not missing:
        if coverage['status']!='complete' or result['status']!='ok':
            raise ValueError('query_complete_result_status_mismatch')
    elif scores or facts:
        if coverage['status']!='partial' or result['status']!='partial':
            raise ValueError('query_partial_result_status_mismatch')
    elif coverage['status']!='not_covered' or result['status']!='coverage_gap':
        raise ValueError('query_empty_coverage_status_mismatch')


class ProfileQueryDialect:
    """A profile query's schema and its registered observation profile selector.

    Every dialect keeps owner, scope and snapshot checks in the same validator.
    The selector receives (observation_version, wire_profile) and returns the
    registered vendor observation schema, or None for the legacy portable form.
    """

    def __init__(self, validator, *, select_observation_schema=None):
        self._validator = validator
        self._select_observation_schema = select_observation_schema

    def validate_request(self, value):
        _validate_shape(value, 'request', validator=self._validator)
        index_subject_refs(value['payload']['subject_refs'])
        requested = parse_utc_timestamp(value['requested_at'])
        if value['payload']['information_cutoff'] > requested.date().isoformat():
            raise ValueError('query_future_information_cutoff')

    def original_observation(self, row):
        return _original(row, select_observation_schema=self._select_observation_schema)

    def validate_response(self, value, *, expected_request, expected_owner):
        self.validate_request(expected_request)
        _validate_shape(value, 'response', validator=self._validator)
        return _validate_response(value, expected_request=expected_request, expected_owner=expected_owner,
                                  read_original=self.original_observation)


_LEGACY_DIALECT = ProfileQueryDialect(_PROFILE_VALIDATOR)
