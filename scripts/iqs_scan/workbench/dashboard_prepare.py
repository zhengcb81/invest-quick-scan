"""Prepare company banks through original owner interfaces, without model calls.

Bank preview writes only immutable IQS candidates. Explicit apply registers
the selected original questions in StockQA's existing ledger.
It never fabricates identity/scope authority or creates a budget, model client or
work queue. Explicit issuer-only apply uses the original owner bootstrap API.
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import threading
import uuid
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from iqs_scan import REPO_ROOT

from ..foundation import api as contract_api
from ..foundation.api import (
    DEFAULT_SETTINGS,
    IQSSettings,
    child_feedback_environment,
    loads_strict_json,
    operation_scope,
    own_child_operation_scope,
    record_operation_failure,
)
from ._background_process import run_background
from .dashboard_json import decode_owner_json, owner_refusal
from .dashboard_locks import ControlBusyError, control_lock
from .dashboard_prepare_settings import DashboardPrepareError, parse_recovery_refs

_LOGGER = logging.getLogger(__name__)
validate_route_targets: Any = None
questions_api: Any = None
create_question_config: Any = None
c06_authority: Any = None
_OPTIONAL_SCHEMA_ERROR: Exception | None = None
try:
    from iqs_scan.query.api import validate_route_targets
    from iqs_scan.questions import api as questions_api
    from iqs_scan.questions.api import create_question_config

    from . import c06_authority
except ImportError as _schema_error:
    _LOGGER.debug("Optional schema preparation modules unavailable at import time", exc_info=True)
    _OPTIONAL_SCHEMA_ERROR = _schema_error


def _require_schema_dep(value: Any, name: str) -> Any:
    if value is None:
        if _OPTIONAL_SCHEMA_ERROR is not None:
            raise _OPTIONAL_SCHEMA_ERROR
        raise ModuleNotFoundError(f"Optional dependency {name} is unavailable")
    return value

ROOT = REPO_ROOT
PROTOCOL = "iqs.dashboard-preparation/1.0.0"
MAX_BYTES = None
_OWNER_COMMAND = "stockwiki.quick_scan_prepare_cli"
_OWNER_REQUEST = "stockwiki.quick_scan_prepare_request/1.0.0"
_OWNER_REPLY = "stockwiki.quick_scan_prepare_reply/1.0.0"


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _sha(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def _snapshot_sha(value):
    material = copy.deepcopy(value)
    # The original resolver independently checks CURRENT validity on both
    # reads. Its wall-clock read timestamp is provenance, not mutable identity.
    # Keep all listing/source validity intervals and all original bytes frozen.
    if isinstance(material.get("listing_binding"), dict):
        material["listing_binding"].pop("as_of", None)
    # Volatile observation/cache metadata updates (e.g. a single question
    # entering cache) do not alter entity/subject identity and must not
    # invalidate a bank preview.
    for volatile_key in ("cached_observations", "cache_snapshot", "observation_sequence", "cache_updated_at"):
        material.pop(volatile_key, None)
    return _sha(material)


def _read(path):
    raw = Path(path).read_bytes()
    if MAX_BYTES is not None and len(raw) > MAX_BYTES:
        raise DashboardPrepareError("input_too_large", "Preparation input exceeds its limit")
    return loads_strict_json(raw.decode("utf-8-sig"))


def _new(path, value):
    return _new_raw(path, _bytes(value) + b"\n")


def _new_raw(path, raw):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as source_error:
        if path.read_bytes() != raw:
            raise DashboardPrepareError("immutable_input_conflict", "An immutable preparation input already exists", 409) from source_error


def _env(*, same_owner=False):
    value = {key: val for key, val in os.environ.items() if key.upper() in {
        "SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "USERPROFILE",
        "APPDATA", "LOCALAPPDATA", "SYSTEMDRIVE", "TEMP", "TMP", "TMPDIR"}}
    value.update(child_feedback_environment(same_owner=same_owner))
    value.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
    return value


def _ordered_route_targets(policy):
    """Use the original explicit owner choice; older approvals stay single-model."""
    if policy.get("protocol") != "stockwiki.refresh_owner_policy/1.6.0":
        return None
    try:
        route_validator = _require_schema_dep(validate_route_targets, "iqs_scan.query.api.validate_route_targets")
        targets = route_validator(policy.get("ordered_route_targets"),
                                  provider=policy["provider"], model=policy["model"])
        if any(targets[0][key] != policy["qa"][key]
               for key in ("route_id", "provider_config_ref")):
            raise ValueError("refresh_ordered_primary_mismatch")
    except (KeyError, TypeError, ValueError) as error:
        raise DashboardPrepareError("native_prepare_owner_policy_invalid",
                                    "Original owner model order is invalid", 409) from error
    return targets


def _recovery_subset(config, directory, manifest, native, policy):
    refs = parse_recovery_refs(config.get("prepare", {}))
    dialect = policy["protocol"].split("/")[-1]
    if refs is None and dialect in {"1.0.0", "1.1.0", "1.6.0"}:
        return None
    if refs is None or dialect not in {"1.2.0", "1.3.0"}:
        raise DashboardPrepareError("recovery_policy_refs_required", "Explicit controlled policy and original finite retry references must be selected together", 409)
    admission = _read(config["prepare"]["admission_config"])
    entity = native["binding"]["entity_id"]
    selected = native["selected_listing"]["security_id"]
    scopes = {q["id"]: {"scope": q["scope"], "scope_id": selected if q["scope"] == "security" else entity} for q in manifest["questions"]}
    query = {"entity_id": entity, "question_ids": list(scopes), "scope_bindings": scopes}
    path = directory / "recovery-projection-request.json"
    _new(path, query)
    projection = _native_cli(config, "qa", "src.utils.quick_scan_work_decision_inspect_cli", [
        "--ledger", admission["work_store"], "--policy", admission["budget_policy_file"], "--owner-controls", str(path)])
    if (projection.get("protocol") != "stockqa.owner_control_projection/1.0.0"
        or projection.get("entity_id") != entity or projection.get("authority") != "original_journal_read_not_permission"
        or type(projection.get("API_requests")) is not int or projection["API_requests"] != 0
        or type(projection.get("database_writes")) is not int or projection["database_writes"] != 0
        or not isinstance(projection.get("rows"), dict)):
        raise DashboardPrepareError("recovery_projection_invalid", "Original read-only recovery projection is unavailable", 409)
    by_work = {row["work_item_id"]: (qid, row) for qid, row in projection["rows"].items() if isinstance(row, dict) and isinstance(row.get("work_item_id"), str)}
    items = []
    purposes = set()
    eligible_states = ({"comparison": {"result_ready", "delivered"}} if dialect == "1.3.0" else
                       {"retry_unusable_checkpoint": {"result_ready"}, "retry_unusable_answer": {"failed"}})
    for ref in refs:
        match = by_work.get(ref["work_item_id"])
        if match is None:
            continue  # Explicit global references may include another company.
        qid, row = match
        if (qid not in scopes or row.get("retry_decision_id") != ref["decision_id"]
            or not isinstance(row.get("retry_purpose"), str) or row.get("retry_purpose") not in eligible_states
            or not isinstance(row.get("status"), str)
            or row.get("status") not in eligible_states.get(row.get("retry_purpose"), set())
            or type(row.get("generation")) is not int or row["generation"] < 1
            or type(row.get("target_generation")) is not int or row["target_generation"] != row["generation"] + 1
            or row.get("delivery_required") is not False):
            raise DashboardPrepareError("recovery_source_changed", "An exact original finite retry decision no longer matches", 409)
        purposes.add(row["retry_purpose"])
        items.append({"question_id": qid, **ref, "source_generation": row["generation"], "target_generation": row["target_generation"], "purpose": row["retry_purpose"]})
    if not items:
        raise DashboardPrepareError("recovery_source_missing", "No selected original recovery decision belongs to this exact company and bank", 409)
    items.sort(key=lambda row: row["question_id"])
    legacy = purposes == {"retry_unusable_checkpoint"}
    if legacy:
        for item in items:
            item.pop("purpose")
    return {"protocol": "iqs.dashboard-recovery-subset/" + ("1.0.0" if legacy else "1.1.0"),
        "purpose": "retry_unusable_checkpoint" if legacy else "native_controlled_retry",
        "execution_question_ids": [row["question_id"] for row in items], "execution_question_count": len(items),
        "full_bank_question_count": len(manifest["questions"]), "items": items}


def _timeouts(config):
    options = config.get("prepare", {})
    if 'work_lease_seconds' in options and (type(options['work_lease_seconds']) is not int
            or not 1 <= options['work_lease_seconds'] <= 86400):
        raise DashboardPrepareError('preparation_work_lease_invalid',
            'New work leases require 1–86400 integer seconds; existing leases are never renewed', 503)
    worker = options.get("worker_timeout_seconds", DEFAULT_SETTINGS.prepare_worker_timeout_seconds)
    native = options.get("native_timeout_seconds", DEFAULT_SETTINGS.prepare_native_timeout_seconds)
    if (type(worker) is not int or not 60 <= worker <= 3600 or
            type(native) is not int or not 30 <= native <= 900 or native > worker):
        raise DashboardPrepareError("preparation_timeouts_invalid",
            "Use worker timeout 60–3600s, native timeout 30–900s, native no greater than worker", 503)
    return worker, native


def _read_continuation_bank(config, binding, *, admission_config=None, ledger=None):
    if (admission_config is None) == (ledger is None):
        raise ValueError('exactly_one_original_bank_selector_required')
    selector = ('--ledger', ledger) if admission_config is None else ('--admission-config', admission_config)
    command = [config.get('stockqa_python') or sys.executable, '-B', '-X', 'utf8', '-m',
               'src.utils.quick_scan_continuation_bank_cli', selector[0], str(selector[1])]
    done = run_background(command, input=_bytes({
        'protocol': 'stockqa.continuation_bank_request/1.0.0', 'binding': binding,
    }), capture_output=True, env=_env(), cwd=config['stockqa_root'],
        timeout=_timeouts(config)[1])
    if done.returncode or (MAX_BYTES is not None and len(done.stdout) > MAX_BYTES):
        raise ValueError('invalid_original_binding_read')
    result = decode_owner_json(done.stdout)
    if (not isinstance(result, dict) or result.get('protocol') != 'iqs.original_work_bank_bindings/1.0.0'
        or any(type(result.get(counter)) is not int or result[counter] != 0
               for counter in ('API_requests', 'database_writes'))
        or not isinstance(result.get('rows'), list)
        or not all(isinstance(row, dict) for row in result['rows'])):
        raise ValueError('invalid_original_binding_read')
    return result['rows']


def _equivalent_frozen_bank(manifest, route, snapshot, binding, expected_hash):
    """Check raw hash integrity, subject binding, question contract, and cutoff."""
    invalid = DashboardPrepareError(
        "existing_work_bank_changed",
        "Unfinished original work differs in issuer/subject binding, question contract, or cutoff",
        409,
    )
    try:
        raw, route_raw = snapshot['manifest_raw'], snapshot['route_raw']
        if (not isinstance(raw, (bytes, bytearray))
                or not isinstance(route_raw, (bytes, bytearray))
                or not isinstance(expected_hash, str)
                or hashlib.sha256(raw).hexdigest() != expected_hash
                or snapshot.get('manifest_raw_sha256') != expected_hash):
            raise invalid
        old, old_route = json.loads(raw), json.loads(route_raw)
        snap_binding = snapshot['metadata']['binding']
        if not isinstance(snap_binding, dict) or not isinstance(binding, dict):
            raise invalid
        entity_id = binding.get('entity_id')
        as_of = route.get('as_of')
        if (not isinstance(entity_id, str) or not entity_id.strip()
                or not isinstance(as_of, str) or not as_of.strip()):
            raise invalid
        binding_keys = ('entity_id', 'identity_revision', 'perimeter_sha256')
        if (any(snap_binding.get(k) != binding.get(k) for k in binding_keys)
                or snap_binding.get('subject_key') != binding.get('subject_key')):
            raise invalid
        old_questions = [
            (q['id'], q.get('scope'), q.get('response_kind', 'score'))
            for q in old['questions']
        ]
        new_questions = [
            (q['id'], q.get('scope'), q.get('response_kind', 'score'))
            for q in manifest['questions']
        ]
        if not old_questions or old_questions != new_questions or old_route.get('as_of') != as_of:
            raise invalid
    except (KeyError, TypeError, ValueError) as error:
        if isinstance(error, DashboardPrepareError):
            raise
        raise invalid from error


def _reusable_bank(config, payload):
    """Reuse a matching active-work bank when available; otherwise fall back cleanly."""
    native, manifest, route = payload['native'], payload['manifest'], payload['route']
    binding = native['binding']
    scopes = {}
    for q in manifest['questions']:
        scope = q['scope']
        if scope not in {'entity', 'security'}:
            raise DashboardPrepareError('existing_work_scope_not_supported', 'Original scope requires explicit preparation', 409)
        if scope == 'security':
            selected_listing = native.get('selected_listing')
            if not isinstance(selected_listing, dict) or not selected_listing.get('security_id'):
                continue
            scopes[q['id']] = {'scope': scope, 'scope_id': selected_listing['security_id']}
        else:
            scopes[q['id']] = {'scope': scope, 'scope_id': binding['entity_id']}
    request = {k: binding[k] for k in ('entity_id', 'subject_key', 'perimeter_sha256', 'identity_revision')}
    request.update(information_cutoff=route['as_of'], scope_bindings=scopes)
    refs = parse_recovery_refs(config.get("prepare", {}))
    if refs is not None:
        request['controlled_work_refs'] = refs
    try:
        rows = _read_continuation_bank(config, request, admission_config=config['prepare']['admission_config'])
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        _LOGGER.warning("Continuation bank read unavailable (%s); preparing from current bank", error)
        return None
    if not rows:
        return None
    hashes = {row.get('manifest_raw_sha256') for row in rows}
    if len(hashes) != 1 or any(not isinstance(h, str) or re.fullmatch('[a-f0-9]{64}', h) is None for h in hashes):
        _LOGGER.warning("Active work has non-unique or invalid manifest hashes; preparing from current bank")
        return None
    expected_hash = next(iter(hashes))
    try:
        found = _owner_prepare(config, 'frozen_bank', {'binding': binding, 'manifest_sha256': expected_hash, 'now_utc': _now()})
        snapshot = _snapshot_bytes(found['snapshot'])
        _equivalent_frozen_bank(manifest, route, snapshot, binding, expected_hash)
    except DashboardPrepareError as error:
        if error.code in {'existing_work_bank_changed', 'existing_work_snapshot_required'}:
            _LOGGER.warning("Frozen active-work bank unavailable or changed (%s); preparing from current bank", error.code)
            return None
        raise
    if 'validation_error' in found:
        _LOGGER.warning("Frozen active-work bank validation error; preparing from current bank")
        return None
    if found.get('authorized') is not True:
        _LOGGER.warning("Frozen active-work route not executable; preparing from current bank")
        return None
    return {'decision_id': snapshot['decision_id'], 'manifest_raw_sha256': expected_hash,
        'route_raw_sha256': snapshot['route_raw_sha256'], 'work_bindings_sha256': _sha(rows),
        'work_count': len(rows), 'manifest_raw': snapshot['manifest_raw'].decode('utf-8'),
        'route_raw': snapshot['route_raw'].decode('utf-8')}


def _cached_scope_result(owner_state, questions, subject_ref, *, cache_clock="information_as_of"):
    """Only native all-reuse decisions are a zero-dispatch completion."""
    quote=owner_state.get('quote',{})
    if any(type(quote.get(key)) is not int or quote[key]!=0 for key in ('max_cost_micros','max_http_requests')):
        return None
    items=owner_state.get('items')
    wanted={q['id'] for q in questions}
    if not isinstance(items,list) or not wanted or len(items)!=len(wanted):return None
    projected=[]
    for item in items:
        if (not isinstance(item,dict) or item.get('question_id') not in wanted
            or item.get('subject_ref')!=subject_ref or item.get('decision')!='reuse'
            or not isinstance(item.get('reuse_observation_id'),str) or not item['reuse_observation_id']):return None
        projected.append({'question_id':item['question_id'],'observation_id':item['reuse_observation_id']})
    if {r['question_id'] for r in projected}!=wanted:return None
    return {'subject_ref':copy.deepcopy(subject_ref),'question_count':len(projected),'items':projected,
        **({'cache_clock':cache_clock} if cache_clock=='successful_scan' else {})}


def _cache_preview(config,payload):
    """Original W06/C06 reads without quote, grant, runtime keys or admission."""
    native,manifest,route=payload['native'],payload['manifest'],payload['route']
    binding=native.get('binding')
    if binding is None or config.get('prepare',{}).get('recovery_work_decision_refs') is not None:
        return None
    now = _now()
    selected = set(payload['question_ids'])
    questions = [question for question in manifest['questions'] if question['id'] in selected]
    if len(questions) != len(selected):
        raise DashboardPrepareError('question_subset_invalid','Selected question is not part of this company bank',409)
    plan = _owner_prepare(config, 'cache_plan', {'binding':binding,'questions':questions,'now_utc':now})
    if plan is None:
        return None
    snapshot = _snapshot_bytes(plan['snapshot'])
    try:
        _equivalent_frozen_bank(manifest,route,snapshot,binding,snapshot['manifest_raw_sha256'])
    except DashboardPrepareError as error:
        if error.code=='existing_work_bank_changed':
            return None
        raise
    if 'plan_error' in plan:
        _raise_owner_prepare_error(plan['plan_error'])
    rows = plan.get('rows')
    if (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
        or [row.get('question_id') for row in rows] != [q['id'] for q in questions]):
        raise DashboardPrepareError('native_response_invalid','Original cache plan did not bind every selected question',502)
    scopes, grouped = {}, {}
    for original, question in zip(rows, questions, strict=True):
        qid, ref, field = original['question_id'], original.get('subject_ref'), original.get('field')
        scope = 'segment' if route.get('scope') == 'segment' and question['scope'] == 'entity' else question['scope']
        security_id, listing_id, segment_id = None, None, None
        if scope == 'entity':
            scope_id = binding['entity_id']
        elif scope == 'security':
            listing = native['selected_listing']
            scope_id = security_id = listing['security_id']
            listing_id = listing['listing_id']
        elif scope == 'segment':
            scope_id = segment_id = route.get('segment_id')
        else:
            scope_id = None
        if (not isinstance(ref, dict) or not isinstance(field, dict) or not isinstance(scope_id, str)
            or ref.get('scope') != scope or ref.get('scope_id') != scope_id
            or ref.get('primary_issuer_id') != binding['entity_id']
            or (ref.get('security_id'), ref.get('listing_id'), ref.get('segment_id')) != (security_id, listing_id, segment_id)
            or type(ref.get('analysis_subject_revision')) is not int
            or any(ref.get(key) != binding.get(key) for key in ('entity_id','analysis_subject_id','analysis_subject_revision','perimeter_sha256'))
            or field.get('field_id') != qid or field.get('decision') != 'reuse'
            or not isinstance(field.get('reuse_observation_id'), str) or not field['reuse_observation_id']):
            raise DashboardPrepareError('native_response_invalid','Original cache plan returned a different question or scope',502)
        scopes[qid] = {'scope':scope,'scope_id':scope_id}
        row=grouped.setdefault(_sha(ref),{'subject_ref':ref,'question_count':0,'items':[]})
        row['items'].append({'question_id':qid,'observation_id':field['reuse_observation_id'],
            **({key:field[key] for key in ('information_as_of','cache_started_at','cache_valid_until') if key in field}
               if plan.get('cache_clock')=='successful_scan' else {})})
        row['question_count']+=1
    request={k:binding[k] for k in ('entity_id','subject_key','perimeter_sha256','identity_revision')}
    request.update(information_cutoff=route['as_of'],scope_bindings=scopes)
    try:
        if _read_continuation_bank(config, request, ledger=plan['work_store']):
            return None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return {'status':'cached','entity_id':binding['entity_id'],'execution_bundles':[],'cached_scopes':list(grouped.values()),'checked_at':now,
        'cached_question_count':len(selected),'question_count_total':len(selected),'API_requests':0,'dispatch_started':False,
        **({'cache_clock':'successful_scan'} if plan.get('cache_clock')=='successful_scan' else {}),
        'financial_accuracy_proven':False,'owner_state_changed':False,'information_cutoff':route['as_of']}


def _phase_artifacts(directory):
    """Names only: never copy captured answers, runtime files or credentials."""
    directory = Path(directory)
    phases = ["bootstrap.json", "final/manifest.json"]
    for scope in sorted(directory.glob("scope-*")):
        if scope.is_dir() and not scope.is_symlink():
            phases.extend(scope.name + "/" + name for name in (
                "query.json", "capture.json", "refresh.json", "owner-preview.json", "grant.json",
                "confirmation.json", "registration-request.json", "admission.json",
                "native-work-selection.json", "inspection-request.json", "prepared-scope.json"))
    return [name for name in phases if (directory / name).is_file()]


def _safe_root(value, label, *, exists=True):
    if not isinstance(value, str) or not Path(value).is_absolute():
        raise DashboardPrepareError("preparation_not_configured", f"Configure an absolute {label}", 503)
    path = Path(value)
    for parent in (path, *path.parents):
        try:
            metadata = parent.lstat()
        except FileNotFoundError:
            continue
        if parent.is_symlink() or getattr(metadata, "st_file_attributes", 0) & 0x400:
            raise DashboardPrepareError("preparation_path_redirected", "Preparation paths may not use links", 503)
    if exists and not path.exists():
        raise DashboardPrepareError("preparation_not_configured", f"Configured {label} does not exist", 503)
    return path


@contextmanager
def _apply_guard(config, preview_id):
    """An OS lock serializes the original fixed owner install-file namespace.

    Kernel release on process death permits unrelated company preparation.
    Candidate apply-started markers still prevent blind retry of partial work.
    """
    try:
        with control_lock(_control_path(config)):
            yield
    except ControlBusyError as source_error:
        raise DashboardPrepareError("owner_preparation_busy", "Another preparation currently owns this product's original owner namespace", 409) from source_error


def _control_path(config):
    return Path(config["iqs_root"]) / "runs/dashboard-preparation-locks" / (_sha(str(Path(config["workspace_root"]).resolve())) + ".lock")


class PrepareGateway:
    """Trusted deployment plus untrusted entity selection; zero paid dispatch."""
    def __init__(self, config):
        self.config = copy.deepcopy(config or {})
        self.options = self.config.get("prepare", {})
        self._lock = threading.RLock()

    def _deployment(self):
        for key in ("iqs_root", "stockwiki_root", "workspace_root"):
            _safe_root(self.config.get(key), key)
        options = self.options
        if not isinstance(options, dict):
            raise DashboardPrepareError("preparation_not_configured", "prepare must be an object", 503)
        state = _safe_root(str(options.get("state_root") or Path(self.config["iqs_root"]) / "runs/dashboard-preparation"), "prepare.state_root", exists=False)
        if not state.is_relative_to(Path(self.config["iqs_root"]).resolve()):
            raise DashboardPrepareError("preparation_not_configured", "Preparation state must belong to IQS", 503)
        return state

    @operation_scope()
    def _worker(self, operation, payload):
        self._deployment()
        timeout = (
            DEFAULT_SETTINGS.prepare_snapshot_timeout_seconds
            if operation == "snapshot"
            else _timeouts(self.config)[0]
        )
        try:
            completed = run_background([sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/dashboard_prepare.py"), "--worker"],
                cwd=self.config["iqs_root"], env=_env(same_owner=True), input=_bytes({"operation": operation,
                "config": self.config, "payload": payload}), capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired as source_error:
            raise DashboardPrepareError("preparation_timeout_unknown" if operation == "apply" else "owner_snapshot_timeout",
                "Original operation timed out; inspect its immutable journal before retrying", 504,
                {"operation": operation, "exception_type": "TimeoutExpired", "timeout_seconds": timeout,
                 "outcome_unknown": operation == "apply", "automatic_retry_allowed": False}) from source_error
        except OSError as error:
            raise DashboardPrepareError("owner_process_unavailable", "Original preparation process could not be started", 503,
                {"operation": operation, "exception_type": type(error).__name__}) from error
        if MAX_BYTES is not None and len(completed.stdout) > MAX_BYTES:
            raise DashboardPrepareError("owner_response_invalid", "Original owner response exceeds its limit", 502)
        try:
            response = decode_owner_json(completed.stdout.decode("utf-8"))
        except (UnicodeError, ValueError, RecursionError) as error:
            raise DashboardPrepareError("owner_response_invalid", "Original owner did not return its preparation envelope", 502) from error
        if not response.get("ok"):
            err_payload = response.get("error", {})
            raise DashboardPrepareError(err_payload.get("code", "owner_preparation_rejected"), err_payload.get("message", "Original owner refused preparation"), err_payload.get("status", 409), err_payload.get("details"))
        if completed.returncode:
            raise DashboardPrepareError("owner_preparation_failed", "Original owner preparation process failed", 502)
        return response["data"]

    def _resolve_module_package_id(self, *, required: bool = False) -> str | None:
        explicit = self.options.get("module_package_id")
        if isinstance(explicit, str) and explicit.strip():
            return explicit.strip()
        env_package = IQSSettings.read_env_optional_str("IQS_MODULE_PACKAGE_ID")
        if env_package is not None:
            return env_package
        iqs_root = self.config.get("iqs_root")
        if iqs_root and questions_api is not None:
            resolved = questions_api.resolve_default_routing_package_id(root=Path(iqs_root))
            if resolved is not None:
                return resolved
        if required:
            raise DashboardPrepareError(
                "module_package_id_required",
                "Configure prepare.module_package_id or IQS_MODULE_PACKAGE_ID (or provide a verified routing release).",
                409,
            )
        return None

    def status(self):
        try:
            self._deployment()
            owner_policy = _owner_prepare(self.config, 'policy', {})
            gaps = self._execution_gaps(owner_policy=owner_policy)
            return {"available": True, "bank_preview_available": True, "native_prepare_configured": not gaps,
                    "gaps": gaps, "module_package_id": self._resolve_module_package_id(required=False),
                    "profiles": [{"profile_id": key, "entity_id": row.get("entity_id"), "label": row.get("label", key)}
                                 for key, row in self.options.get("routing_profiles", {}).items()],
                    "API_requests": 0, "dispatch_started": False}
        except DashboardPrepareError as error:
            return {"available": False, "bank_preview_available": False, "gaps": [error.code], "API_requests": 0}

    def _execution_gaps(self, *, owner_policy=None):
        missing = []
        try:
            if owner_policy is None:
                owner_policy = _owner_prepare(self.config, 'policy', {})
            if owner_policy['sha256'] is None:
                missing.append("native_prepare_owner_policy_missing")
            else:
                original_policy = owner_policy['policy']
                protocol = original_policy.get("protocol") if isinstance(original_policy, dict) else None
                if not isinstance(protocol, str) or not protocol.startswith("stockwiki.refresh_owner_policy/"):
                    missing.append("native_prepare_owner_policy_invalid")
                elif protocol not in {"stockwiki.refresh_owner_policy/1.0.0", "stockwiki.refresh_owner_policy/1.1.0", "stockwiki.refresh_owner_policy/1.2.0", "stockwiki.refresh_owner_policy/1.3.0", "stockwiki.refresh_owner_policy/1.6.0"}:
                    missing.append("native_prepare_owner_dialect_not_supported")
                elif (protocol in {"stockwiki.refresh_owner_policy/1.2.0", "stockwiki.refresh_owner_policy/1.3.0"}) != (parse_recovery_refs(self.config.get("prepare", {})) is not None):
                    missing.append("recovery_policy_refs_required")
                else:
                    _ordered_route_targets(original_policy)
        except (OSError, ValueError, TypeError, KeyError):
            missing.append("native_prepare_owner_policy_invalid")
        for key in ("admission_config", "runtime_dir"):
            value = self.options.get(key)
            if not isinstance(value, str) or not Path(value).is_absolute() or not Path(value).exists():
                missing.append("prepare." + key)
        if isinstance(self.options.get("runtime_dir"), str) and not (Path(self.options["runtime_dir"]) / "llm_apis.json").is_file():
            missing.append("prepare.runtime_llm_config")
        try:
            _timeouts(self.config)
        except DashboardPrepareError:
            missing.append("prepare.timeouts")
        source = self.config.get("stockqa_root")
        if not isinstance(source, str) or not (Path(source) / "main_with_llm.py").is_file():
            missing.append("stockqa_root")
        producer = self.options.get("producer")
        if not isinstance(producer, dict) or set(producer) != {"component_version", "build_id"} or any(not isinstance(value, str) or not value for value in producer.values()):
            missing.append("prepare.producer")
        return missing

    def _configuration_binding(self, selection, *, owner_policy=None):
        """Bind this preparation, not append-only UI bundle registrations."""
        keys = ("iqs_root", "stockwiki_root", "stockwiki_python", "stockqa_root", "stockqa_python",
                "workspace_root", "iqs_release_root")
        options = {key: value for key, value in self.options.items()
                   if key not in {"routing_profiles", "agent", "delegation_ttl_seconds", "spend_authorization"}}
        profile_id = selection.get("profile_id")
        profile = self.options.get("routing_profiles", {}).get(profile_id) if profile_id else None
        selected_profile = {key: profile.get(key) for key in ("entity_id", "verified_facts", "user_policy")} if profile else None
        if owner_policy is None:
            owner_policy = _owner_prepare(self.config, 'policy', {})
        files = {owner_policy['path']:owner_policy['sha256']}
        paths = []
        for key in ("admission_config", "search_policy"):
            if self.options.get(key):
                paths.append(Path(self.options[key]))
        if self.options.get("runtime_dir"):
            paths.append(Path(self.options["runtime_dir"]) / "llm_apis.json")
        if self.options.get("admission_config") and Path(self.options["admission_config"]).is_file():
            admission = _read(self.options["admission_config"])
            if admission.get("budget_policy_file"):
                paths.append(Path(admission["budget_policy_file"]))
        for path in paths:
            files[str(path)] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        binding_doc = {"deployment": {key: self.config.get(key) for key in keys},
                       "options": options, "selected_profile": selected_profile, "native_input_file_hashes": files}
        if selection.get("enabled_lenses"):
            binding_doc["enabled_lenses"] = list(selection["enabled_lenses"])
        return _sha(binding_doc)

    def bank_preview(self, payload):
        if not isinstance(payload, dict) or set(payload) - {"entity_id", "as_of", "mode", "subject_key", "profile_id", "scope_selector", "security_id", "question_ids", "enabled_lenses"}:
            raise DashboardPrepareError("selection_invalid", "Select only an entity, cutoff, mode and registered profile")
        entity_id, as_of = payload.get("entity_id"), payload.get("as_of")
        if not isinstance(entity_id, str) or not re.fullmatch(r"ENT_[A-Za-z0-9_-]{1,100}", entity_id):
            raise DashboardPrepareError("entity_id_required", "Select an exact registered entity ID")
        try:
            cutoff = date.fromisoformat(as_of)
        except (ValueError, TypeError) as source_error:
            raise DashboardPrepareError("cutoff_invalid", "Select an ISO information cutoff date") from source_error
        if cutoff > datetime.now(timezone.utc).date():
            raise DashboardPrepareError("cutoff_invalid", "Information cutoff cannot be in the future")
        mode = payload.get("mode", "quick")
        if mode not in {"quick", "full"}:
            raise DashboardPrepareError("mode_invalid", "Select quick or full")
        scope_selector = payload.get("scope_selector", "existing")
        if scope_selector not in {"existing", "issuer_only"} or (scope_selector == "issuer_only" and payload.get("subject_key")):
            raise DashboardPrepareError("scope_selection_invalid", "Select an existing subject or the explicit issuer-only scope")
        profile_id = payload.get("profile_id")
        subset=payload.get('question_ids')
        if subset is not None and (not isinstance(subset,list) or not subset or any(not isinstance(q,str) or not q for q in subset)
            or len(set(subset))!=len(subset)):
            raise DashboardPrepareError('question_subset_invalid','Select a nonempty, unique question subset from this company bank')
        enabled_lenses = payload.get("enabled_lenses")
        if enabled_lenses is not None and (
            not isinstance(enabled_lenses, list)
            or any(not isinstance(m, str) or not m.strip() for m in enabled_lenses)
            or len(set(enabled_lenses)) != len(enabled_lenses)
        ):
            raise DashboardPrepareError("enabled_lenses_invalid", "Select unique non-empty registered lens module IDs")
        if subset is not None and parse_recovery_refs(self.config.get("prepare", {})) is not None:
            raise DashboardPrepareError('question_subset_recovery_conflict','A question subset cannot replace an original controlled-recovery selection')
        warnings = []
        registered_profile = self.options.get("routing_profiles", {}).get(profile_id) if profile_id else None
        if profile_id and registered_profile is not None and registered_profile.get("entity_id") not in {None, entity_id}:
            raise DashboardPrepareError("profile_not_registered", "This company has no such trusted routing profile")
        if profile_id and not registered_profile:
            warnings.append({"code": "routing_profile_fallback_common",
                             "detail": f"Unregistered routing profile '{profile_id}'; fell back to default common routing."})
            profile = {}
        else:
            profile = registered_profile or {}
        state = self._deployment()
        # Authority is selected now, independently of the answer information
        # cutoff. Freeze the complete server instant, including its time of day;
        # today's issuer receipt may have been verified after UTC midnight.
        owner_snapshot_as_of = _now()
        native = self._worker("snapshot", {"entity_id": entity_id, "as_of": as_of,
            "owner_snapshot_as_of": owner_snapshot_as_of,
            "scope_as_of": owner_snapshot_as_of if scope_selector == "issuer_only" else None,
            "subject_key": payload.get("subject_key"), "scope_selector": scope_selector, "security_id": payload.get("security_id")})
        module_registry = routing = question_sets = _require_schema_dep(questions_api, "iqs_scan.questions.api")
        identity, binding = native["identity"], native["binding"]
        issuer = identity["payload"]
        all_listings = issuer.get("listings") or []
        listings = [row for row in all_listings if row.get("listing_status") in {"active", "suspended"}]
        listing = native.get("selected_listing")
        has_active_listing = bool(listings) and isinstance(listing, dict)
        if not has_active_listing:
            warnings.append({
                "code": "no_active_listing_entity_scope_only",
                "detail": "Delisted or private entity has no active listing; preparing entity-level scope and marking listing-scoped questions not_applicable.",
            })
        route_ticker = listing["ticker"] if isinstance(listing, dict) and listing.get("ticker") else "UNLISTED"
        route_exchange = listing["exchange_raw"] if isinstance(listing, dict) and listing.get("exchange_raw") else "UNLISTED"
        route_security_id = listing.get("security_id") if has_active_listing else None
        route_input = {"entity_id": entity_id, "identity_ref": binding["route_identity_ref"] if binding else "stockwiki.identity-export-g2b:" + _sha(identity),
                       "company": issuer["canonical_name"], "ticker": route_ticker, "exchange": route_exchange,
                       "as_of": as_of, "security_id": route_security_id, "requested_mode": mode, "verified_facts": profile.get("verified_facts", [])}
        now, preview_id = _now(), "prepare_" + uuid.uuid4().hex
        directory = state / "candidates" / preview_id
        package_id = self._resolve_module_package_id(required=True)
        code_root = Path(self.config["iqs_root"])
        fact_ids = None
        if subset:
            package, _, _, _ = module_registry.load_package(package_id, root=code_root)
            fact_bank = package['format_resources'].get(module_registry.FACT_BANK_RESOURCE, {})
            fact_ids = [q['id'] for q in fact_bank.get('questions', []) if q['id'] in subset] or None
        effective_user_policy = copy.deepcopy(profile.get("user_policy")) if isinstance(profile.get("user_policy"), dict) else None
        if enabled_lenses:
            if effective_user_policy is None:
                effective_user_policy = {"enabled_lenses": list(enabled_lenses)}
            else:
                existing_lenses = effective_user_policy.get("enabled_lenses")
                if existing_lenses is None:
                    effective_user_policy["enabled_lenses"] = list(enabled_lenses)
                elif isinstance(existing_lenses, list):
                    effective_user_policy["enabled_lenses"] = list(dict.fromkeys([*existing_lenses, *enabled_lenses]))
        route = routing.resolve_route_decision(route_input, package_id=package_id,
            user_policy=effective_user_policy, now_utc=now, root=code_root)
        directory.mkdir(parents=True, exist_ok=False)
        try:
            proposed = directory / "proposed-bank"
            question_sets.compose_from_route(route, proposed, now_utc=now,
                expected_route_decision_id=route["decision_id"], answer_format="standard-1",
                **({'fact_question_ids': fact_ids} if fact_ids else {}))
            _new(proposed / "route.json", route)
            manifest = _read(proposed / "manifest.json")
            if subset is not None and set(subset)-{q['id'] for q in manifest['questions']}:
                raise DashboardPrepareError('question_subset_invalid','Selected question is not part of this company bank')
            not_applicable_questions = []
            if not has_active_listing:
                not_applicable_questions = [
                    {"question_id": q["id"], "scope": "security", "status": "not_applicable", "reason": "no_active_listing"}
                    for q in manifest["questions"]
                    if q.get("scope") == "security"
                ]
            not_applicable_ids = {item["question_id"] for item in not_applicable_questions}
            requested = [
                q['id'] for q in manifest['questions']
                if (subset is None or q['id'] in subset) and q['id'] not in not_applicable_ids
            ]
            cached=self._worker('cache_preview',{'native':native,'manifest':manifest,'route':route,
                'question_ids':requested}) if binding is not None else None
            owner_policy = _owner_prepare(self.config, 'policy', {})
            gaps = self._execution_gaps(owner_policy=owner_policy)
            if cached is not None:gaps=[]
            reused = self._worker("bank_reuse", {"native": native, "manifest": manifest, "route": route}) if binding is not None and not gaps and cached is None else None
            _new_raw(directory / "manifest.json", reused['manifest_raw'].encode('utf-8') if reused else (proposed / "manifest.json").read_bytes())
            _new_raw(directory / "questions.json", (proposed / "questions.json").read_bytes())
            _new(directory / "identity.json", identity)
            _new_raw(directory / "route.json", reused['route_raw'].encode('utf-8') if reused else (proposed / "route.json").read_bytes())
            _new(directory / "native.json", native)
            manifest = _read(directory / "manifest.json")
            route = _read(directory / "route.json")
            recovery = _recovery_subset(self.config, directory, manifest, native, owner_policy['policy']) if not gaps and cached is None else None
            if issuer["identity_state"] != "verified":
                gaps.append("route_identity_unverified")
            if binding is None and native.get("bootstrap") is None:
                gaps.append(native.get("subject_gap", "subject_authority_missing"))
            if len(listings) > 1 and not payload.get("security_id"):
                gaps.append("security_selection_required")
            record = {"protocol": PROTOCOL, "preview_id": preview_id, "created_at": now,
                      "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                      "selection": payload, "snapshot_sha256": _snapshot_sha(native),
                      "config_sha256": self._configuration_binding(payload, owner_policy=owner_policy),
                      "owner_snapshot_as_of": native["owner_snapshot_as_of"], "scope_as_of": native["scope_as_of"],
                      "files": {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                                for name in ("identity.json", "route.json", "native.json", "manifest.json", "questions.json",
                                    "proposed-bank/route.json", "proposed-bank/manifest.json", "proposed-bank/questions.json")},
                      "bank_reuse": {k:v for k,v in reused.items() if k not in {'manifest_raw','route_raw'}} if reused else None,
                      "bank": {"entity_id": entity_id, "company": issuer["canonical_name"], "identity_state": issuer["identity_state"],
                               "information_cutoff": as_of, "mode": mode, "module_package_id": manifest["module_package_id"],
                               "modules": manifest["modules"], "question_count": len(manifest["questions"]),
                               "question_ids": [row["id"] for row in manifest["questions"]],
                               "classification_status": route["status"], "coverage_gaps": route["dispatch_plan"]["coverage_gaps"]},
                      "subject_candidates": native["subjects"], "gaps": sorted(set(gaps)), "can_prepare": not gaps,
                      "entity_id": entity_id, "question_count": len(manifest["questions"]),
                      "questions": [{"id": row["id"], "module_id": row["module_id"], "question": row.get("text", row.get("question", ""))} for row in manifest["questions"]],
                      "available_subjects": native["subjects"],
                      "available_listings": listings, "selected_security": listing,
                      "selected_subject": ({"key": binding["subject_key"], "scope_kind": binding["subject"]["scope_kind"]} if binding else
                                           {"key": native["bootstrap"]["subject_key"], "scope_kind": "standalone_issuer"} if native.get("bootstrap") else None),
                      "blocked_reasons": sorted(set(gaps)), "can_apply": not gaps,
                      "warnings": warnings, "not_applicable_questions": not_applicable_questions}
            record["recovery_subset"] = recovery
            record['cache_only_available']=cached is not None
            if cached is not None:
                # The original read already returned these observation IDs.
                # Viewing them needs neither confirmation nor an apply job.
                record['cached_result']=cached
            record["execution_question_ids"] = recovery["execution_question_ids"] if recovery else requested
            record["execution_question_count"] = len(record["execution_question_ids"])
            if recovery:
                record["files"]["recovery-projection-request.json"] = hashlib.sha256((directory / "recovery-projection-request.json").read_bytes()).hexdigest()
            record["preview_token"] = _sha(record)
            _new(directory / "preview.json", record)
        except Exception:
            # A failed candidate remains an explicit unfinished local artifact,
            # never an admitted bundle; do not delete another process's state.
            raise
        return {**record, "owner_database_writes": 0, "API_requests": 0, "dispatch_started": False,
                "meaning": "Bank candidate only; apply registers the selected work with its owner"}

    @staticmethod
    def _subject_binding_matches(frozen_native, current_native):
        """Ensure issuer identity, subject binding, listing, and bootstrap stay aligned."""
        if not isinstance(frozen_native, dict) or not isinstance(current_native, dict):
            return False

        def _extract(native_doc):
            identity = native_doc.get("identity")
            issuer = identity.get("payload") if isinstance(identity, dict) else None
            if not isinstance(issuer, dict):
                return None
            entity_id = issuer.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id.strip():
                return None
            binding = native_doc.get("binding")
            if binding is not None and not isinstance(binding, dict):
                return None
            listing = native_doc.get("selected_listing")
            if listing is not None and not isinstance(listing, dict):
                return None
            listing_binding = native_doc.get("listing_binding")
            if listing_binding is not None and not isinstance(listing_binding, dict):
                return None
            bootstrap = native_doc.get("bootstrap")
            if bootstrap is not None and not isinstance(bootstrap, dict):
                return None
            return (
                (entity_id, issuer.get("identity_revision"), issuer.get("identity_state")),
                None if binding is None else (
                    binding.get("entity_id"),
                    binding.get("subject_key"),
                    binding.get("analysis_subject_id"),
                    binding.get("analysis_subject_revision"),
                    binding.get("perimeter_sha256"),
                    binding.get("identity_revision"),
                    binding.get("route_identity_ref"),
                ),
                None if listing is None else (
                    listing.get("security_id"),
                    listing.get("listing_id"),
                    listing.get("listing_status"),
                ),
                None if listing_binding is None else (
                    listing_binding.get("entity_id"),
                    listing_binding.get("identity_revision"),
                    listing_binding.get("listing_id"),
                    listing_binding.get("security_id"),
                ),
                None if bootstrap is None else (
                    bootstrap.get("subject_key"),
                    bootstrap.get("preview_sha256"),
                ),
            )

        left = _extract(frozen_native)
        right = _extract(current_native)
        return left is not None and left == right

    def _validated_selection(self, payload):
        if not isinstance(payload, dict) or not {"preview_id", "preview_token"}.issubset(payload):
            raise DashboardPrepareError("selection_invalid", "Apply only an exact preparation preview")
        preview_id = payload.get("preview_id")
        if not isinstance(preview_id, str) or not re.fullmatch("prepare_[a-f0-9]{32}", preview_id):
            raise DashboardPrepareError("preview_unknown", "Preparation preview is not registered", 404)
        directory = self._deployment() / "candidates" / preview_id
        _safe_root(str(directory), "candidate directory", exists=False)
        if not (directory / "preview.json").is_file():
            raise DashboardPrepareError("preview_unknown", "Preparation preview is not registered", 404)
        record = _read(directory / "preview.json")
        if (payload["preview_token"] != record.get("preview_token")
                or record.get("preview_token") != _sha({k: v for k, v in record.items() if k != "preview_token"})):
            raise DashboardPrepareError("preview_stale", "Review the exact bank preview again", 409)
        if (not isinstance(record.get("files"), dict)
                or record.get("config_sha256") != self._configuration_binding(record["selection"])):
            raise DashboardPrepareError("preview_stale", "Preparation inputs or deployment changed", 409)
        resolved_dir = directory.resolve()
        for name, digest in record["files"].items():
            if not isinstance(name, str) or not name or not isinstance(digest, str):
                raise DashboardPrepareError("preview_stale", "Preparation inputs or deployment changed", 409)
            candidate_path = directory / name
            if candidate_path.is_symlink() or any(
                parent.is_symlink()
                for parent in candidate_path.parents
                if parent != directory and directory in parent.parents
            ):
                raise DashboardPrepareError("preview_stale", "Preparation inputs or deployment changed", 409)
            try:
                resolved_file = candidate_path.resolve(strict=True)
            except OSError:
                raise DashboardPrepareError("preview_stale", "Preparation inputs or deployment changed", 409) from None
            if (resolved_file == resolved_dir
                    or not resolved_file.is_relative_to(resolved_dir)
                    or not resolved_file.is_file()
                    or hashlib.sha256(resolved_file.read_bytes()).hexdigest() != digest):
                raise DashboardPrepareError("preview_stale", "Preparation inputs or deployment changed", 409)
        if not (directory / "applied.json").exists():
            native = _read(directory / "native.json")
            if (record["selection"].get("scope_selector") == "issuer_only" or native.get("bootstrap")) and (
                not isinstance(native.get("scope_as_of"), str) or not native["scope_as_of"].strip()
            ):
                raise DashboardPrepareError(
                    "preview_stale",
                    "Issuer-only bootstrap candidate requires frozen scope_as_of; create a new bank preview",
                    409,
                )
            if not record["can_prepare"]:
                raise DashboardPrepareError("preparation_blocked", "Original preparation prerequisites are missing", 409, {"gaps": record["gaps"]})
        return directory, record

    def validate_selection(self, payload):
        """Read-only preflight for async submission; never occupy a bad token."""
        directory, record = self._validated_selection(payload)
        return {"preview_id": record["preview_id"], "valid": True,
                "status": self.preparation(record["preview_id"])["status"], "API_requests": 0, "owner_database_writes": 0}

    def apply(self, payload):
        with self._lock:
            directory, record = self._validated_selection(payload)
            preview_id = record["preview_id"]
            result_path = directory / "applied.json"
            if result_path.exists():
                return {**_read(result_path), "replayed": True}
            if (directory / "apply-started.json").exists():
                raise DashboardPrepareError("preparation_partial", "An earlier preparation may have changed original owner state; inspect its journal before an explicit recovery", 409,
                    {"preview_id": preview_id, "recovery": "Read preparation status and original immutable phase artifacts before another registration"})
            frozen_native = _read(directory / "native.json")
            selected_listing = frozen_native.get("selected_listing")
            owner_snapshot_as_of = frozen_native.get("owner_snapshot_as_of")
            if not isinstance(owner_snapshot_as_of, str) or not owner_snapshot_as_of.strip():
                owner_snapshot_as_of = _now()
            scope_as_of = frozen_native.get("scope_as_of")
            native = self._worker("snapshot", {"entity_id": record["bank"]["entity_id"], "as_of": record["bank"]["information_cutoff"],
                                             "owner_snapshot_as_of": owner_snapshot_as_of, "scope_as_of": scope_as_of,
                                             "subject_key": frozen_native["binding"]["subject_key"] if frozen_native["binding"] else None,
                                             "scope_selector": record["selection"].get("scope_selector", "existing"),
                                             "security_id": selected_listing["security_id"] if isinstance(selected_listing, dict) else None})
            if not self._subject_binding_matches(frozen_native, native):
                raise DashboardPrepareError("preview_stale", "Original issuer or subject binding changed", 409)
            current_anchor = native.get("anchor")
            current_anchor_decision_id = (
                current_anchor.get("decision_id") if isinstance(current_anchor, dict) else None
            )
            with _apply_guard(self.config, preview_id):
                _new(directory / "apply-started.json", {"preview_id": preview_id, "started_at": _now(),
                     "preview_token": record["preview_token"], "API_requests": 0})
                try:
                    result = self._worker(
                        "apply",
                        {
                            "directory": str(directory),
                            "current_anchor_decision_id": current_anchor_decision_id,
                        },
                    )
                except DashboardPrepareError as error:
                    _new(directory / "apply-error.json", {"failed_at": _now(), "code": error.code,
                        "details": error.details, "completed_phases": _phase_artifacts(directory),
                        "automatic_retry_allowed": False})
                    raise
                _new(result_path, result)
                return result

    def preparation(self, preview_id):
        """Read preparation artifacts only; never confirm, admit or dispatch."""
        if not isinstance(preview_id, str) or not re.fullmatch("prepare_[a-f0-9]{32}", preview_id):
            raise DashboardPrepareError("preview_unknown", "Preparation preview is not registered", 404)
        directory = self._deployment() / "candidates" / preview_id
        if not (directory / "preview.json").is_file():
            raise DashboardPrepareError("preview_unknown", "Preparation preview is not registered", 404)
        result = directory / "applied.json"
        if result.is_file():
            return {"status": "prepared", "result": _read(result), "API_requests": 0, "owner_database_writes": 0}
        stages = _phase_artifacts(directory)
        return {"status": "partial" if (directory / "apply-started.json").is_file() else "not_applied",
                "preview_id": preview_id, "completed_phases": stages, "automatic_retry_allowed": False,
                "last_error": _read(directory / "apply-error.json") if (directory / "apply-error.json").is_file() else None,
                "API_requests": 0, "owner_database_writes": 0}


def _snapshot(config, payload):
    reply = _owner_prepare(config, 'snapshot', {**payload, 'now_utc': _now(),
        'authorization_reference': config.get('prepare', {}).get('authorization_reference', '')})
    if not isinstance(reply, dict) or set(reply) not in ({'identity', 'selection'}, {'identity', 'selection_error'}):
        raise DashboardPrepareError('native_response_invalid', 'Original owner did not return its identity snapshot', 502)
    identity = reply['identity']
    # The exact G2b identity is validated by the consuming IQS contract before
    # any listing, subject, route anchor or owner selection refusal is used.
    try:
        context = identity['trusted_context']
        contract_api.validate_entity(identity['payload'], trusted_identity_receipts=context['identity_receipts'],
            trusted_source_bindings=context['source_bindings'], trusted_market_registry=context['market_registry'],
            wire_profile='stockwiki-g2b/1.1.0')
    except (ValueError, KeyError, TypeError, AttributeError, contract_api.JsonSchemaValidationError) as source_error:
        raise DashboardPrepareError('owner_identity_contract_invalid',
            'Complete or correct the original identity attributes and evidence, then create a new bank preview', 409,
            {'required_action': 'repair_original_identity_and_create_new_preview'}) from source_error
    issuer = identity['payload']
    if issuer.get('entity_id') != payload['entity_id']:
        raise DashboardPrepareError('native_response_invalid', 'Original owner returned a different entity', 502)
    if 'selection_error' in reply:
        _raise_owner_prepare_error(reply['selection_error'])
    selection = reply['selection']
    if not isinstance(selection, dict) or set(selection) != {
        'subjects', 'binding', 'anchor', 'subject_gap', 'bootstrap', 'owner_snapshot_as_of',
        'scope_as_of', 'selected_listing', 'listing_binding',
    }:
        raise DashboardPrepareError('native_response_invalid', 'Original owner did not return a scope selection', 502)
    listing, listing_binding, binding = selection['selected_listing'], selection['listing_binding'], selection['binding']
    bound_listing = listing_binding.get('listing') if isinstance(listing_binding, dict) else None
    issuer_listings = issuer.get('listings') or []
    active_issuer_listings = [row for row in issuer_listings if row.get('listing_status') in {'active', 'suspended'}]
    listing_invalid = (
        (listing is None and bool(active_issuer_listings))
        or (listing is not None and (not isinstance(listing, dict) or listing not in issuer_listings))
    )
    if (listing_invalid
        or (payload.get('security_id') and (not isinstance(listing, dict) or listing.get('security_id') != payload['security_id']))
        or selection['owner_snapshot_as_of'] != payload['owner_snapshot_as_of']
        or selection['scope_as_of'] != payload.get('scope_as_of')
        or (binding is not None and (not isinstance(binding, dict) or binding.get('entity_id') != issuer['entity_id']
            or type(binding.get('identity_revision')) is not int
            or binding.get('identity_revision') != issuer.get('identity_revision')))
        or (listing_binding is not None and (not isinstance(bound_listing, dict)
            or not isinstance(listing, dict)
            or listing_binding.get('entity_id') != issuer['entity_id']
            or type(listing_binding.get('identity_revision')) is not int
            or listing_binding.get('identity_revision') != issuer.get('identity_revision')
            or any(bound_listing.get(key) != listing.get(key) for key in ('entity_id','security_id','listing_id'))))):
        raise DashboardPrepareError('native_response_invalid', 'Original owner scope did not match the requested identity', 502)
    return {'identity': identity, **selection}


def _snapshot_bytes(snapshot):
    try:
        return {**snapshot, 'manifest_raw':snapshot['manifest_raw'].encode('utf-8'),
                'route_raw':snapshot['route_raw'].encode('utf-8')}
    except (KeyError, AttributeError, TypeError) as error:
        raise DashboardPrepareError('native_response_invalid','Original owner snapshot bytes are missing',502) from error


def _raise_owner_prepare_error(error):
    if (not isinstance(error, dict) or not isinstance(error.get('code'), str)
        or not isinstance(error.get('message'), str) or type(error.get('status')) is not int
        or not 400 <= error['status'] <= 599 or not isinstance(error.get('details'), dict)):
        raise DashboardPrepareError('native_response_invalid', 'Original owner returned an invalid refusal', 502)
    raise DashboardPrepareError(error['code'], error['message'], error['status'], error['details'])


def _owner_prepare(config, operation, payload, *, iqs_release_root=None):
    arguments = ['--root', config['workspace_root'], '--iqs-code-root', config['iqs_root'],
                 '--iqs-release-root', iqs_release_root or config.get('iqs_release_root') or config['iqs_root']]
    return _native_cli(config, 'wiki', _OWNER_COMMAND, arguments, owner_operation=operation,
        timeout_override=60 if operation in {'snapshot', 'policy'} else None,
        input_value={'protocol':_OWNER_REQUEST,'operation':operation,'payload':payload})


def _route_command(config, action, subject_key, arguments, *, release_root):
    result = _native_cli(config, 'wiki', 'stockwiki.quick_scan_routes_cli',
        ['--root', config['workspace_root'], 'quick-scan-route-' + action, '--iqs-code-root', config['iqs_root'],
         '--iqs-release-root', release_root, '--subject-key', subject_key, *arguments])
    if (result.get('protocol') != 'stockwiki.route_store_cli/1.0.0' or result.get('action') != action
        or result.get('status') != 'ok' or result.get('paid_dispatch_started') is not False):
        raise DashboardPrepareError('native_response_invalid', 'Original owner route response did not match the operation', 502)
    return result['payload']


@operation_scope()
def _native_cli(config, kind, module, arguments, *, input_value=None, owner_operation=None, timeout_override=None):
    try:
        return _native_command(config, kind, module, arguments, input_value, owner_operation, timeout_override)
    except DashboardPrepareError as error:
        diagnostic = record_operation_failure(error, "prepare.owner", code=error.code,
                                              directory=config.get("state_root"), refusal=400 <= error.status < 500)
        error.details.setdefault("failure_diagnostic", diagnostic)
        raise


def _native_command(config, kind, module, arguments, input_value, owner_operation, timeout_override):
    code_root = config["stockwiki_root" if kind == "wiki" else "stockqa_root"]
    interpreter = config.get("stockwiki_python" if kind == "wiki" else "stockqa_python") or sys.executable
    env = _env()
    env["PYTHONPATH"] = code_root
    cwd = config.get("prepare", {}).get("runtime_dir", code_root) if kind == "qa" else code_root
    timeout = _timeouts(config)[1] if timeout_override is None else timeout_override
    stage = [value for value in arguments if value in {"--request", "--question-manifest", "--native-work-selection", "--input-locations"}]
    details = {"native_module": module, "native_selectors": stage, "timeout_seconds": timeout}
    try:
        done = run_background([interpreter, "-B", "-X", "utf8", "-m", module, *arguments], cwd=cwd, env=env,
                              input=_bytes(input_value) if input_value is not None else None,
                              capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        diagnostic = record_operation_failure(error, "prepare.owner", code="native_preparation_timeout_unknown",
                                              directory=config.get("state_root"))
        raise DashboardPrepareError("native_preparation_timeout_unknown",
            "Original native stage timed out; inspect the recorded phases before an explicit recovery", 504,
            {**details, "exception_type": "TimeoutExpired", "outcome_unknown": True,
             "automatic_retry_allowed": False, "failure_diagnostic": diagnostic}) from error
    except OSError as error:
        diagnostic = record_operation_failure(error, "prepare.owner", code="native_transport_unavailable",
                                              directory=config.get("state_root"))
        raise DashboardPrepareError("native_transport_unavailable", "Original native process could not be started", 503,
            {**details, "exception_type": type(error).__name__, "failure_diagnostic": diagnostic}) from error
    details["native_returncode"] = done.returncode
    refusal = owner_refusal(done.stderr) if done.returncode and not done.stdout.strip() else None
    if refusal:
        details["failure_diagnostic"] = record_operation_failure(
            None, "prepare.owner", code=refusal, directory=config.get("state_root"), refusal=True)
        raise DashboardPrepareError(refusal, "Original native command refused preparation", 409, details)
    if MAX_BYTES is not None and len(done.stdout) > MAX_BYTES:
        raise DashboardPrepareError("native_response_invalid", "Original native response exceeds its limit", 502)
    try:
        result = decode_owner_json(done.stdout.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError) as error:
        raise DashboardPrepareError("native_response_invalid", "Original native command did not return JSON", 502,
            {**details, "exception_type": type(error).__name__}) from error
    if not isinstance(result, dict):
        raise DashboardPrepareError("native_response_invalid", "Original native command did not return an object", 502, details)
    if owner_operation is not None:
        key = 'error' if done.returncode else 'result'
        allowed_absent = owner_operation in {'cache_plan','frozen_snapshot'}
        if (set(result) != {'protocol','operation',key} or result['protocol'] != _OWNER_REPLY
            or result['operation'] != owner_operation or done.returncode not in {0,2}
            or (key == 'result' and not isinstance(result[key], dict)
                and (result[key] is not None or not allowed_absent))):
            raise DashboardPrepareError('native_response_invalid', 'Original preparation response did not match the operation', 502, details)
        if key == 'error':
            _raise_owner_prepare_error(result[key])
        return result[key]
    if done.returncode:
        code = result.get("error_code", result.get("reason"))
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", code):
            code = "native_preparation_rejected"
        raise DashboardPrepareError(code, "Original native command refused preparation", 409,
            {**details, "native_error_code": code})
    return result


def _apply(config, payload):
    options, directory = config["prepare"], Path(payload["directory"])
    record, native = _read(directory / "preview.json"), _read(directory / "native.json")
    manifest, route = _read(directory / "manifest.json"), _read(directory / "route.json")
    cached=_cache_preview(config,{'native':native,'manifest':manifest,'route':route,
        'question_ids':record['execution_question_ids']})
    if cached is not None:
        result={**cached,'protocol':PROTOCOL,'full_bank_question_count':record['bank']['question_count'],
            'company':record['bank']['company'],
            'execution_question_ids':record['execution_question_ids'],'execution_question_count':len(record['execution_question_ids']),
            'recovery_subset':None,'meaning':'Original fresh observations reused; no new executor work, grant, confirmation or paid admission'}
        _new(directory/'applied.json',result)
        return result
    admission = _read(options["admission_config"])
    policy = _owner_prepare(config, 'policy', {})['policy']
    recovery = _recovery_subset(config, directory, manifest, native, policy)
    if recovery != record.get("recovery_subset"):
        raise DashboardPrepareError("recovery_source_changed", "Original recovery controls changed after the bank preview", 409)
    expected = {"stockwiki_code_root": config["stockwiki_root"], "stockwiki_workspace_root": config["workspace_root"],
                "iqs_code_root": config["iqs_root"], "iqs_release_root": config.get("iqs_release_root", config["iqs_root"])}
    if any(Path(admission[key]).resolve() != Path(value).resolve() for key, value in expected.items()) or Path(policy["qa"]["work_store"]).resolve() != Path(admission["work_store"]).resolve() or Path(policy["qa"]["budget_policy_file"]).resolve() != Path(admission["budget_policy_file"]).resolve():
        raise DashboardPrepareError("native_deployment_mismatch", "Original admission and owner deployment differ", 409)
    # A later company scan needs fresh immutable input directories, while
    # keeping the SAME original work/budget ledger. Do not overwrite an older
    # subject_hash bundle or enlarge/reset its budget to make a refresh pass.
    admission = copy.deepcopy(admission)
    for key, folder in (("execution_inputs_root", "native-inputs"), ("runs_dir", "admission-runs")):
        (directory / folder).mkdir(parents=True, exist_ok=True)
        admission[key] = str(directory / folder)
    admission_path = directory / "admission-config.json"
    _new(admission_path, admission)
    config = copy.deepcopy(config)
    config["prepare"]["admission_config"] = str(admission_path)
    options = config["prepare"]
    binding = native["binding"]
    frozen_dir = directory
    if native.get("bootstrap"):
        scope_as_of = native.get("scope_as_of")
        if not isinstance(scope_as_of, str) or not scope_as_of.strip():
            raise DashboardPrepareError(
                "preview_stale",
                "Issuer-only bootstrap candidate requires frozen scope_as_of; create a new bank preview",
                409,
            )
        applied = _owner_prepare(config, 'bootstrap_apply', {'entity_id': record['bank']['entity_id'],
            'scope_as_of': scope_as_of, 'authorization_reference': options.get('authorization_reference', ''),
            'expected_preview_sha256': native['bootstrap']['preview_sha256']}, iqs_release_root=expected['iqs_release_root'])
        bootstrap, binding = applied['bootstrap'], applied['binding']
        if binding.get('entity_id') != record['bank']['entity_id'] or binding.get('subject_key') != bootstrap.get('subject_key'):
            raise DashboardPrepareError('native_response_invalid','Original issuer bootstrap did not return the selected subject',502)
        _new(directory / "bootstrap.json", bootstrap)
        # A draft subject was never a trust root. After ORIGINAL owner apply,
        # freeze a new final route/bank linked to the untouched initial preview.
        routing = question_sets = _require_schema_dep(questions_api, "iqs_scan.questions.api")
        final_input = {key: route["profile_context"][key] for key in ("entity_id", "company", "ticker", "exchange", "as_of", "security_id")}
        final_input.update(identity_ref=binding["route_identity_ref"], requested_mode=record["bank"]["mode"])
        selected_profile = options.get("routing_profiles", {}).get(record["selection"].get("profile_id"), {})
        final_input["verified_facts"] = selected_profile.get("verified_facts", [])
        route = routing.resolve_route_decision(final_input, package_id=record["bank"]["module_package_id"],
            user_policy=selected_profile.get("user_policy"), now_utc=_now(), root=Path(config["iqs_root"]))
        frozen_dir = directory / "final"
        question_sets.compose_from_route(route, frozen_dir, now_utc=_now(),
            expected_route_decision_id=route["decision_id"], answer_format="standard-1",
            **({'fact_question_ids': manifest['fact_question_ids']} if 'fact_question_ids' in manifest else {}))
        _new(frozen_dir / "route.json", route)
        _new_raw(frozen_dir / "identity.json", (directory / "identity.json").read_bytes())
        _new(frozen_dir / "preparation-lineage.json", {"draft_preview_id": record["preview_id"], "draft_preview_token": record["preview_token"],
            "draft_manifest_sha256": record["files"]["manifest.json"], "original_bootstrap_preview_sha256": native["bootstrap"]["preview_sha256"],
            "subject_key": binding["subject_key"], "scope_semantics": bootstrap.get("scope_semantics"), "authority_from_draft": False})
        manifest = _read(frozen_dir / "manifest.json")
        if [row["id"] for row in manifest["questions"]] != record["bank"]["question_ids"]:
            raise DashboardPrepareError("prepared_bank_changed", "The original applied scope changed the previewed question selection", 409)
    reconciled_reuse = record.get('bank_reuse')
    if (directory / "proposed-bank/manifest.json").exists() and native.get('binding'):
        latest = _reusable_bank(config, {'native': native,
            'manifest': _read(directory / 'proposed-bank/manifest.json'),
            'route': _read(directory / 'proposed-bank/route.json')})
        latest_meta = {k:v for k,v in latest.items() if k not in {'manifest_raw','route_raw'}} if latest else None
        if latest_meta != record.get('bank_reuse'):
            # Reconcile freshly cached or completed single-question updates smoothly
            # rather than failing the whole preparation with preview_stale.
            reconciled_reuse = latest_meta
    recorded = False
    if reconciled_reuse:
        original = _owner_prepare(config, 'frozen_snapshot', {'subject_key': binding['subject_key'],
            'decision_id': route['decision_id']}, iqs_release_root=expected['iqs_release_root'])
        if isinstance(original, dict) and original.get('decision_id') == route['decision_id']:
            try:
                original_snapshot = _snapshot_bytes(original)
                expected_hash = (
                    reconciled_reuse.get('manifest_raw_sha256')
                    if isinstance(reconciled_reuse, dict) and isinstance(reconciled_reuse.get('manifest_raw_sha256'), str)
                    else original_snapshot.get('manifest_raw_sha256')
                )
                _equivalent_frozen_bank(manifest, route, original_snapshot, binding, expected_hash)
                recorded = True
            except DashboardPrepareError as error:
                _LOGGER.warning(
                    "Frozen snapshot for decision %s did not match current bank (%s); recording current bank",
                    route['decision_id'], error.code,
                )
        else:
            _LOGGER.warning(
                "Frozen snapshot for decision %s unavailable or changed; recording current bank",
                route['decision_id'],
            )
    if not recorded:
        _route_command(config, 'record', binding['subject_key'], ['--route', str(frozen_dir / 'route.json'),
            '--manifest', str(frozen_dir / 'manifest.json'), '--expected-decision-id', route['decision_id']],
            release_root=expected['iqs_release_root'])
    if "current_anchor_decision_id" in payload:
        prior = payload["current_anchor_decision_id"]
    else:
        prior = (native.get('anchor') or {}).get('decision_id')
    _route_command(config, 'activate', binding['subject_key'], ['--expected-decision-id', route['decision_id'],
        '--now-utc', _now(), *(['--expected-current-decision-id', prior] if prior else ['--expect-no-current'])],
        release_root=expected['iqs_release_root'])
    # Identified transport, metadata and exact original identity bytes are
    # generated from the frozen release, never manually assembled answers.
    run_id = "dashboard-" + record["preview_id"][8:]
    selected_listing = native.get("selected_listing")
    listing_bindings = (
        {selected_listing["security_id"]: native["listing_binding"]}
        if isinstance(selected_listing, dict) and selected_listing.get("security_id") and native.get("listing_binding") is not None
        else {}
    )
    authority_manifest = manifest
    if not listing_bindings and any(q.get("scope") == "security" for q in manifest.get("questions", [])):
        authority_manifest = {
            **manifest,
            "questions": [q for q in manifest["questions"] if q.get("scope") != "security"],
        }
    authority = _require_schema_dep(c06_authority, "iqs_scan.workbench.c06_authority").create_authority(authority_manifest,
        manifest_file_sha256=hashlib.sha256((frozen_dir / "manifest.json").read_bytes()).hexdigest(),
        identity_snapshot_sha256=hashlib.sha256((frozen_dir / "identity.json").read_bytes()).hexdigest(),
        run_context={"run_id": run_id, "scan_id": run_id + "-scan", "inputset_id": run_id + "-input", "task_mode": "primary", "comparison_group_id": None},
        contract_versions={"identity_schema": "2.1.0", "answer_schema": "1.0.0", "observation_schema": "1.2.0", "question_catalog": manifest["template_version"], "model_policy_schema": "2.0.0"},
        producer=options["producer"], subject_binding=binding,
        listing_bindings=listing_bindings,
        root=Path(expected["iqs_release_root"]), observation_schema_version="1.2.0")
    grouped = {}
    for question in manifest["questions"]:
        if question["id"] not in record['execution_question_ids']:
            continue
        ref = authority["observation_context"]["questions"][question["id"]]["subject_binding"]["subject_ref"]
        grouped.setdefault(_sha(ref), {"ref": ref, "questions": []})["questions"].append(question)
    executions, cached_scopes, scope_records = [], [], []
    locations = _native_cli(config, 'qa', 'src.utils.quick_scan_refresh_admission_cli',
        ['--config', options['admission_config'], '--input-locations'],
        input_value=[group['ref'] for group in grouped.values()])['locations']
    if not isinstance(locations, list) or len(locations) != len(grouped):
        raise DashboardPrepareError('native_response_invalid', 'Original admission did not return every input location', 502)
    question_config = _require_schema_dep(create_question_config, "iqs_scan.questions.api.create_question_config")(manifest, root=Path(expected['iqs_release_root']))
    for index, (group, target) in enumerate(zip(grouped.values(), locations, strict=True), 1):
        subject_ref = group["ref"]
        owner_config = {"protocol": "stockqa.owner_refresh_config/1.0.0", **expected, "subject_key": binding["subject_key"],
                        "scope": "entity", "scope_id": record["bank"]["entity_id"], "ttl_hours": policy["ttl_hours"], "runs_dir": str(directory / "owner-transport")}
        Path(owner_config["runs_dir"]).mkdir(parents=True, exist_ok=True)
        _new_raw(target['manifest'], (frozen_dir / 'manifest.json').read_bytes())
        _new_raw(target['identity_snapshot'], (frozen_dir / 'identity.json').read_bytes())
        _new(target['c06_authority'], authority)
        _new(target['owner_config'], owner_config)
        _new(target['questions'], question_config)
        scope_dir = directory / ("scope-" + str(index) + "-" + subject_ref["scope"])
        scope_dir.mkdir(parents=True, exist_ok=True)
        item = _prepare_scope(config, scope_dir, record, group["questions"], target, subject_ref, policy,
                              run_id + "-" + str(index))
        scope_records.append((scope_dir,item))
        if item.get('status') == 'cached':
            cached_scopes.append(item)
        else:
            executions.append(item)
            if item.get('cached_scope'):
                cached_scopes.append(item['cached_scope'])
    expected_scopes=[{'scope':item['subject_ref']['scope'],'scope_id':item['subject_ref']['scope_id']} for item in executions]
    for item in executions:item['execution_bundle']['expected_scope_bindings']=copy.deepcopy(expected_scopes)
    for scope_dir,item in scope_records:_new(scope_dir/'prepared-scope.json',item)
    first = executions[0] if executions else None
    result = {"protocol": PROTOCOL, "status": "prepared" if executions else 'cached', "execution_bundles": executions,
              'cached_scopes':cached_scopes,'cached_question_count':sum(item['question_count'] for item in cached_scopes),
              **({'cache_clock':'successful_scan'} if policy.get('cache_clock')=='successful_scan' else {}),
              'pending_question_count':sum(item['question_count'] for item in executions),
              "question_count_total": len(record['execution_question_ids']),
              "recovery_subset": recovery, "execution_question_ids": record["execution_question_ids"],
              "execution_question_count": record["execution_question_count"], "full_bank_question_count": record["bank"]["question_count"],
              "API_requests": 0, "dispatch_started": False, "financial_accuracy_proven": False,
              "owner_state_changed": bool(executions), "meaning": "Selected questions use original observations or registered native work"}
    if first is not None:
        result.update(bundle_id=first['bundle_id'],bundle=first['execution_bundle'],execution_bundle=first['execution_bundle'],
            admission=first['admission'])

    # The child publishes before writing stdout. Lost HTTP/process responses can
    # reconcile this exact result without repeating any original owner writes.
    _new(directory / "applied.json", result)
    return result


def _prepare_scope(config, directory, record, selected_questions, target, subject_ref, policy, run_id):
    options = config["prepare"]
    dialect = policy["protocol"].split("/")[-1]
    targets = _ordered_route_targets(policy)
    selected_ids = [row["id"] for row in selected_questions]
    request = {"question_ids": selected_ids, "provider": policy["provider"]}
    if targets is not None:
        request["ordered_route_targets"] = targets
    if policy.get("cache_clock") is not None:
        request["cache_clock"] = policy["cache_clock"]
    recovery = record.get("recovery_subset")
    if recovery:
        request["work_decision_refs"] = [
            {key: row[key] for key in ("work_item_id", "decision_id")} for row in recovery["items"]
            if row["question_id"] in selected_ids
        ]
    registration_path = directory / "registration-request.json"
    _new(registration_path, request)
    admitted = _native_cli(config, "qa", "src.utils.quick_scan_refresh_admission_cli", [
        "--config", options["admission_config"], "--question-manifest", target["manifest"],
        "--native-work-selection", str(registration_path),
    ])
    _new(directory / "admission.json", admitted)
    work, references = _registered_members(admitted, selected_ids, subject_ref)
    cached_scope = {"subject_ref": subject_ref, "question_count": len(references), "items": references}
    if references and policy.get("cache_clock") == "successful_scan":
        cached_scope["cache_clock"] = "successful_scan"
    if not work:
        return {"status": "cached", **cached_scope}
    runtime_selection = directory / "native-work-selection.json"
    selection_bytes = _bytes({"question_ids": list(work), "work_item_ids": list(work.values())}) + b"\n"
    _new_raw(runtime_selection, selection_bytes)
    inspect = {"entity_id": record["bank"]["entity_id"], "question_ids": list(work),
               "scope_bindings": {qid: {"scope": subject_ref["scope"], "scope_id": subject_ref["scope_id"]} for qid in work},
               "policy_id": policy["qa"]["policy_id"], "route_id": policy["qa"]["route_id"], "provider_config_ref": policy["qa"]["provider_config_ref"], "model": policy["model"]}
    if targets is not None:
        inspect["ordered_route_targets"] = targets
    if recovery:
        inspect.update(cohort_id=run_id, work_decision_refs=request["work_decision_refs"])
    _new(directory / "inspection-request.json", inspect)
    bundle = {"entity_id": record["bank"]["entity_id"], "company": record["bank"]["company"],
              "company_preparation_id": record["preview_id"], "scope": subject_ref["scope"],
              "scope_id": subject_ref["scope_id"], "security_id": subject_ref["security_id"],
              "native_work_selection": str(runtime_selection),
              "native_work_selection_sha256": hashlib.sha256(selection_bytes).hexdigest(),
              **{key: target[key] for key in ('questions', 'manifest', 'identity_snapshot', 'c06_authority', 'owner_config')},
              "admission_config": options["admission_config"], "inspection_request": str(directory / "inspection-request.json"), "inspection_schema_version": dialect}
    if recovery:
        bundle.update(recovery_subset=copy.deepcopy(recovery))
    bundle.update(execution_question_ids=list(work), execution_question_count=len(work))
    if options.get("search_policy"):
        bundle["search_policy"] = options["search_policy"]
    if 'work_lease_seconds' in options:
        bundle['work_lease_seconds'] = options['work_lease_seconds']
    if subject_ref["scope"] == "security":
        bundle["security_scope_id"] = subject_ref["security_id"]
    return {"bundle_id": run_id, "execution_bundle": bundle, "subject_ref": subject_ref,
            "question_count": len(work), "admission": admitted,
            **({"cached_scope": cached_scope} if references else {})}


def _registered_members(admitted, selected_ids, subject_ref):
    """Project the exact owner selection, separating new work from observation reuse."""
    registration = admitted.get("registration")
    if (admitted.get("protocol") != "stockqa.refresh_admission/1.0.0"
            or admitted.get("status") != "accepted" or admitted.get("registered_with_executor") is not True
            or type(admitted.get("API_requests")) is not int or admitted["API_requests"] != 0
            or admitted.get("dispatch_started") is not False or not isinstance(registration, dict)
            or not isinstance(registration.get("items"), list)):
        raise DashboardPrepareError("native_admission_not_registered", "Original executor did not register selected work", 502)
    rows = registration["items"]
    if (any(not isinstance(row, dict) or row.get("subject_ref") != subject_ref
            or row.get("question_id") not in selected_ids for row in rows)
            or len(rows) != len(selected_ids) or {row["question_id"] for row in rows} != set(selected_ids)):
        raise DashboardPrepareError("native_registration_scope_mismatch", "Original registration does not match selected questions", 502)
    by_question = {row["question_id"]: row for row in rows}
    work, references = {}, []
    for question_id in selected_ids:
        member = by_question[question_id]
        work_id, reference = member.get("work_item_id"), member.get("reference")
        if isinstance(work_id, str) and work_id and reference is None and work_id not in work.values():
            work[question_id] = work_id
        elif (work_id is None and isinstance(reference, dict)
              and isinstance(reference.get("observation_id"), str) and reference["observation_id"]
              and isinstance(reference.get("payload_sha256"), str) and reference["payload_sha256"]):
            references.append({"question_id": question_id, "observation_id": reference["observation_id"],
                               "payload_sha256": reference["payload_sha256"]})
        else:
            raise DashboardPrepareError("native_registration_member_invalid", "Original work or observation reference is missing", 502)
    return work, references

def worker_main():
    if sys.argv[1:] != ["--worker"]:
        record_operation_failure(None, "prepare.worker.arguments", code="invalid_arguments", refusal=True)
        return 2
    def offline(event, args):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            raise RuntimeError("preparation_network_forbidden")
    sys.addaudithook(offline)
    with own_child_operation_scope() as recoverable:
        return _worker_reply(recoverable)


def _worker_reply(recoverable):
    config = None
    try:
        raw = sys.stdin.buffer.read() if MAX_BYTES is None else sys.stdin.buffer.read(MAX_BYTES + 1)
        if MAX_BYTES is not None and len(raw) > MAX_BYTES:
            raise DashboardPrepareError("request_too_large", "Preparation request exceeds its limit")
        request = decode_owner_json(raw.decode("utf-8"))
        config = request["config"]
        if request["operation"] == "snapshot":
            result = _snapshot(config, request["payload"])
        elif request["operation"] == "bank_reuse":
            result = _reusable_bank(config, request["payload"])
        elif request['operation']=='cache_preview':
            result = _cache_preview(config,request['payload'])
        elif request["operation"] == "apply":
            result = _apply(config, request["payload"])
        else:
            raise DashboardPrepareError('operation_invalid','Unknown preparation worker operation')
        print(json.dumps({"ok": True, "data": result}, ensure_ascii=False, allow_nan=False))
        return 0
    except Exception as error:
        code = getattr(error, "code", getattr(error, "error_code", "native_preparation_rejected"))
        details = {"exception_type": type(error).__name__, **(error.details if isinstance(error, DashboardPrepareError) else {})}
        if recoverable and isinstance(config, dict) and config.get("state_root") and "failure_diagnostic" not in details:
            details["failure_diagnostic"] = record_operation_failure(
                error, "prepare.worker", directory=config["state_root"], code=code,
                refusal=isinstance(error, DashboardPrepareError) and 400 <= error.status < 500,
            )
        elif config is None:
            record_operation_failure(error, "prepare.worker.request", code=code, refusal=True)
        if re.fullmatch(r"[A-Za-z0-9_.-]{1,160}", str(error)):
            details["native_reason"] = str(error)
        request_value = locals().get("request")
        if isinstance(request_value, dict) and request_value.get("operation") == "apply":
            directory = request_value.get("payload", {}).get("directory")
            if isinstance(directory, str):
                details["completed_phases"] = _phase_artifacts(directory)
        print(json.dumps({"ok": False, "error": {"code": code, "message": str(error) if isinstance(error, DashboardPrepareError) else "Original preparation rejected its input", "status": getattr(error, "status", 409),
             "details": details}}))
        return 2
