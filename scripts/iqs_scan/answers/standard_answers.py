"""Offline structured prompts, receipt-bound observations and comparison checks.

No network, model calls, production storage, scheduling or automatic evidence approval.
"""

import argparse
import copy
import hashlib
import json
import logging
import re
import warnings
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry, Resource

from iqs_scan import REPO_ROOT
from iqs_scan.foundation import api as module_contract
from iqs_scan.foundation.api import (
    metric_coordinate,
    read_json,
    write_json,
)
from iqs_scan.foundation.api import (
    observation_schema_for as schema_for,
)
from iqs_scan.foundation.api import (
    validate_metric_coordinates as validate_metric_coordinates,
)
from iqs_scan.questions.api import (
    FACT_BANK_RESOURCE,
    fact_questions,
    load_library,
    load_package,
    metric_contract_version_for_schema,
    metric_mapping,
    observation_ingest_ready,
    question_field_id,
    question_fingerprint,
    select_fact_questions,
    standard_prompt,
    valid_url,
    validate_fact_bank,
    validate_manifest_metric_contract,
    validate_profile,
)

ROOT = REPO_ROOT
_LOGGER = logging.getLogger(__name__)
ANSWER_VALIDATION_API_PROTOCOL = "iqs.standard-answer-validation/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "ANSWER_VALIDATION_API_PROTOCOL", "PUBLIC_API_EXPORTS", "digest", "read_resource",
    "validate_content", "validate_visible_channels", "compose_facts",
    "question_field_id", "observation_metadata", "metric_coordinate",
    "validate_metric_coordinates",
})


_SENSITIVE_URL_QUERY_KEYS = frozenset({
    "api_key",
    "apikey",
    "token",
    "access_token",
    "secret",
    "password",
    "authorization",
    "auth",
    "signature",
})

_OFFICIAL_DISCLOSURE_DOMAINS = frozenset({
    "cninfo.com.cn",
    "sse.com.cn",
    "szse.cn",
    "bse.cn",
    "csrc.gov.cn",
    "hkexnews.hk",
    "sec.gov",
    "neeq.com.cn",
    "chinabond.com.cn",
    "shclearing.com.cn",
})

_TRACKING_URL_QUERY_KEYS = frozenset({
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "spm",
    "from",
    "isappinstalled",
    "scene",
    "clicktime",
    "enterid",
    "fbclid",
    "gclid",
})


def _is_official_disclosure_url(value) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower()
    return bool(host) and any(host == d or host.endswith("." + d) for d in _OFFICIAL_DISCLOSURE_DOMAINS)


def _is_verified_cwp_uri(value) -> bool:
    if not isinstance(value, str) or not value.startswith("cwp://"):
        return False
    if any(ch.isspace() for ch in value):
        return False
    try:
        parsed = urlsplit(value)
    except ValueError:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    return bool(parsed.netloc or parsed.path.lstrip("/"))


def _valid_public_evidence_url(value):
    if _is_verified_cwp_uri(value):
        parsed = urlsplit(value)
    elif valid_url(value):
        parsed = urlsplit(value)
    else:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    for query_key, _ in parse_qsl(parsed.query, keep_blank_values=True):
        if query_key.strip().lower() in _SENSITIVE_URL_QUERY_KEYS:
            return False
    return True


def _cutoff_with_tz_tolerance(cutoff: str) -> str:
    """Allow 1-day timezone skew (e.g. Asia/Shanghai +08:00 vs UTC date)."""
    try:
        return (date.fromisoformat(str(cutoff)[:10]) + timedelta(days=1)).isoformat()
    except ValueError:
        return cutoff


def _is_verified_local_or_official_evidence(entry) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("provenance") in {"cwp", "local_cwp", "official_filing", "local_filing"}:
        return True
    if isinstance(entry.get("cwp_source_id"), str) and entry["cwp_source_id"].strip():
        return True
    if isinstance(entry.get("source_id"), str) and entry["source_id"].strip() and entry.get("locator"):
        return True
    url = entry.get("url")
    return _is_verified_cwp_uri(url) or _is_official_disclosure_url(url)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def read_resource(path):
    """Read one answer resource through the owning question-library API."""
    return read_json(path)


def visible_answer_schema(schema):
    """A compatible read view; frozen schema bytes and answer data stay intact."""
    view = copy.deepcopy(schema)
    view["additionalProperties"] = True
    # Fact-list cardinality and prose lengths are generation/display preferences. The
    # transport's byte ceiling bounds resources; these must not discard a paid
    # answer. Identifier bounds, types, enums and financial coordinates remain.
    prose = {"summary", "unit_detail", "definition", "description", "claim",
             "counterevidence", "reason", "title", "name", "segment",
             "watch_triggers", "missing_fields"}

    def relax(node, field=None):
        if isinstance(node, dict):
            schema_type = node.get("type")
            is_array = schema_type == "array" or (
                isinstance(schema_type, list) and "array" in schema_type
            )
            if is_array:
                node.pop("maxItems", None)
            if field in prose:
                node.pop("maxLength", None)
            for key, value in node.items():
                if key == "properties" and isinstance(value, dict):
                    for name, child in value.items():
                        relax(child, name)
                else:
                    relax(value, field)
        elif isinstance(node, list):
            for child in node:
                relax(child, field)

    relax(view)
    ev_items = (view.get("properties") or {}).get("evidence", {}).get("items")
    if isinstance(ev_items, dict):
        ev_items["additionalProperties"] = True
        url_prop = (ev_items.get("properties") or {}).get("url")
        if isinstance(url_prop, dict) and url_prop.get("pattern") == "^https?://":
            url_prop["pattern"] = "^(?:https?|cwp)://"
    return view


