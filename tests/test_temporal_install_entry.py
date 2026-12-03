"""P3-06A: clean-install entry for the offline temporal rules.

Card s6-p3-06-offline-temporal. The old publish entry is the scripts-dir
sys.path bypass (guarded by test_legacy_freshness_owner_port); the new entry is
the PEP 621 wheel built from pyproject.toml and installed offline into a clean
venv. This file fixes positive/negative specimens over the real foundation.api
time fields, statuses, as_of/valid_until semantics and the dashboard time
shadow, drives the sealed C04 golden cases through the formal CLI on BOTH
publish entries (byte-identical output and exit codes), runs the actual assess
path in a hermetic installed interpreter that refuses neighbor-repo modules
(the GREEN counterpart of the recorded RED receipt), and proves a missing
packaged resource fails with the same named cause on both entries.

All specimens are synthetic; nothing reads stock, downloads, or pays.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.foundation.work_contract import API_PROTOCOL as WORK_CONTRACT_PROTOCOL
from iqs_scan.foundation.work_contract import freshness_status, parse_utc, ttl_valid_until
from iqs_scan.workbench.iqs_temporal_vendor import (
    TimeSemanticsError,
    assess_reuse,
    load_observation_clock_policies,
    resolve_policy,
)

C04 = json.loads((ROOT / "tests/fixtures/legacy_c04_values.json").read_text(encoding="utf-8"))
CATALOG, BINDINGS = load_observation_clock_policies()

WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PASS_ENV = (
    "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
)
LEGACY = "legacy-min-ttl/1.0.0"
CANDIDATE = "semantic-clocks/0.1.0-candidate"
LEGACY_REASON = {
    "fresh": "fresh_and_compatible",
    "stale": "ttl_expired",
    "event_invalidated": "event_invalidated",
    "missing_date": "information_date_missing",
}


def run(args, *, cwd, timeout=120, stdin_document=None):
    """Windowless subprocess with the repo's sanitised environment filter."""
    environment = {key: value for key, value in os.environ.items() if key.upper() in _PASS_ENV}
    environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
                       PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    return subprocess.run(
        [str(part) for part in args], cwd=str(cwd), env=environment,
        input=stdin_document,  # implies stdin=PIPE; DEVNULL keeps the channel closed otherwise
        stdin=subprocess.DEVNULL if stdin_document is None else None,
        capture_output=True,
        creationflags=CREATE_NO_WINDOW, timeout=timeout, check=False,
    )


def stderr_of(result):
    return result.stderr.decode("utf-8", errors="replace")


OLD_ENTRY_PROGRAM = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from iqs_scan.workbench.iqs_temporal_vendor.cli import main; "
    "raise SystemExit(main(sys.argv[2:]))"
)

