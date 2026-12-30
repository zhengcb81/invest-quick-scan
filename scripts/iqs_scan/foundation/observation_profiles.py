"""Named execution-envelope extensions anchored to unchanged released resources.

This selects a schema; it does not attest vendor execution or answer accuracy.
Authority and downstream pre-send/receipt verification remain independent.
"""
from __future__ import annotations

import copy
import hashlib
import json
import stat

from jsonschema import Draft202012Validator

from iqs_scan import REPO_ROOT

from .json_io import loads_strict_json

ROOT=REPO_ROOT
API_PROTOCOL="iqs.observation-profile-api/1.0.0"
PUBLIC_API_EXPORTS=frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "schema_for", "profile_descriptor",
    "validate_profile_descriptor",
})
VENDOR_HTTP_IDENTITY='vendor-http-identity-v1'
SUPPORTED_VERSIONS=frozenset({'1.0.0','1.1.0','1.2.0'})
_BASE_RESOURCES=frozenset({'schemas/observation.schema.json','schemas/answer-content.schema.json','questions/metric-registry.json'})
_PROFILE_CACHE_FILES=(
    'schemas/observation-execution-profiles.json',
    'schemas/observation-v1.2.schema.json',
    'schemas/observation.schema.json',
    'schemas/answer-content.schema.json',
    'questions/metric-registry.json',
)
_SCHEMA_CACHE: dict[tuple, dict] = {}
_DESCRIPTOR_CACHE: dict[tuple, dict] = {}
def _canonical_sha(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()
_MAX_PROFILE_RESOURCE_BYTES = 16 * 1024 * 1024


def _stat_checked(relative):
    p=ROOT/relative
    for component in (p,*p.parents):
        if component==ROOT.parent:break
        s=component.lstat()
        if component.is_symlink() or getattr(s,'st_file_attributes',0)&0x400:raise ValueError('execution_profile_path_redirected')
    s=p.stat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or s.st_size>_MAX_PROFILE_RESOURCE_BYTES:raise ValueError('execution_profile_resource_invalid')
    return p, (s.st_mtime_ns, s.st_size, s.st_ino, s.st_nlink)


def _profile_cache_key(version):
    root_str = str(ROOT)
    sigs = tuple(_stat_checked(rel)[1] for rel in _PROFILE_CACHE_FILES)
    return (version, root_str, sigs)


def _read(relative):
    p, _ = _stat_checked(relative)
    with p.open('rb') as f:raw=f.read(_MAX_PROFILE_RESOURCE_BYTES+1)
    if len(raw)>_MAX_PROFILE_RESOURCE_BYTES:raise ValueError('execution_profile_resource_too_large')
    return loads_strict_json(
        raw.decode('utf-8'),
        duplicate_error='execution_profile_duplicate_json_key',
        nonfinite_error='execution_profile_nonfinite_json',
    )
def schema_for(version, resources=None):
    """Select a profile using archived resources, or this deployment's resources."""
    if not isinstance(version,str) or version not in SUPPORTED_VERSIONS:raise ValueError('unsupported_observation_execution_profile')
    cache_key = None
    if resources is None:
        if version == '1.2.0':
            cache_key = _profile_cache_key(version)
            cached = _SCHEMA_CACHE.get(cache_key)
            if cached is not None:
                return copy.deepcopy(cached)
        resources = {path: _read(path) for path in _BASE_RESOURCES}
    if version in ('1.0.0','1.1.0'):return copy.deepcopy(resources['schemas/observation.schema.json'])
    catalog=_read('schemas/observation-execution-profiles.json')
    if not isinstance(catalog,dict) or set(catalog)!={'protocol','profiles'} or catalog['protocol']!='iqs.observation_execution_profiles/1.0.0':raise ValueError('execution_profile_registry_invalid')
    profiles=catalog['profiles']
    if not isinstance(profiles,dict) or set(profiles)!={VENDOR_HTTP_IDENTITY}:raise ValueError('execution_profile_registry_invalid')
    row=profiles[VENDOR_HTTP_IDENTITY]
    if not isinstance(row,dict) or set(row)!={'observation_schema_version','schema_path','schema_sha256','base_resource_sha256'} or row['observation_schema_version']!='1.2.0' or row['schema_path']!='schemas/observation-v1.2.schema.json':raise ValueError('execution_profile_registration_invalid')
    base=row['base_resource_sha256']
    if not isinstance(base,dict) or set(base)!=_BASE_RESOURCES:raise ValueError('execution_profile_base_registration_invalid')
    for path,digest in base.items():
        if path not in resources:
            raise ValueError("execution_profile_archived_base_mismatch")
        if path == "schemas/answer-content.schema.json":
            # Text-length preferences/additive answer fields do not change the
            # vendor execution identity profile. Keep the archived digest as
            # provenance; validate original answer semantics at the answer seam.
            Draft202012Validator.check_schema(resources[path])
            continue
        if path == "questions/metric-registry.json":
            # An unrelated metric is an additive data resource, not a new
            # execution identity profile. Its original digest stays provenance;
            # known metric units are checked where the actual answer is read.
            registry = resources[path]
            metrics = registry.get("metrics") if isinstance(registry, dict) else None
            if not isinstance(metrics, dict) or any(
                not isinstance(metric_id, str) or not metric_id
                or not isinstance(metric, dict)
                or not isinstance(metric.get("unit"), str) or not metric["unit"]
                for metric_id, metric in metrics.items()
            ):
                raise ValueError("execution_profile_metric_registry_invalid")
            continue
        if _canonical_sha(resources[path]) != digest:
            raise ValueError("execution_profile_archived_base_mismatch")
    schema=_read(row['schema_path'])
    if _canonical_sha(schema)!=row['schema_sha256']:raise ValueError('execution_profile_schema_hash_mismatch')
    if schema['properties']['schema_version']!={'const':'1.2.0'}:raise ValueError('execution_profile_schema_version_mismatch')
    Draft202012Validator.check_schema(schema)
    if cache_key is not None:
        _SCHEMA_CACHE[cache_key] = copy.deepcopy(schema)
    return copy.deepcopy(schema)


def profile_descriptor(resources=None):
    """Actual registered descriptor, never fields trusted from a request."""
    if resources is None:
        cache_key = _profile_cache_key('1.2.0')
        cached = _DESCRIPTOR_CACHE.get(cache_key)
        if cached is not None:
            return copy.deepcopy(cached)
        schema = schema_for('1.2.0')
        descriptor = dict(profile_id=VENDOR_HTTP_IDENTITY, observation_schema_version='1.2.0',
                          observation_schema_sha256=_canonical_sha(schema))
        _DESCRIPTOR_CACHE[cache_key] = copy.deepcopy(descriptor)
        return descriptor
    schema = schema_for('1.2.0', resources)
    return dict(profile_id=VENDOR_HTTP_IDENTITY, observation_schema_version='1.2.0',
                observation_schema_sha256=_canonical_sha(schema))


def validate_profile_descriptor(value):
    expected=profile_descriptor()
    if value != expected:raise ValueError('subject_dispatch_execution_profile_invalid')
    return copy.deepcopy(expected)