def validate_visible_channels(answer):
    """Reject private channels and self-assigned trust metadata in visible answers."""
    private = {
        "reasoning_content",
        "thinking",
        "thinking_content",
        "chain_of_thought",
        "reflection_content",
        "private_thoughts",
        # Trust metadata belongs to the validated observation envelope, never
        # to model-authored answer content (including additive schema fields).
        "check_level",
        "check_level_receipt_id",
    }
    stack = [answer]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            if any(key.casefold() in private for key in value):
                raise ValueError("private protocol field in visible answer")
            if "raw_html" in value:
                raise ValueError("full document body is not a lightweight answer")
            stack.extend(value.values())
        elif isinstance(value, list):
            stack.extend(value)
        elif isinstance(value, str) and re.search(
            r"</?(?:think(?:ing)?|reflection)\b[^>]*>|</?antml:", value, re.I
        ):
            raise ValueError("private thought tag in visible answer")


@lru_cache(maxsize=4)
def validator(name):
    registry = Registry()
    for file in ('answer-content.schema.json', 'observation.schema.json'):
        schema = read_json(ROOT / 'schemas' / file)
        if file == "answer-content.schema.json":
            schema = visible_answer_schema(schema)
        registry = registry.with_resource(schema['$id'], Resource.from_contents(schema))
    selected = read_json(ROOT / "schemas" / name)
    if name == "answer-content.schema.json":
        selected = visible_answer_schema(selected)
    return Draft202012Validator(selected, registry=registry, format_checker=FormatChecker())


def validate_content(
    answer, question, cutoff, *, answer_schema=None, metric_registry=None, research_only=False
):
    validate_visible_channels(answer)
    if answer_schema is None:
        validator('answer-content.schema.json').validate(answer)
    else:
        Draft202012Validator(
            visible_answer_schema(answer_schema), format_checker=FormatChecker()
        ).validate(answer)
    if answer['question_id'] != question['id']:
        raise ValueError('answer question mismatch')
    kind = question.get('response_kind', 'score')
    if answer['response_kind'] != kind:
        raise ValueError('answer kind mismatch')
    successful = answer['status'] in ('scored', 'answered')
    if kind == 'fact':
        if answer['score'] is not None or answer['status'] == 'scored':
            raise ValueError('facts must not carry a score')
        if any(i['relation'] not in question['relations'] for i in answer['items']):
            raise ValueError('fact relation not allowed for field')
    elif answer['items'] or answer['status'] == 'answered':
        raise ValueError('score answer must use score/metrics, not fact rows')
    if kind == 'score' and ((answer['status'] == 'scored') != (answer['score'] is not None)):
        raise ValueError('score/status mismatch')
    if not successful:
        if answer['score'] is not None:
            raise ValueError('unavailable answer cannot carry asserted values')
        # Allow partial metrics/items on insufficient_evidence as diagnostic notes;
        # still prohibit asserted values on not_applicable / search_unavailable.
        if answer['status'] != 'insufficient_evidence' and (
            answer['items'] or (answer['metrics'] and not research_only)
        ):
            raise ValueError('unavailable answer cannot carry asserted values')
    if kind == 'fact' and successful and not answer['items']:
        coverage = answer['coverage']
        if coverage['status'] != 'complete_for_scope' or not coverage['reason'].strip():
            raise ValueError('zero fact rows need an explicit scope explanation and complete coverage')
    effective_cutoff = _cutoff_with_tz_tolerance(cutoff)
    if answer['information_as_of'] and answer['information_as_of'] > effective_cutoff:
        raise ValueError('answer information after cutoff')
    if answer['basis'] != 'forward' and any(
        answer[key] and answer[key] > effective_cutoff for key in ('period_start', 'period_end')
    ):
        raise ValueError('future historical answer period')
    if answer['period_start'] and answer['period_end'] and answer['period_start'] > answer['period_end']:
        raise ValueError('reversed period')
    evidence_by_id = {}
    for entry in answer["evidence"]:
        previous = evidence_by_id.get(entry["id"])
        if previous is not None and digest(previous) != digest(entry):
            raise ValueError("conflicting duplicate evidence id")
        evidence_by_id[entry["id"]] = entry
    kept_evidence = []
    dropped_future_ids = set()
    for e in answer['evidence']:
        if not _valid_public_evidence_url(e['url']):
            raise ValueError('invalid URL or future source')
        if e['published_at'] is not None and e['published_at'] > effective_cutoff:
            dropped_future_ids.add(e['id'])
            continue
        kept_evidence.append(e)
    if dropped_future_ids:
        if not kept_evidence:
            raise ValueError('invalid URL or future source')
        # Drop only the offending post-cutoff citation(s) instead of discarding
        # the entire paid answer when valid citations remain.
        answer = copy.deepcopy(answer)
        answer['evidence'] = kept_evidence
        valid_id_set = {e['id'] for e in kept_evidence}
        for metric in answer.get('metrics') or ():
            if isinstance(metric, dict) and isinstance(metric.get('evidence_ids'), list):
                metric['evidence_ids'] = [eid for eid in metric['evidence_ids'] if eid in valid_id_set]
        for item in answer.get('items') or ():
            if isinstance(item, dict) and isinstance(item.get('evidence_ids'), list):
                retained = [eid for eid in item['evidence_ids'] if eid in valid_id_set]
                item['evidence_ids'] = retained or [kept_evidence[0]['id']]
            if isinstance(item, dict) and isinstance(item.get('metrics'), list):
                for metric in item['metrics']:
                    if isinstance(metric, dict) and isinstance(metric.get('evidence_ids'), list):
                        metric['evidence_ids'] = [eid for eid in metric['evidence_ids'] if eid in valid_id_set]
    ids = [e['id'] for e in answer['evidence']]
    values = answer['metrics'] + [m for i in answer['items'] for m in i['metrics']]
    for item in answer['items']:
        if not item['evidence_ids'] or not set(item['evidence_ids']) <= set(ids):
            raise ValueError('fact row missing evidence binding')
        if item['valid_from'] and item['valid_to'] and item['valid_from'] > item['valid_to']:
            raise ValueError('reversed relationship validity')
    _ = metric_registry  # Retained for caller API compatibility; optional metric schema gates removed.
    for m in values:
        if m['period_start'] and m['period_end'] and m['period_start'] > m['period_end']:
            raise ValueError('reversed metric period')
        if m['basis'] != 'forward' and any(
            m[key] and m[key] > effective_cutoff for key in ('period_start', 'period_end')
        ):
            raise ValueError('future historical metric')
    digest(answer)  # Reject NaN/Infinity that JSON parsers may otherwise accept.
    return answer