# The hermetic GREEN probe: the exact assess path plus one dashboard-shadow
# projection, from the installed wheel with no repo path on sys.path.
GREEN_PROGRAM = """
import hashlib, json, sys
from pathlib import Path
assert sys.flags.isolated, "probe requires -I"
repo_scripts = Path(sys.argv[1]).resolve()
assert not any(entry and Path(entry).resolve() == repo_scripts for entry in sys.path), "repo scripts on sys.path"
from importlib.util import find_spec
banned = [name for name in ("stockwiki", "stockqa", "company_agent", "agent_runtime") if find_spec(name) is not None]
assert not banned, f"neighbor modules importable: {banned}"
from iqs_scan.foundation.api import API_PROTOCOL, WORK_CONTRACT_PROTOCOL, freshness_status, ttl_valid_until
from iqs_scan.workbench.iqs_temporal_vendor import (
    PROTOCOL, assess_reuse, load_observation_clock_policies, resolve_policy,
)
from iqs_scan.workbench.dashboard_temporal import PROTOCOL as SHADOW_PROTOCOL, VIEW_PROTOCOL, build_entity_view

catalog, bindings = load_observation_clock_policies()
assert catalog and bindings, "packaged resources unreadable"
policy, binding = catalog["IQS_01"], bindings["IQS_01"]
entity = "ENT_P3_06A_GREEN"
payload = {
    "observation_id": "OBS_P3_06A_GREEN", "entity_id": entity, "identity_revision": 1,
    "scope": "entity", "field_id": policy["field_id"], "question_id": "IQS_01",
    "question_version": "1.0.0", "question_semantic_sha256": "a" * 64,
    "question_definition_sha256": binding["definition_sha256"],
    "module_package_id": "synthetic-package", "module_release_id": binding["module_release_id"],
    "template_version": "1.0.0", "information_cutoff": "2026-11-01",
    "observed_at": "2026-11-01T09:00:00Z", "event_invalidated_at": None,
    "execution": {"provider": "synthetic", "model_resolved": "synthetic"},
    "answer": {"status": "scored", "information_as_of": "2026-11-01", "evidence": []},
}
context = {name: payload[name] for name in (
    "entity_id", "identity_revision", "scope", "question_id", "question_semantic_sha256",
    "question_definition_sha256", "question_version", "module_package_id",
    "module_release_id", "template_version")}
context.update(scope_id=entity, provider="synthetic", model="synthetic",
               minimum_check_level="unverified_model_output")
result = assess_reuse(payload, {**policy, "policy_selection": resolve_policy("legacy-min-ttl/1.0.0", ttl_hours=24)},
                      now_utc="2026-11-01T12:00:00Z", information_cutoff="2026-11-01", context=context)
legacy = result["legacy_equivalent"]
assert legacy["freshness_status"] == "fresh" and legacy["decision"] == "reuse_candidate", legacy
assert legacy["valid_until"] == "2026-11-02T00:00:00Z" and legacy["oracle"] == WORK_CONTRACT_PROTOCOL
assert ttl_valid_until("2026-11-01T09:00:00Z", 24) == "2026-11-02T09:00:00Z"
assert freshness_status({"information_as_of": "2026-11-01", "valid_until": "2026-11-02T00:00:00Z",
                         "event_invalidated_at": None}, "2026-11-01T12:00:00Z") == "fresh"


def sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False).encode()).hexdigest()


raw = {key: payload[key] for key in (
    "observation_id", "entity_id", "identity_revision", "field_id", "question_id", "scope",
    "observed_at", "information_cutoff")}
raw.update(payload=payload, payload_sha256=sha(payload))
row = {key: value for key, value in raw.items() if key not in ("payload", "entity_id")}
detail = {"entity": {"entity_id": entity}, "groups": [{"fields": [row]}]}
view = build_entity_view(detail, lambda oid: raw, entity_id=entity, now_utc="2026-11-01T12:00:00Z")
record = view["temporal_shadow"]["records"][0]
assert view["protocol"] == VIEW_PROTOCOL
assert view["temporal_shadow"]["protocol"] == SHADOW_PROTOCOL
assert record["decision"] == "not_assessable" and record["reuse_authorized"] is False
assert record["current_context_verified"] is False
shadow = record["clock_only_assessment"]
assert shadow["reuse_authorized"] is False and shadow["actual_source_dates"]["verified_at"] is None
banned_loaded = [name for name in sys.modules
                 if name.split(".")[0] in {"stockwiki", "stockqa", "company_agent", "agent_runtime"}]
assert not banned_loaded, f"neighbor modules loaded: {banned_loaded}"
print(json.dumps({"probe": "p3-06a-green", "protocol": PROTOCOL, "decision": result["decision"]}))
"""