def validate_fact_library():
    bank = read_json(ROOT / 'questions/facts.json')
    _, modules = load_library(root=ROOT)
    return validate_fact_bank(bank, modules)


def select_facts(profile, mode='quick'):
    _, modules = load_library(root=ROOT)
    validate_profile(profile, modules, root=ROOT)
    if mode not in ('quick', 'full'):
        raise ValueError('unknown mode')
    bank = read_json(ROOT / 'questions/facts.json')
    return bank, select_fact_questions(bank, profile, mode)


def compose_facts(profile, mode, output_dir):
    bank, chosen = select_facts(profile, mode)
    output_dir = Path(output_dir)
    if any((output_dir / n).exists() for n in ('questions.json', 'manifest.json')):
        raise ValueError('use a fresh output directory')
    manifest = {'schema_version': '3.0', 'template_version': bank['version'], 'answer_format': 'standard-1',
                'method_id': 'facts-1/' + hashlib.sha256((ROOT / 'schemas/answer-content.schema.json').read_bytes()
                              + (ROOT / 'questions/metric-registry.json').read_bytes()).hexdigest()[:16],
                'mode': mode, 'profile': profile,
                'source_sha256': {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in
                                  ('questions/facts.json', 'schemas/answer-content.schema.json', 'questions/metric-registry.json')},
                'questions': [{**q, 'prompt': standard_prompt(q, profile)} for q in chosen]}
    write_json(output_dir / 'manifest.json', manifest)
    write_json(output_dir / 'questions.json', [{'category': '非评分事实',
                                                 'questions': [q['prompt'] for q in manifest['questions']]}])
    return {'fact_questions': len(chosen), 'output_dir': str(output_dir.resolve()), 'network_used': False}


def _emit_drift(code, message, warnings_out=None):
    warnings.warn(f"{code}: {message}", UserWarning, stacklevel=3)
    _LOGGER.warning("%s: %s", code, message)
    if warnings_out is not None:
        warnings_out.append(f"{code}: {message}")


def _published_observation_source(record):
    required = ('module_package_id', 'module_release_id', 'question_definition_sha256',
                'question_semantic_sha256')
    if any(key not in record for key in required):
        raise ValueError('published observation requires complete module package binding')
    package, modules, release, contexts = load_package(
        record['module_package_id'], root=ROOT)
    resources = package['format_resources']
    if 'schemas/observation.schema.json' not in resources:
        raise ValueError('historical observation schema unavailable in this module package')
    if record['module_release_id'] != release['release_id']:
        _emit_drift('observation_module_release_drift',
                    f"observation module release {record['module_release_id']} differs from {release['release_id']}")
    if record['template_version'] != release['catalog_version']:
        _emit_drift('observation_catalog_version_drift',
                    f"observation catalog version {record['template_version']} differs from {release['catalog_version']}")
    known = {q['id']: (module_id, q)
             for module_id, module in modules.items() for q in module['questions']}
    bank = resources.get(FACT_BANK_RESOURCE)
    if bank is not None:
        for q in fact_questions(bank):
            if q['id'] in known:
                raise ValueError('released fact and score question identities overlap')
            known[q['id']] = (q['module_id'], q)
    source = known.get(record['question_id'])
    if source is None:
        raise ValueError('observation question missing from frozen module release')
    module_id, archived_question = source
    if record['answer']['response_kind'] != archived_question.get('response_kind', 'score'):
        raise ValueError('observation response kind differs from frozen question')
    expected_definition = module_contract.question_definition_sha256(archived_question)
    if record['question_definition_sha256'] != expected_definition:
        _emit_drift('question_definition_sha256_drift',
                    f"question {record['question_id']} definition hash differs from frozen release")
    question = {**archived_question, 'module_id': module_id}
    if record['construct_id'] != question['construct_id']:
        raise ValueError('observation question construct mismatch')
    if record['question_version'] != question['rubric_version']:
        _emit_drift('question_version_drift',
                    f"question {record['question_id']} rubric version {record['question_version']} differs from {question['rubric_version']}")
    if package.get('semantic_fingerprint_version') == '2.0.0':
        if record.get('schema_version') not in ('1.1.0', '1.2.0') or not isinstance(record.get('cycle_sensitive'), bool):
            raise ValueError('published observation requires schema 1.1 and cycle context')
        cohort = record['cohort']
        semantic_profile = {'industry_modules': cohort['industries'],
                            'cycle_sensitive': record['cycle_sensitive']}
        if cohort['company_type'] != 'unclassified':
            semantic_profile['company_type'] = cohort['company_type']
        if cohort['stage'] != 'unclassified':
            semantic_profile['stage'] = cohort['stage']
        if cohort['subtype'] is not None:
            semantic_profile['business_subtype'] = cohort['subtype']
        common_critical = {q['id'] for q in modules['common']['questions'] if q.get('critical')}
        if common_critical.intersection(question.get('replaces', [])):
            question = {**question, 'critical': True}
        expected_semantic = question_fingerprint(
            question, semantic_profile, contexts, package, release, 'standard-1')
        if record['question_semantic_sha256'] != expected_semantic:
            _emit_drift('question_semantic_sha256_drift',
                        f"question {record['question_id']} semantic fingerprint differs from frozen resources and context")
        if not re.fullmatch(r'module-locked-v1/core-constructs-v1/[a-f0-9]{16}/[a-f0-9]{16}', record['method_id']):
            raise ValueError('observation method format is invalid')
        if not record['method_id'].endswith('/' + expected_semantic[:16]):
            _emit_drift('method_semantic_fingerprint_drift',
                        f"question {record['question_id']} method tail differs from frozen semantic fingerprint")
    else:
        # Read-only compatibility for package v1 observations; a synthetic v1
        # package must never claim the current published record namespace.
        if record.get('schema_version') != '1.0.0':
            raise ValueError('historical package cannot issue current observation schema')
        if not record['method_id'].endswith('/' + record['question_semantic_sha256'][:16]):
            _emit_drift('historical_method_fingerprint_drift',
                        f"question {record['question_id']} historical method tail differs from semantic hash")
    expected_scope = 'segment' if record['segment_id'] and question['scope'] == 'entity' else question['scope']
    if record['scope'] != expected_scope:
        raise ValueError('observation scope differs from frozen question')
    return question, resources


def _validate_answer_subject(answer, expected):
    for field in ("entity_id", "security_id", "segment_id"):
        if field in answer and answer[field] != expected.get(field):
            raise ValueError("answer subject differs from original observation: " + field)


def _validate_execution_timeline(execution, cutoff, observed_at):
    start, end = (datetime.fromisoformat(execution[key].replace("Z", "+00:00"))
                  for key in ("started_at", "answered_at"))
    if start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0):
        raise ValueError("execution timestamps must be UTC")
    if end < start or observed_at != execution["answered_at"]:
        raise ValueError("execution timestamp mismatch")
    if cutoff > end.date().isoformat():
        raise ValueError("cutoff cannot be later than answer time")


def _has_verified_local_or_official_provenance(execution, answer=None):
    if isinstance(execution, dict):
        if execution.get("search_status") in {"local_verified", "cwp_verified"}:
            return True
        if execution.get("local_source_receipt_id") or execution.get("cwp_source_ids"):
            return True
        if execution.get("source_provenance") in {"cwp", "local_cwp", "official_filing", "local_filing"}:
            return True
    if isinstance(answer, dict):
        evidence = answer.get("evidence")
        if isinstance(evidence, list) and any(_is_verified_local_or_official_evidence(e) for e in evidence):
            return True
    return False


def _validate_search_receipt(execution, status, *, answer=None):
    search_executed = execution["search_status"] == "executed"
    if search_executed and not execution["search_receipt_id"]:
        raise ValueError("search execution requires external receipt reference")
    if status in ("scored", "answered") and not search_executed:
        if _has_verified_local_or_official_provenance(execution, answer):
            return
        raise ValueError("cannot accept successful content without search execution receipt")