def _copy_wheel_source(source: Path, destination: Path) -> None:
    """Copy the distribution manifest and the canonical package into an empty source root."""
    shutil.copy2(source / "pyproject.toml", destination / "pyproject.toml")
    shutil.copytree(source / "schemas", destination / "schemas",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(source / "scripts/iqs_scan", destination / "scripts/iqs_scan",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


def _checkout_state(checkout: Path, markers: dict[Path, bytes]) -> dict[Path, bytes]:
    return {path.relative_to(checkout): path.read_bytes() for relative in markers
            for path in (checkout / relative.parent).rglob("*") if path.is_file()}


@pytest.fixture(scope="session")
def clean_install(tmp_path_factory):
    """Build and install the real package in owned scratch, preserving the input checkout."""
    owned = tmp_path_factory.mktemp("iqs-wheel")
    with TemporaryDirectory(prefix="checkout-", dir=owned) as input_dir:
        checkout = Path(input_dir)
        _copy_wheel_source(ROOT, checkout)
        markers = {
            Path("build/existing-build.txt"): b"retained native build",
            Path("dist/existing-dist.txt"): b"retained wheel inventory",
            Path("scripts/iqs_scan.egg-info/existing-install.txt"): b"retained install state",
        }
        for relative, content in markers.items():
            path = checkout / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

        try:
            with TemporaryDirectory(prefix="install-", dir=owned) as install_dir:
                scratch = Path(install_dir)
                source = scratch / "source"
                source.mkdir()
                _copy_wheel_source(checkout, source)
                dist = scratch / "dist"
                dist.mkdir()
                build = run(
                    [sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps",
                     "--no-build-isolation", "--wheel-dir", dist, source],
                    cwd=scratch, timeout=240,
                )
                assert build.returncode == 0, stderr_of(build)[-2000:]
                wheels = list(dist.glob("iqs_scan-*.whl"))
                assert len(wheels) == 1, f"expected one wheel, got {wheels}"
                venv = scratch / "venv"
                create = run([sys.executable, "-m", "venv", venv], cwd=scratch, timeout=180)
                assert create.returncode == 0, stderr_of(create)[-2000:]
                bin_dir = venv / ("Scripts" if WINDOWS else "bin")
                venv_python = bin_dir / ("python.exe" if WINDOWS else "python")
                install = run([venv_python, "-m", "pip", "install", "--no-index", "--no-deps",
                               "--quiet", wheels[0]], cwd=scratch, timeout=180)
                assert install.returncode == 0, stderr_of(install)[-2000:]
                console = bin_dir / ("iqs-temporal-assess.exe" if WINDOWS else "iqs-temporal-assess")
                assert console.is_file(), f"console script missing: {console}"
                installed = run([venv_python, "-c", "import iqs_scan; print(iqs_scan.__file__)"],
                                cwd=scratch)
                assert installed.returncode == 0 and "site-packages" in installed.stdout.decode(
                    "utf-8", "replace"
                ), f"wheel not importable from the clean venv: {stderr_of(installed)[-500:]}"
                yield {"scratch": scratch, "venv_python": venv_python, "console": console,
                       "checkout": checkout, "markers": markers}
        finally:
            assert _checkout_state(checkout, markers) == markers


def observation(question_id="IQS_01", *, cutoff="2026-11-01", **overrides):
    entry, binding = CATALOG[question_id], BINDINGS[question_id]
    answer = {"status": "scored", "information_as_of": "2026-11-01", "evidence": []}
    answer.update(overrides.pop("answer", {}))
    obs = {
        "observation_id": "OBS_P3_06A", "entity_id": "ENT_P3_06A", "identity_revision": 1,
        "scope": "entity", "field_id": entry["field_id"], "question_id": question_id,
        "question_version": "1.0.0", "question_semantic_sha256": "a" * 64,
        "question_definition_sha256": binding["definition_sha256"],
        "module_package_id": "synthetic-package", "module_release_id": binding["module_release_id"],
        "template_version": "1.0.0", "information_cutoff": cutoff,
        "observed_at": "2026-11-01T09:00:00Z", "event_invalidated_at": None,
        "execution": {"provider": "synthetic", "model_resolved": "synthetic"},
        "answer": answer,
    }
    obs.update(overrides)
    return obs


def context_for(obs):
    ctx = {name: obs[name] for name in (
        "entity_id", "identity_revision", "scope", "question_id", "question_semantic_sha256",
        "question_definition_sha256", "question_version", "module_package_id",
        "module_release_id", "template_version")}
    scope_key = {"security": "security_id", "segment": "segment_id"}.get(obs["scope"], "entity_id")
    ctx.update(scope_id=obs[scope_key], provider=obs["execution"]["provider"],
               model=obs["execution"]["model_resolved"], minimum_check_level="unverified_model_output")
    return ctx


def assess(obs, *, family=LEGACY, ttl=24, now="2026-11-01T12:00:00Z"):
    selection = resolve_policy(family, ttl_hours=ttl)
    return assess_reuse(
        obs, {**CATALOG[obs["question_id"]], "policy_selection": selection},
        now_utc=now, information_cutoff=obs["information_cutoff"], context=context_for(obs),
    )


SATISFYING_EVIDENCE = [{"url": "https://example.invalid/source", "published_at": "2026-10-30"}]


class TestFoundationTimeContract:
    """Real foundation.api time fields, offsets, expiry boundary and states."""

    def test_ttl_valid_until_appends_whole_hours_and_normalises_to_z(self):
        assert ttl_valid_until("2026-11-01T10:00:00Z", 24) == "2026-11-02T10:00:00Z"
        assert ttl_valid_until("2026-10-30T10:00:00+00:00", 8) == "2026-10-30T18:00:00Z"
        with pytest.raises(ValueError):
            ttl_valid_until("2026-11-01T10:00:00Z", 0)

    def test_freshness_states_cover_missing_event_and_strict_expiry(self):
        meta = {"information_as_of": "2026-11-01", "valid_until": "2026-11-02T00:00:00Z",
                "event_invalidated_at": None}
        assert freshness_status(meta, "2026-11-01T23:59:59Z") == "fresh"
        assert freshness_status(meta, "2026-11-02T00:00:00Z") == "stale"
        assert freshness_status({**meta, "event_invalidated_at": "2026-10-31T00:00:00Z"},
                                "2026-11-01T12:00:00Z") == "event_invalidated"
        assert freshness_status({"information_as_of": None, "valid_until": None},
                                "2026-11-01T12:00:00Z") == "missing_date"

    def test_future_information_and_non_utc_clocks_are_named_refusals(self):
        meta = {"information_as_of": "2026-11-02T00:00:00Z", "valid_until": "2026-11-02T00:00:00Z",
                "event_invalidated_at": None}
        with pytest.raises(ValueError, match="future"):
            freshness_status(meta, "2026-11-01T12:00:00Z")
        assert parse_utc("2026-11-01T10:00:00Z") == parse_utc("2026-11-01T10:00:00+00:00")
        for invalid in ("2026-11-01T10:00:00+01:00", "2026-11-01T10:00:00", "not-a-date"):
            with pytest.raises(ValueError):
                parse_utc(invalid)

    def test_work_contract_protocol_is_the_oracle_constant(self):
        assert WORK_CONTRACT_PROTOCOL == "iqs.work-contract-api/1.0.0"


class TestSpecimenMatrix:
    """Positive/negative reuse specimens through the real interpreter."""

    def test_fresh_within_ttl_reuses(self):
        result = assess(observation())
        assert result["decision"] == "reuse_candidate"
        assert result["reason_codes"] == ["fresh_and_compatible"]
        assert result["legacy_equivalent"]["freshness_status"] == "fresh"
        assert result["legacy_equivalent"]["valid_until"] == "2026-11-02T00:00:00Z"

    def test_expiry_boundary_is_strict_at_the_second(self):
        stale = assess(observation(), now="2026-11-02T00:00:00Z")
        assert stale["decision"] == "refresh_required"
        assert stale["reason_codes"] == ["ttl_expired"]
        fresh = assess(observation(), now="2026-11-01T23:59:59Z")
        assert fresh["decision"] == "reuse_candidate"

    def test_cross_month_older_information_leg_wins(self):
        result = assess(observation(observed_at="2026-11-01T05:00:00Z", answer={
            "status": "scored", "information_as_of": "2026-10-31", "evidence": SATISFYING_EVIDENCE,
        }), ttl=8, now="2026-11-01T12:00:00Z")
        assert result["legacy_equivalent"]["freshness_status"] == "stale"
        assert result["legacy_equivalent"]["valid_until"] == "2026-10-31T08:00:00Z"
        assert result["decision"] == "refresh_required" and "ttl_expired" in result["reason_codes"]

    def test_future_information_date_is_refused(self):
        with pytest.raises(TimeSemanticsError) as refusal:
            assess(observation(answer={
                "status": "scored", "information_as_of": "2026-11-02T10:00:00Z", "evidence": [],
            }))
        assert refusal.value.error_code == "information_date_in_future"

    def test_missing_information_date_is_never_invented_or_fresh(self):
        result = assess(observation(answer={"status": "scored", "information_as_of": None,
                                            "evidence": SATISFYING_EVIDENCE}))
        assert result["legacy_equivalent"]["freshness_status"] == "missing_date"
        assert result["legacy_equivalent"]["valid_until"] is None
        assert result["decision"] == "refresh_required"
        assert result["reason_codes"] == ["information_date_missing"]

    def test_event_invalidation_overrides_fresh_ttl_and_scheduled_stays_fresh(self):
        invalidated = assess(observation(event_invalidated_at="2026-10-31T00:00:00Z"))
        assert invalidated["reason_codes"] == ["event_invalidated"]
        scheduled = assess(observation(event_invalidated_at="2027-01-01T00:00:00Z"))
        assert scheduled["decision"] == "reuse_candidate"

    def test_historical_snapshot_is_respected_not_renewed(self):
        result = assess(observation(observed_at="2026-06-15T10:00:00Z", cutoff="2026-06-20",
                                    answer={"status": "scored", "information_as_of": "2026-06-15",
                                            "evidence": SATISFYING_EVIDENCE}),
                        now="2026-11-29T00:00:00Z")
        assert result["legacy_equivalent"]["freshness_status"] == "stale"
        assert result["legacy_equivalent"]["valid_until"] == "2026-06-16T00:00:00Z"
        assert "ttl_expired" in result["reason_codes"]

    def test_information_beyond_stored_cutoff_is_refused(self):
        with pytest.raises(TimeSemanticsError) as refusal:
            assess(observation(cutoff="2026-06-20", answer={
                "status": "scored", "information_as_of": "2026-06-25", "evidence": []}))
        assert refusal.value.error_code == "information_after_cutoff"

    @pytest.mark.parametrize("bad_clock", ["2026-11-01T10:00:00+01:00", "2026-11-01T10:00:00"])
    def test_only_utc_clocks_are_accepted(self, bad_clock):
        with pytest.raises(TimeSemanticsError) as refusal:
            assess(observation(observed_at=bad_clock))
        assert refusal.value.error_code == "timestamp_not_utc"

    def test_plus_zero_offset_form_is_accepted(self):
        result = assess(observation(observed_at="2026-11-01T09:00:00+00:00"))
        assert result["decision"] == "reuse_candidate"
        assert result["legacy_equivalent"]["valid_until"] == "2026-11-02T00:00:00Z"

    def test_candidate_reporting_period_is_undecided_and_conservative(self):
        result = assess(observation(question_id="IQS_02", answer={
            "status": "scored", "information_as_of": "2026-11-01", "period_end": "2026-09-30",
            "evidence": SATISFYING_EVIDENCE}), family=CANDIDATE)
        assert result["decision"] == "refresh_required"
        assert "reporting_period_clock_undecided" in result["reason_codes"]
        clocks = {entry["clock"]: entry for entry in result["clock_assessments"]}
        assert clocks["fact_valid_clock"]["status"] == "fresh"
        assert clocks["reporting_period_clock"]["status"] == "policy_undecided"

    def test_candidate_market_clock_stale_blocks_reuse(self):
        result = assess(observation(question_id="IQS_22", answer={
            "status": "scored", "information_as_of": "2026-10-30T00:00:00Z",
            "period_end": "2026-09-30", "evidence": SATISFYING_EVIDENCE}), family=CANDIDATE)
        assert result["decision"] == "refresh_required"
        assert "market_clock_stale" in result["reason_codes"]
        clocks = {entry["clock"]: entry for entry in result["clock_assessments"]}
        assert clocks["market_clock"]["status"] == "stale"

    def test_candidate_verification_without_receipt_stays_conservative(self):
        result = assess(observation(answer={
            "status": "scored", "information_as_of": "2026-11-01",
            "evidence": SATISFYING_EVIDENCE}), family=CANDIDATE)
        assert result["reason_codes"] == ["verification_missing"]
        assert result["decision"] == "refresh_required"
        assert result["actual_source_dates"]["verified_at"] is None

    def test_candidate_unknown_publication_is_never_assessable(self):
        result = assess(observation(answer={
            "status": "scored", "information_as_of": "2026-11-01",
            "evidence": [{"url": "https://example.invalid/x", "published_at": None}]}),
            family=CANDIDATE)
        assert result["decision"] == "not_assessable"
        assert "publication_unknown" in result["reason_codes"]

    @pytest.mark.parametrize("published", ["2026-11-03", "2026-11-02T23:00:00Z"])
    def test_candidate_publication_in_future_blocks_reuse(self, published):
        # A stored cutoff may legitimately sit ahead of the assessment clock;
        # evidence published after `now` but within that cutoff must still
        # refuse reuse (covers both the date-only and the datetime branch).
        result = assess(observation(cutoff="2026-11-05", answer={
            "status": "scored", "information_as_of": "2026-11-01",
            "evidence": [{"url": "https://example.invalid/x", "published_at": published}]}),
            family=CANDIDATE)
        assert result["decision"] == "refresh_required"
        assert "evidence_published_in_future" in result["reason_codes"]

    def test_candidate_publication_after_cutoff_blocks_reuse(self):
        result = assess(observation(cutoff="2026-10-31", observed_at="2026-10-31T13:00:00Z",
                                    answer={"status": "scored", "information_as_of": "2026-10-30",
                                            "evidence": [{"url": "https://example.invalid/x",
                                                          "published_at": "2026-11-01T00:30:00Z"}]}),
                        family=CANDIDATE, now="2026-11-01T12:00:00Z")
        assert result["decision"] == "refresh_required"
        assert "evidence_published_after_cutoff" in result["reason_codes"]

    def test_unknown_answer_status_requires_refresh_without_retry_claim(self):
        result = assess(observation(answer={"status": "insufficient_evidence",
                                            "information_as_of": "2026-11-01",
                                            "evidence": SATISFYING_EVIDENCE}))
        assert result["reason_codes"] == ["unknown_without_retry"]
        assert result["decision"] == "refresh_required"

    def test_security_scope_binds_its_own_scope_id(self):
        obs = observation(scope="security", security_id="SEC_P3_06A")
        result = assess(obs)
        assert result["decision"] == "reuse_candidate"
        assert not any(reason.endswith("_changed") for reason in result["reason_codes"])


def cli_args(obs_path, *, now="2026-11-01T12:00:00Z", family=LEGACY, ttl=None):
    args = ["--input", obs_path, "--now", now, "--policy-family", family]
    if ttl is not None:
        args += ["--ttl-hours", str(ttl)]
    return args


def run_old_entry(args, cwd, stdin_document=None):
    return run([sys.executable, "-I", "-S", "-B", "-c", OLD_ENTRY_PROGRAM,
                str(ROOT / "scripts"), *args], cwd=cwd, timeout=90,
               stdin_document=stdin_document)


class TestCleanInstallEntry:
    """Old publish entry vs the installed wheel: same bytes, same exits."""

    def test_wheel_build_preserves_existing_checkout_state(self, clean_install):
        checkout = clean_install["checkout"]
        assert _checkout_state(checkout, clean_install["markers"]) == clean_install["markers"]

    def test_sealed_c04_golden_cases_are_byte_identical_across_entries(
            self, clean_install, tmp_path):
        obs_path = tmp_path / "observation.json"
        for family in (LEGACY, CANDIDATE):
            for case in C04["cases"]:
                obs = observation(answer={
                    "status": "scored", "information_as_of": case["information_as_of"],
                    "evidence": [],
                }, observed_at=case["observed_at"], event_invalidated_at=case["event_invalidated_at"])
                obs_path.write_text(json.dumps(obs), encoding="utf-8")
                args = cli_args(obs_path, now=case["now"], family=family, ttl=case["ttl_hours"])
                old = run_old_entry(args, cwd=tmp_path)
                new = run([clean_install["console"], *args], cwd=tmp_path, timeout=90)
                assert old.returncode == new.returncode == 0, stderr_of(old) + stderr_of(new)
                assert old.stdout == new.stdout, f"entry drift on {family} case {case['name']}"
                payload = json.loads(old.stdout)
                expected = case["freshness_status"]
                valid_until = case["valid_until"]
                if family == CANDIDATE and case["ttl_hours"] != 24:
                    comparator = case["candidate_comparator"]
                    expected, valid_until = comparator["freshness_status"], comparator["valid_until"]
                legacy = payload["legacy_equivalent"]
                assert legacy["freshness_status"] == expected, case["name"]
                assert legacy["valid_until"] == valid_until, case["name"]
                assert legacy["decision"] == ("reuse_candidate" if expected == "fresh"
                                              else "refresh_required")
                assert legacy["reasons"] == [LEGACY_REASON[expected]], case["name"]

    def test_refusal_envelope_and_exit_codes_match_across_entries(
            self, clean_install, tmp_path):
        obs_path = tmp_path / "observation.json"
        obs_path.write_text(json.dumps(observation()), encoding="utf-8")
        reserved_path = tmp_path / "reserved.json"
        reserved_path.write_text(json.dumps({**observation(), "policy_selection": {}}),
                                 encoding="utf-8")
        cases = (
            (cli_args(obs_path, now="2026-11-01T12:00:00"), 2, "timestamp_not_utc"),
            (cli_args(reserved_path), 2, "policy_selection_reserved"),
        )
        for args, exit_code, code in cases:
            old = run_old_entry(args, cwd=tmp_path)
            new = run([clean_install["console"], *args], cwd=tmp_path, timeout=90)
            assert old.returncode == new.returncode == exit_code
            assert old.stdout == new.stdout
            envelope = json.loads(new.stdout)
            assert envelope["refused"] is True and envelope["error_code"] == code

    def test_default_stdin_channel_matches_across_entries(self, clean_install, tmp_path):
        document = json.dumps(observation()).encode("utf-8")
        args = cli_args("-", now="2026-11-01T12:00:00Z")
        old = run_old_entry(args, cwd=tmp_path, stdin_document=document)
        new = run([clean_install["console"], *args], cwd=tmp_path, timeout=90,
                  stdin_document=document)
        assert old.returncode == new.returncode == 0, stderr_of(old) + stderr_of(new)
        assert old.stdout == new.stdout
        assert json.loads(new.stdout)["decision"] == "reuse_candidate"

    def test_environment_failures_exit_1_with_discoverable_cause(
            self, clean_install, tmp_path):
        missing_input = cli_args(tmp_path / "definitely-absent.json")
        old = run_old_entry(missing_input, cwd=tmp_path)
        new = run([clean_install["console"], *missing_input], cwd=tmp_path, timeout=90)
        assert old.returncode == new.returncode == 1
        assert old.stdout == new.stdout == b""
        assert "FileNotFoundError" in stderr_of(new)

    def test_hermetic_installed_interpreter_runs_the_real_assess_path_green(
            self, clean_install, tmp_path):
        result = run([clean_install["venv_python"], "-I", "-B", "-c", GREEN_PROGRAM,
                      str(ROOT / "scripts")], cwd=tmp_path, timeout=180)
        assert result.returncode == 0, stderr_of(result)[-2000:]
        payload = json.loads(result.stdout.decode("utf-8"))
        assert payload["probe"] == "p3-06a-green" and payload["decision"] == "reuse_candidate"

    def test_missing_packaged_resource_fails_with_the_same_named_cause(
            self, clean_install, tmp_path):
        locate = run([clean_install["venv_python"], "-c",
                      "import iqs_scan.workbench.iqs_temporal_vendor as m; print(m.__file__)"],
                     cwd=clean_install["scratch"])
        assert locate.returncode == 0
        vendor_dir = Path(locate.stdout.decode().strip()).parent
        catalog = vendor_dir / "time-policy-catalog.json"
        original = catalog.read_bytes()
        obs_path = tmp_path / "observation.json"
        obs_path.write_text(json.dumps(observation()), encoding="utf-8")
        args = cli_args(obs_path)
        broken_tree = tmp_path / "scripts"
        shutil.copytree(ROOT / "scripts", broken_tree)
        (broken_tree / "iqs_scan/workbench/iqs_temporal_vendor/time-policy-catalog.json").unlink()
        try:
            catalog.unlink()
            new = run([clean_install["console"], *args], cwd=tmp_path, timeout=90)
            assert new.returncode == 1 and new.stdout == b""
            assert "FileNotFoundError" in stderr_of(new)
            assert "time-policy-catalog.json" in stderr_of(new)
        finally:
            catalog.write_bytes(original)
        # Old entry: same named cause from an equally broken real tree copy.
        old_broken = run([sys.executable, "-I", "-S", "-B", "-c", OLD_ENTRY_PROGRAM,
                          str(broken_tree), *args], cwd=tmp_path, timeout=90)
        assert old_broken.returncode == 1 and old_broken.stdout == b""
        assert "FileNotFoundError" in stderr_of(old_broken)
        assert "time-policy-catalog.json" in stderr_of(old_broken)

    def test_cli_refuses_unknown_question_and_reserved_selection_key(
            self, clean_install, tmp_path):
        unknown = tmp_path / "unknown-question.json"
        unknown.write_text(json.dumps({**observation(), "question_id": "IQS_999999"}),
                           encoding="utf-8")
        new = run([clean_install["console"], *cli_args(unknown)], cwd=tmp_path, timeout=90)
        assert new.returncode == 2
        envelope = json.loads(new.stdout)
        assert envelope["error_code"] == "time_policy_unavailable"
        reserved = tmp_path / "reserved.json"
        reserved.write_text(json.dumps({**observation(), "policy_selection": {}}), encoding="utf-8")
        new = run([clean_install["console"], *cli_args(reserved)], cwd=tmp_path, timeout=90)
        assert new.returncode == 2
        assert json.loads(new.stdout)["error_code"] == "policy_selection_reserved"


def test_clean_wheel_serves_offline_request_context_without_source_checkout(clean_install, tmp_path):
    program = """
import json, sys
from pathlib import Path
from iqs_scan.foundation.api import read_operation_failure
from iqs_scan.workbench.dashboard_service import DashboardService

root = Path(sys.argv[1])
service = DashboardService(root)
status, setup = service.dispatch("GET", "/api/product/setup")
assert status == 200 and setup["data"]["config"]["workspace_kind"] == "unconfigured"
assert not service.config_path.exists()
status, refused = service.dispatch("GET", "/api/product/results?limit=invalid")
assert status == 400 and refused["error"]["code"] == "invalid_query"
reference = refused["error"]["details"]["failure_diagnostic"]["details_ref"]
native = read_operation_failure(setup["data"]["config"]["state_root"], reference)
assert native["observation"]["step_id"] == "http.request"
assert any(cause["type"] == "ValueError" for cause in native["chain"])
print(json.dumps({"setup": 200, "refused": 400, "native": True}))
"""
    result = run([clean_install["venv_python"], "-I", "-B", "-c", program, tmp_path],
                 cwd=clean_install["scratch"])
    assert result.returncode == 0, stderr_of(result)
    assert json.loads(result.stdout) == {"setup": 200, "refused": 400, "native": True}


def test_clean_wheel_owns_exact_canonical_schema_bytes(clean_install):
    from iqs_scan.foundation._schema_resources import schema_resources

    source_paths = sorted(path.relative_to(ROOT / "schemas").as_posix()
                          for path in (ROOT / "schemas").rglob("*.json"))
    assert source_paths
    expected = {name: hashlib.sha256((ROOT / "schemas" / name).read_bytes()).hexdigest()
                for name in source_paths}
    assert {name: hashlib.sha256(schema_resources().joinpath(*name.split("/")).read_bytes()).hexdigest()
            for name in source_paths} == expected

    program = """
import hashlib
from importlib.metadata import distribution
import json
import sys

from iqs_scan.foundation._schema_resources import schema_resources


def schema_digests(root, prefix=""):
    result = {}
    for child in root.iterdir():
        name = prefix + child.name
        if child.is_dir():
            result.update(schema_digests(child, name + "/"))
        elif child.name.endswith(".json"):
            result[name] = hashlib.sha256(child.read_bytes()).hexdigest()
    return result


assert sys.flags.isolated
installed = distribution("iqs-scan")
assert "workbench" in installed.metadata.get_all("Provides-Extra")
print(json.dumps(schema_digests(schema_resources())))
"""
    result = run([clean_install["venv_python"], "-I", "-B", "-c", program],
                 cwd=clean_install["scratch"])
    assert result.returncode == 0, stderr_of(result)
    assert json.loads(result.stdout) == expected


def test_installed_workbench_commands_are_discoverable_in_the_same_wheel(clean_install):
    bin_dir = clean_install["venv_python"].parent
    suffix = ".exe" if WINDOWS else ""
    names = {"iqs-workbench", "iqs-thin-scan", "iqs-snapshot", "iqs-query"}
    assert {name for name in names if (bin_dir / (name + suffix)).is_file()} == names


def _candidate_advisory_fixture():
    obs = observation(answer={"status": "scored", "evidence": SATISFYING_EVIDENCE})
    context = context_for(obs)
    context.update(routing_prior={"perimeter_sha256": "a" * 64},
                   routing_current={"perimeter_sha256": "a" * 64})
    policy = {**CATALOG[obs["question_id"]], "policy_selection": resolve_policy(CANDIDATE)}
    receipt = {key: obs[key] for key in ("entity_id", "scope", "question_id", "field_id", "observation_id")}
    receipt.update(scope_id=context["scope_id"], policy_version=CANDIDATE,
                   verified_at="2026-11-01T10:00:00Z", expires_at="2026-11-01T11:00:00Z",
                   coverage={"search_executed": True, "search_receipt_id": "search-original",
                             "sources_checked": ["issuer filing"], "cutoff": obs["information_cutoff"],
                             "searched_at": "2026-11-01T09:30:00Z"})
    return obs, context, policy, receipt


@pytest.mark.parametrize("revision", [1, 2])
def test_candidate_advisory_uses_historical_receipt_without_claiming_live_verification(revision):
    obs, context, policy, receipt = _candidate_advisory_fixture()
    context["identity_revision"] = revision
    snapshot = json.dumps([obs, context, policy, receipt], sort_keys=True)
    result = assess_reuse(obs, policy,
                         now_utc="2026-11-01T12:00:00Z", information_cutoff=obs["information_cutoff"],
                         context=context, verification_verifier=lambda *_: receipt)
    assert result["decision"] == "reuse_with_advisory"
    assert result["candidate_only"] is True and result["production_ready"] is False
    assert result["actual_source_dates"]["verified_at"] is None
    assert result["actual_source_dates"]["searched_at"] is None
    clock = next(clock for clock in result["clock_assessments"] if clock["clock"] == "verification_clock")
    assert clock["status"] == "expired" and clock["decision_effect"] == "advisory"
    assert clock["reading"] is None
    assert "verification_receipt_expired" in result["reason_codes"]
    assert ("identity_revision_changed" in result["reason_codes"]) is (revision != obs["identity_revision"])
    assert "fresh_and_compatible" not in result["reason_codes"]
    assert result["legacy_equivalent"]["decision"] == ("reuse_candidate" if revision == 1 else "dispatch_new_work")
    assert json.dumps([obs, context, policy, receipt], sort_keys=True) == snapshot


@pytest.mark.parametrize(("fault", "reason", "decision"), [
    ("entity", "entity_changed", "blocked_context"),
    ("scope", "scope_id_changed", "blocked_context"),
    ("perimeter", "perimeter_changed", "blocked_context"),
    ("cutoff", "cutoff_changed", "blocked_context"),
    ("older_revision", "identity_revision_changed", "blocked_context"),
    ("withdrawn", "verification_receipt_withdrawn", "refresh_required"),
    ("foreign_receipt", "verification_receipt_scope_mismatch", "refresh_required"),
    ("foreign_withdrawal", "verification_receipt_scope_mismatch", "refresh_required"),
    ("wrong_coverage", "verification_coverage_cutoff_mismatch", "refresh_required"),
    ("invalid_receipt_time", "verification_receipt_invalid", "refresh_required"),
    ("invalidating_event", "event_invalidated", "refresh_required"),
])
def test_invalid_context_with_expired_receipt_never_gets_advisory_reuse(fault, reason, decision):
    obs, context, policy, receipt = _candidate_advisory_fixture()
    cutoff = obs["information_cutoff"]
    receipt_faults = {"withdrawn", "foreign_receipt", "foreign_withdrawal", "wrong_coverage", "invalid_receipt_time"}
    if fault not in receipt_faults:
        context["identity_revision"] = 2
    if fault == "entity":
        context["entity_id"] = "OTHER_ENTITY"
    elif fault == "scope":
        context["scope_id"] = "OTHER_SCOPE"
    elif fault == "perimeter":
        context["routing_current"]["perimeter_sha256"] = "b" * 64
    elif fault == "cutoff":
        cutoff = "2026-10-30"
    elif fault == "older_revision":
        obs["identity_revision"] = 3
    elif fault == "withdrawn":
        receipt["withdrawn_at"] = "2026-11-01T10:30:00Z"
    elif fault in {"foreign_receipt", "foreign_withdrawal"}:
        receipt["entity_id"] = "OTHER_ENTITY"
        if fault == "foreign_withdrawal":
            receipt["withdrawn_at"] = "2026-11-01T10:30:00Z"
    elif fault == "wrong_coverage":
        receipt["coverage"]["cutoff"] = "2026-10-30"
    elif fault == "invalid_receipt_time":
        receipt["expires_at"] = "2026-11-01T09:59:00Z"
    else:
        obs["event_invalidated_at"] = "2026-11-01T11:30:00Z"

    result = assess_reuse(obs, policy, now_utc="2026-11-01T12:00:00Z", information_cutoff=cutoff,
                         context=context, verification_verifier=lambda *_: receipt)
    assert result["decision"] == decision and reason in result["reason_codes"]
    assert result["candidate_only"] is True and result["production_ready"] is False
    assert result["actual_source_dates"]["verified_at"] is None
    if fault in receipt_faults:
        assert "verification_receipt_expired" not in result["reason_codes"]
    if fault == "foreign_withdrawal":
        assert "verification_receipt_withdrawn" not in result["reason_codes"]


def test_candidate_advisory_public_api_from_clean_install(clean_install):
    obs, context, policy, receipt = _candidate_advisory_fixture()
    context["identity_revision"] = 2
    payload = {
        "observation": obs, "question_policy": policy, "context": context, "receipt": receipt,
        "information_cutoff": obs["information_cutoff"], "now_utc": "2026-11-01T12:00:00Z",
    }
    program = """
import json, sys
from pathlib import Path
from iqs_scan.workbench import iqs_temporal_vendor
assert 'site-packages' in Path(iqs_temporal_vendor.__file__).parts
inputs = json.load(sys.stdin)
receipt = inputs.pop('receipt')
result = iqs_temporal_vendor.assess_reuse(**inputs, verification_verifier=lambda *_: receipt)
print(json.dumps(result))
"""
    actual = run([clean_install["venv_python"], "-I", "-B", "-c", program],
                 cwd=clean_install["scratch"], stdin_document=json.dumps(payload).encode())
    assert actual.returncode == 0, stderr_of(actual)
    result = json.loads(actual.stdout)
    assert result["decision"] == "reuse_with_advisory"
    assert result["candidate_only"] is True and result["production_ready"] is False
    assert result["actual_source_dates"]["verified_at"] is None
    assert result["legacy_equivalent"]["decision"] == "dispatch_new_work"