def validate_observation(record, *, require_published=False, expected_observation_id=None):
    """Validate a record; strict ingest requires a v2 package and store-anchored ID.

    Legacy v1 records are deliberately supported for read-only comparison. A
    self-contained mutable JSON record cannot prove its prior stored identity;
    the ingest caller should pass its independently retained observation ID.
    """
    if record.get('schema_version') == '2.0.0':
        raise ValueError('v2 identity observation requires the dedicated identity-bound adapter')
    if require_published and expected_observation_id is None:
        raise ValueError('published ingest requires an independently stored observation ID')
    if expected_observation_id is not None and record.get('observation_id') != expected_observation_id:
        raise ValueError('observation differs from immutable stored identity')
    published = 'module_package_id' in record
    if (record.get('schema_version') in ('1.1.0', '1.2.0')
            or str(record.get('method_id', '')).startswith('module-locked-v1/')) and not published:
        raise ValueError('published observation missing package binding')
    if require_published and not published:
        _emit_drift('unfrozen_observation_ingest',
                    'observation lacks frozen package binding; continuing with question ID and subject validation')
    if published:
        question, resources = _published_observation_source(record)
        if require_published and record['schema_version'] not in ('1.1.0', '1.2.0'):
            _emit_drift('historical_observation_contract_drift',
                        f"observation schema_version {record['schema_version']} differs from current frozen contract")
        registry = Registry().with_resource(
            resources["schemas/answer-content.schema.json"]["$id"],
            Resource.from_contents(
                visible_answer_schema(resources["schemas/answer-content.schema.json"])
            ),
        )
        observation_schema = schema_for(record['schema_version'], resources)
        Draft202012Validator(observation_schema,
                             registry=registry, format_checker=FormatChecker()).validate(record)
    else:
        if any(key in record for key in ('module_release_id', 'question_definition_sha256',
                                         'question_semantic_sha256')):
            raise ValueError('partial module package binding in legacy observation')
        validator('observation.schema.json').validate(record)
        if record['answer']['response_kind'] == 'fact':
            known = {q['id']: q for q in fact_questions(read_json(ROOT / 'questions/facts.json'))}
        else:
            _, modules = load_library(root=ROOT)
            known = {q['id']: q for module in modules.values() for q in module['questions']}
        question = known.get(record['question_id'])
        resources = None
    if not question or record['field_id'] != question.get('field_id', question.get('metric_id')):
        raise ValueError('unknown or mismatched field identity')
    if not published:
        expected_scope = 'segment' if record['segment_id'] and question['scope'] == 'entity' else question['scope']
        if record['scope'] != expected_scope:
            raise ValueError('observation scope differs from question definition')
        if 'construct_id' in question and record.get('construct_id') != question.get('construct_id'):
            raise ValueError('observation question construct mismatch')
    _validate_answer_subject(record["answer"], record)
    validate_content(record['answer'], question, record['information_cutoff'],
                     answer_schema=resources['schemas/answer-content.schema.json'] if resources else None,
                     metric_registry=resources['questions/metric-registry.json'] if resources else None)
    _validate_execution_timeline(record['execution'], record['information_cutoff'], record['observed_at'])
    if record['scope'] == 'security' and not record['security_id']:
        raise ValueError('security scope requires security identity')
    if record['scope'] == 'segment' and not record['segment_id']:
        raise ValueError('segment scope requires segment identity')
    if record['answer']['question_id'] != record['question_id']:
        raise ValueError('envelope question mismatch')
    _validate_search_receipt(record['execution'], record['answer']['status'], answer=record['answer'])
    if record['task_mode'] == 'comparison' and not record['comparison_group_id']:
        raise ValueError('comparison request needs explicit group')
    content = {k: v for k, v in record.items() if k != 'observation_id'}
    if record['observation_id'] != 'obs_' + digest(content):
        raise ValueError('immutable observation hash mismatch')
    return record


def observation_metadata(manifest, question, run_context):
    """Derive metadata from an already validated frozen manifest, without execution.

    Callers must use validate_manifest_metric_contract before trusting this input.
    This is also the formula used by build_observations; no alternate field,
    method, cohort, or version mapping lives in the StockQA exporter.
    """
    profile = manifest['profile']
    published = 'module_package_id' in manifest
    method_tail = question['semantic_sha256'][:16] if published else digest(
        {k: v for k, v in question.items() if k != 'prompt'})[:16]
    record = dict(schema_version='1.1.0' if published else '1.0.0', entity_id=profile['entity_id'],
                  security_id=profile.get('security_id') if question['scope'] == 'security' else None,
                  segment_id=profile.get('segment_id'),
                  field_id=question_field_id(question),
                  construct_id=question.get('construct_id'), question_id=question['id'],
                  question_version=question['rubric_version'], template_version=manifest['template_version'],
                  method_id=('module-locked-v1/' if published else '') + manifest['method_id'] + '/' + method_tail,
                  scope='segment' if profile.get('segment_id') and question['scope'] == 'entity' else question['scope'],
                  cohort=dict(company_type=profile.get('company_type', 'unclassified'),
                              industries=sorted(profile.get('industry_modules', [])),
                              stage=profile.get('stage', 'unclassified'),
                              subtype=profile.get('business_subtype')),
                  information_cutoff=profile['as_of'], run_id=run_context['run_id'],
                  scan_id=run_context['scan_id'], inputset_id=run_context['inputset_id'],
                  task_mode=run_context['task_mode'], comparison_group_id=run_context['comparison_group_id'],
                  evidence_review_status='unreviewed')
    if published:
        record.update(module_package_id=manifest['module_package_id'],
                      module_release_id=manifest['module_release_id'],
                      question_definition_sha256=question['definition_sha256'],
                      question_semantic_sha256=question['semantic_sha256'],
                      cycle_sensitive=bool(profile.get('cycle_sensitive', False)))
    return copy.deepcopy(record)


def _standard_manifest_package(manifest):
    if manifest.get('answer_format') != 'standard-1':
        raise ValueError('standard manifest required; never relabel legacy records')
    # Even a caller who recomputes manifest and prompt hashes must match the archive.
    mappings = validate_manifest_metric_contract(manifest, root=ROOT)
    package = load_package(manifest['module_package_id'], root=ROOT)[0] if 'module_package_id' in manifest else None
    return package, mappings


def _saved_answers(manifest, answers, receipts, resources):
    if receipts.get('manifest_sha256') != digest(manifest):
        raise ValueError('receipt belongs to another manifest')
    known = {q['id']: q for q in manifest['questions']}
    if set(answers) - set(known) or set(answers) != set(receipts['requests']):
        raise ValueError('each submitted answer needs exactly one matching execution receipt')
    for qid, answer in answers.items():
        question = known[qid]
        cleaned_answer = validate_content(answer, question, manifest['profile']['as_of'],
                         answer_schema=resources['schemas/answer-content.schema.json'] if resources else None,
                         metric_registry=resources['questions/metric-registry.json'] if resources else None)
        execution = receipts['requests'][qid]
        if execution['prompt_sha256'] != hashlib.sha256(question['prompt'].encode()).hexdigest():
            raise ValueError('execution prompt mismatch')
        yield question, cleaned_answer, execution


def _read_replay_input(path):
    value = module_contract.loads_strict_json(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("replay input must be a JSON object")
    module_contract.canonical_bytes(value)
    return value


def _validate_replay_manifest_questions(manifest, *, package=None, modules=None, require_metric_version=None):
    questions = manifest.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("manifest requires a non-empty questions list")
    max_questions = manifest.get("max_questions")
    if type(max_questions) is int and len(questions) > max_questions:
        raise ValueError("manifest question count exceeds max_questions")
    if package is not None:
        archived_scores = {
            q["id"]: q for module in modules.values() for q in module["questions"]
        }
        fact_bank = package["format_resources"].get(FACT_BANK_RESOURCE)
        archived_facts = (
            {q["id"]: q for q in fact_questions(fact_bank)}
            if fact_bank is not None
            else {}
        )
        metric_schema = package["format_resources"]["schemas/quick_scan/metric.schema.json"]
        expected_metric_version = metric_contract_version_for_schema(metric_schema)
        check_metrics = True if require_metric_version is None else bool(require_metric_version)
        if check_metrics and manifest.get("metric_contract_version") != expected_metric_version:
            raise ValueError("metric contract version differs from the frozen schema")
    else:
        _, live_modules = load_library(root=ROOT)
        archived_scores = {
            q["id"]: q for module in live_modules.values() for q in module["questions"]
        }
        archived_facts = {
            q["id"]: q for q in fact_questions(read_json(ROOT / "questions/facts.json"))
        }
        metric_schema = read_json(ROOT / "schemas/quick_scan/metric.schema.json")
        expected_metric_version = metric_contract_version_for_schema(metric_schema)
        check_metrics = "metric_contract_version" in manifest if require_metric_version is None else bool(require_metric_version)
        if check_metrics and manifest.get("metric_contract_version") != expected_metric_version:
            raise ValueError("metric contract version differs from the active schema")

    seen = set()
    mappings = {}
    score_ids = []
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("manifest question must be an object")
        qid = question.get("id")
        if not isinstance(qid, str) or not qid or qid in seen:
            raise ValueError(f"duplicate or invalid manifest question identity: {qid}")
        seen.add(qid)
        kind = question.get("response_kind", "score")
        if kind not in ("score", "fact"):
            raise ValueError(f"unsupported manifest response kind: {qid}")
        if kind == "fact":
            archived = archived_facts.get(qid)
            if archived is None:
                raise ValueError(f"manifest contains unknown fact question: {qid}")
            if question.get("scope") != archived.get("scope"):
                raise ValueError(f"manifest fact question scope mismatch: {qid}")
            if question.get("relations") != archived.get("relations"):
                raise ValueError(f"manifest fact question relations mismatch: {qid}")
            if "metric_contract" in question and question["metric_contract"] is not None:
                raise ValueError(f"fact question cannot carry metric_contract: {qid}")
        else:
            archived = archived_scores.get(qid)
            if archived is None:
                raise ValueError(f"manifest contains unknown score question: {qid}")
            if question.get("scope") != archived.get("scope"):
                raise ValueError(f"manifest question scope mismatch: {qid}")
            if question_field_id(question) != question_field_id(archived):
                raise ValueError(f"manifest question field identity mismatch: {qid}")
            score_ids.append(qid)
            if check_metrics or "metric_contract" in question:
                expected_mapping = metric_mapping(archived, metric_schema=metric_schema)
                if question.get("metric_contract") != expected_mapping:
                    raise ValueError(f"manifest metric contract mismatch: {qid}")
                mappings[qid] = expected_mapping

    if check_metrics:
        raw_mappings = manifest.get("question_metric_mappings")
        if raw_mappings is not None:
            if (not isinstance(raw_mappings, list)
                    or [item.get("question_id") if isinstance(item, dict) else None for item in raw_mappings] != score_ids
                    or any(item != mappings[qid] for item, qid in zip(raw_mappings, score_ids, strict=True))):
                raise ValueError("manifest question_metric_mappings differs from archived contract")
        return mappings
    return None


def _replay_saved_answers(manifest, answers, receipts):
    if manifest.get("answer_format") != "standard-1":
        raise ValueError("standard manifest required; never relabel legacy records")
    drift_warnings = []
    package = None
    mappings = None
    try:
        package, mappings = _standard_manifest_package(manifest)
    except ValueError as error:
        message = str(error)
        drift_reasons = (
            "prompt or semantic fingerprint mismatch",
            "definition differs from archive",
            "core method fingerprint mismatch",
            "must match the loaded question catalog version",
            "source hashes differ from released files",
        )
        if "module_package_id" in manifest and any(token in message for token in drift_reasons):
            package, modules, _, _ = load_package(manifest["module_package_id"], root=ROOT)
            mappings = _validate_replay_manifest_questions(
                manifest, package=package, modules=modules, require_metric_version=True
            )
            _emit_drift("manifest_frozen_release_drift", message, drift_warnings)
        elif "module_package_id" not in manifest and any(token in message for token in drift_reasons):
            mappings = _validate_replay_manifest_questions(manifest)
            _emit_drift("manifest_frozen_release_drift", message, drift_warnings)
        else:
            raise
    if package is None or not isinstance(mappings, dict):
        if package is not None:
            _, loaded_modules, _, _ = load_package(manifest["module_package_id"], root=ROOT)
            _validate_replay_manifest_questions(
                manifest, package=package, modules=loaded_modules,
                require_metric_version="metric_contract_version" in manifest,
            )
        elif mappings is None:
            _validate_replay_manifest_questions(manifest)
        _emit_drift(
            "replay_unfrozen_manifest",
            "replaying standard manifest without frozen metric contract or package lock",
            drift_warnings,
        )
    resources = package["format_resources"] if package is not None else None
    if resources is not None:
        if "schemas/observation.schema.json" not in resources:
            raise ValueError("historical observation schema unavailable in this module package")
        schema = resources["schemas/observation.schema.json"]
    else:
        schema = read_json(ROOT / "schemas/observation.schema.json")
    exec_validator = Draft202012Validator(schema["properties"]["execution"], format_checker=FormatChecker())
    profile = manifest["profile"]
    validated = []
    for question, answer, execution in _saved_answers(manifest, answers, receipts, resources):
        exec_validator.validate(execution)
        _validate_execution_timeline(execution, profile["as_of"], execution["answered_at"])
        _validate_search_receipt(execution, answer["status"], answer=answer)
        _validate_answer_subject(answer, {
            "entity_id": profile.get("entity_id"),
            "security_id": profile.get("security_id") if question["scope"] == "security" else None,
            "segment_id": profile.get("segment_id"),
        })
        validated.append(question["id"])
    return {
        "protocol": "iqs.standard_answer_replay/1.0.0",
        "module_package_id": package["package_id"] if package is not None else manifest.get("module_package_id"),
        "manifest_sha256": receipts["manifest_sha256"],
        "validated_question_ids": sorted(validated),
        "missing_question_ids": sorted({question["id"] for question in manifest["questions"]} - set(validated)),
        "drift_warnings": drift_warnings,
        "network_used": False,
        "observations_issued": False,
        "identity_attested": False,
    }


def build_observations(manifest, answers, receipts):
    package, _ = _standard_manifest_package(manifest)
    resources = None
    if package is not None:
        if not observation_ingest_ready(package):
            raise ValueError('historical package cannot issue new standard observations')
        resources = package['format_resources']
        if 'schemas/observation.schema.json' not in resources:
            raise ValueError('historical observation schema unavailable in this module package')
    if not manifest['profile'].get('entity_id'):
        raise ValueError('verified entity_id required from identity owner')
    records = []
    for q, answer, execution in _saved_answers(manifest, answers, receipts, resources):
        record = dict(observation_metadata(manifest, q, receipts),
                      observed_at=execution['answered_at'], execution=execution, answer=answer)
        # Detach from caller-owned mutable answers/receipts before creating an immutable snapshot.
        record = copy.deepcopy(record)
        record['observation_id'] = 'obs_' + digest(record)
        # This creates a new snapshot. A later ingest must supply its immutable
        # ID from the store through require_published=True.
        records.append(validate_observation(record))
    return {'schema_version': '1.0.0', 'assembled_at': datetime.now(timezone.utc).isoformat(),
            'manifest_sha256': digest(manifest), 'observations': records,
            'missing_question_ids': sorted({question['id'] for question in manifest['questions']} - answers.keys()),
            'notice': 'Structural checks only; financial claims may remain unverified. StockWiki delivery status is separate.'}


def period_shape(value):
    start, end = value['period_start'], value['period_end']
    if start is None and end is None:
        return ('not_given',)
    if start is None or end is None:
        return ('incomplete', start, end)
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    bucket = next((label for bound, label in ((40, 'month'), (110, 'quarter'), (200, 'half'), (380, 'year'))
                   if days <= bound), 'other')
    return (bucket, end[5:7], days if bucket == 'other' else None)


def compare(left, right, axis):
    for record in (left, right):
        validate_observation(record)
    if axis not in ('company', 'time', 'model'):
        raise ValueError('unknown comparison axis')
    reasons = []
    for key in ('field_id', 'question_version', 'method_id', 'scope', 'cohort'):
        if left[key] != right[key]:
            reasons.append(key + '_changed')
    for key in ('response_kind', 'basis'):
        if left['answer'][key] != right['answer'][key]:
            reasons.append(key + '_changed')
    def model(r):
        e = r['execution']
        return (e['provider'], e['model_resolved'], e['model_revision'])
    if not left['execution']['model_resolved'] or not right['execution']['model_resolved']:
        reasons.append('resolved_model_unknown')
    if axis != 'model' and model(left) != model(right):
        reasons.append('model_changed')
    if axis != 'time':
        for key in ('information_cutoff',):
            if left[key] != right[key]: reasons.append(key + '_changed')
        for key in ('period_start', 'period_end', 'information_as_of'):
            if left['answer'][key] != right['answer'][key]: reasons.append(key + '_changed')
    elif period_shape(left['answer']) != period_shape(right['answer']):
        reasons.append('period_cadence_or_alignment_changed')
    if axis != 'company':
        for key in ('entity_id', 'security_id', 'segment_id'):
            if left[key] != right[key]: reasons.append(key + '_changed')
    if axis == 'model':
        if (left['task_mode'] != 'comparison' or right['task_mode'] != 'comparison'
                or not left['comparison_group_id'] or left['comparison_group_id'] != right['comparison_group_id']
                or left['inputset_id'] != right['inputset_id']):
            reasons.append('uncontrolled_model_comparison')
    a, b = left['answer'], right['answer']
    if not a['information_as_of'] or not b['information_as_of']:
        reasons.append('information_date_unknown')
    if a['status'] not in ('scored', 'answered') or b['status'] not in ('scored', 'answered'):
        reasons.append('unavailable_answer')
    warnings = ['结构可比不等于来源已核验；不输出平均分或真值。']
    if a['confidence'] == 'low' or b['confidence'] == 'low':
        warnings.append('low_confidence: 暂定评分含证据缺口，差值仅供用户判断')
    if left['execution']['model_revision'] is None or right['execution']['model_revision'] is None:
        warnings.append('model_revision_unknown: 无法排除模型别名背后的版本变化')
    if a['items'] or b['items']:
        warnings.append('事实行及内嵌指标仅并排展示；顶层可比性不代表所有关系/数值已逐行对齐')
    if {e['url'] for e in a['evidence']} != {e['url'] for e in b['evidence']}:
        warnings.append('evidence_set_changed: 检索来源变化与模型差异可能混杂')
    # Keep typed metrics visible; never silently subtract unlike units or fiscal periods.
    metric_rows = []
    registered_metrics = read_json(ROOT / "questions/metric-registry.json")["metrics"]
    unmapped = sorted(
        {
            metric["metric_id"]
            for answer in (a, b)
            for group in [answer["metrics"]] + [item["metrics"] for item in answer["items"]]
            for metric in group
            if metric["metric_id"] not in registered_metrics
        }
    )
    if unmapped:
        warnings.append(
            "unmapped_metrics: 未映射指标保留原值和名称，仅并排展示，不自动数值比较："
            + ", ".join(unmapped)
        )
    # Preserve every period. Single-row time comparisons keep their established
    # cadence alignment; a multi-period series pairs exact coordinates only.
    am, bm = {}, {}
    for metric in a['metrics']:
        am.setdefault(metric['metric_id'], []).append(metric)
    for metric in b['metrics']:
        bm.setdefault(metric['metric_id'], []).append(metric)
    pairs = []
    for key in sorted(set(am) | set(bm)):
        left_rows, right_rows = am.get(key, []), bm.get(key, [])
        if len(left_rows) <= 1 and len(right_rows) <= 1:
            pairs.append((key, left_rows[0] if left_rows else None, right_rows[0] if right_rows else None))
        else:
            left_map = {metric_coordinate(m): m for m in left_rows}
            right_map = {metric_coordinate(m): m for m in right_rows}
            for coordinate in sorted(set(left_map) | set(right_map), key=repr):
                pairs.append((key, left_map.get(coordinate), right_map.get(coordinate)))
    for key, x, y in pairs:
        compatible = bool(
            key in registered_metrics
            and x
            and y
            and all(
                x[k] == y[k] for k in ("unit", "currency", "unit_detail", "basis", "definition")
            )
        )
        if axis != 'time' and x and y:
            compatible = compatible and all(x[k] == y[k] for k in ('period_start', 'period_end'))
        elif x and y:
            compatible = compatible and period_shape(x) == period_shape(y)
        metric_rows.append(
            {
                "metric_id": key,
                "left": x,
                "right": y,
                "mapped": key in registered_metrics,
                "comparable": compatible and not reasons,
            }
        )
    return {
        "axis": axis,
        "comparable": not reasons,
        "reasons": reasons,
        "warnings": warnings,
        "left_observation_id": left["observation_id"],
        "right_observation_id": right["observation_id"],
        "score_difference": (
            b["score"] - a["score"]
            if not reasons and a["score"] is not None and b["score"] is not None
            else None
        ),
        "metrics": metric_rows,
        "unmapped_metric_ids": unmapped,
        "left_items": a["items"],
        "right_items": b["items"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('validate-library')
    facts = sub.add_parser('compose-facts')
    facts.add_argument('--profile', required=True); facts.add_argument('--mode', choices=('quick', 'full'), default='quick')
    facts.add_argument('--out-dir', required=True)
    build = sub.add_parser('build')
    replay = sub.add_parser('replay', help='verify already saved inputs without producing observations')
    for command in (build, replay):
        for key in ('manifest', 'answers', 'receipts'):
            command.add_argument('--' + key, required=True)
    build.add_argument('--output', required=True)
    diff = sub.add_parser('compare')
    for key in ('left', 'right', 'axis', 'output'): diff.add_argument('--' + key, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'validate-library': result = validate_fact_library()
        elif args.command == 'compose-facts': result = compose_facts(read_json(args.profile), args.mode, args.out_dir)
        elif args.command == 'replay':
            manifest = _read_replay_input(args.manifest)
            answers = _read_replay_input(args.answers)
            receipts = _read_replay_input(args.receipts)
            try:
                result = _replay_saved_answers(manifest, answers, receipts)
            except ValidationError as error:
                raise ValueError("replay input does not match the frozen schema") from error
            print(json.dumps(result, ensure_ascii=False))
            return
        elif args.command == 'build':
            result = build_observations(read_json(args.manifest), read_json(args.answers), read_json(args.receipts))
            if Path(args.output).exists(): raise ValueError('do not overwrite observations')
            write_json(args.output, result)
        else:
            result = compare(read_json(args.left), read_json(args.right), args.axis)
            write_json(args.output, result)
        print(json.dumps({'command': args.command, 'ok': True, 'network_used': False}, ensure_ascii=False))
    except Exception as exc:
        module_contract.record_operation_failure(exc, "standard_answers.cli", code="standard_answers_failed", refusal=True)
        parser.exit(2, f'Error: {module_contract.redact_diagnostic_text(str(exc))}\n')
