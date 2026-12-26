import copy
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest

from iqs_scan.answers import standard_answers as sa
from iqs_scan.questions import question_sets as qs

ROOT = Path(__file__).resolve().parents[1]


def content(q, fact=False):
    evidence = [{'id': 'e1', 'title': '虚构示例，不是实际公司证据',
                 'url': 'https://example.invalid/company', 'published_at': '2026-09-01',
                 'claim': '仅用于离线验证标准输出。'}]
    return dict(question_id=q['id'], response_kind='fact' if fact else 'score',
                status='answered' if fact else 'scored', score=None if fact else 8,
                summary='虚构示例：核心客户持续采购，但客户集中仍需关注。',
                information_as_of='2026-09-01', period_start='2026-01-01', period_end='2026-06-30',
                basis='current', trend='stable', confidence='medium', metrics=[],
                items=[dict(name='示例工业客户（虚构）', canonical_entity_id=None, aliases=[],
                            relation=q['relations'][0], segment='示例分部', role='customer',
                            commercial_stage='commercial', description='虚构客户关系，未提供交易规模。',
                            valid_from='2026-01-01', valid_to=None, taxonomy_id=None,
                            metrics=[], evidence_ids=['e1'], confidence='medium')] if fact else [],
                evidence=evidence, counterevidence='虚构示例：尚缺分客户采购历史。',
                watch_triggers=['跟踪客户复购和供货状态'], missing_fields=['客户收入占比'],
                coverage={'status': 'partial', 'reason': '离线样例仅覆盖少量字段，不代表完整公司画像。'})


def fixture(fact=False):
    profile = {**qs.read_json(ROOT / 'examples/profile.json'), 'entity_id': 'EXAMPLE_ENTITY_A',
               'security_id': 'EXAMPLE_SECURITY_A', 'as_of': '2026-09-22'}
    if fact:
        _, selected = sa.select_facts(profile)
        q = next(q for q in selected if q['id'] == 'FACT_10')
    else:
        _, modules = qs.load_library()
        q = {**modules['common']['questions'][0], 'module_id': 'common'}
    q = {**q, 'prompt': sa.standard_prompt(q, profile)}
    manifest = dict(answer_format='standard-1', template_version='1.0.0' if fact else '3.0.0',
                    method_id='facts-1' if fact else 'core-constructs-v1/context-1', profile=profile, questions=[q])
    receipt = dict(manifest_sha256=sa.digest(manifest), run_id='EXAMPLE_RUN_A', scan_id='EXAMPLE_SCAN_A',
                   inputset_id='EXAMPLE_INPUT_V1', task_mode='comparison', comparison_group_id='EXAMPLE_GROUP',
                   requests={q['id']: dict(provider='EXAMPLE_PROVIDER', model_requested='EXAMPLE_MODEL_A',
                       model_resolved='EXAMPLE_MODEL_A', model_revision='fixture-1',
                       request_id='EXAMPLE_REQUEST', attempt_id='EXAMPLE_ATTEMPT',
                       started_at='2026-09-22T09:00:00Z', answered_at='2026-09-22T09:01:00Z',
                       search_status='executed', search_receipt_id='OFFLINE_FIXTURE_NOT_SEARCH_PROOF',
                       prompt_sha256=hashlib.sha256(q['prompt'].encode()).hexdigest())})
    return manifest, {q['id']: content(q, fact)}, receipt


def published_fixture(*, entity_id='EXAMPLE_ENTITY_A', company='示例工业设备股份有限公司（虚构）',
                      ticker='EXAMPLE'):
    profile = {**fixture()[0]['profile'], 'entity_id': entity_id, 'company': company,
               'ticker': ticker}
    with tempfile.TemporaryDirectory(prefix='iqs-published-standard-') as tmp:
        qs.compose(profile, 'quick', tmp, 'standard-1')
        manifest = qs.read_json(Path(tmp) / 'manifest.json')
    question = manifest['questions'][0]
    receipt = dict(manifest_sha256=sa.digest(manifest), run_id='EXAMPLE_RUN_A',
                   scan_id='EXAMPLE_SCAN_A', inputset_id='EXAMPLE_INPUT_V1',
                   task_mode='comparison', comparison_group_id='EXAMPLE_GROUP',
                   requests={question['id']: dict(provider='EXAMPLE_PROVIDER', model_requested='EXAMPLE_MODEL_A',
                       model_resolved='EXAMPLE_MODEL_A', model_revision='fixture-1',
                       request_id='EXAMPLE_REQUEST', attempt_id='EXAMPLE_ATTEMPT',
                       started_at='2026-09-22T09:00:00Z', answered_at='2026-09-22T09:01:00Z',
                       search_status='executed', search_receipt_id='OFFLINE_FIXTURE_NOT_SEARCH_PROOF',
                       prompt_sha256=hashlib.sha256(question['prompt'].encode()).hexdigest())})
    return manifest, {question['id']: content(question)}, receipt


def rehash(record):
    record['observation_id'] = 'obs_' + sa.digest({k: v for k, v in record.items() if k != 'observation_id'})
    return record


def test_released_fact_uses_original_answer_and_authority_contracts(tmp_path):
    import pytest

    from iqs_scan.questions import frozen_release_projection, module_registry
    from iqs_scan.workbench import c06_authority

    release_root = tmp_path / 'resources'
    release_copy = release_root / 'questions' / 'releases'
    shutil.copytree(ROOT / 'questions' / 'releases',
                    '\\\\?\\' + str(release_copy) if os.name == 'nt' else release_copy)
    shutil.copyfile(ROOT / 'questions' / 'facts.json', release_root / 'questions' / 'facts.json')
    baseline = Path('schemas/quick_scan/module-legacy-baseline.json')
    (release_root / baseline).parent.mkdir(parents=True)
    shutil.copyfile(ROOT / baseline, release_root / baseline)
    base, modules, _, _ = module_registry.load_current(root=release_root)
    package = module_registry.publish_fact_bank(base['package_id'], root=release_root)
    assert module_registry.load_current(root=release_root)[0] == base
    bank = package['format_resources'][module_registry.FACT_BANK_RESOURCE]
    for changes in ({'id': modules['common']['questions'][0]['id']}, {'relations': 'sells_to'}):
        invalid = copy.deepcopy(bank)
        invalid['questions'][0].update(changes)
        with pytest.raises(ValueError):
            module_registry.validate_fact_bank(invalid, modules)
    draft, answers, receipt = fixture(fact=True)
    profile = draft['profile']
    output = tmp_path / 'compose'
    with patch.object(qs, 'ROOT', release_root), patch.object(sa, 'ROOT', release_root):
        qs.compose(profile, 'quick', output, 'standard-1', package_id=package['package_id'],
                   fact_question_ids=['FACT_10'])
        raw = (output / 'manifest.json').read_bytes()
        manifest = json.loads(raw)
        fact = manifest['questions'][-1]
        assert fact['id'] == 'FACT_10' and fact['response_kind'] == 'fact'
        assert fact['id'] not in {m['question_id'] for m in manifest['question_metric_mappings']}
        projection = frozen_release_projection.create_projection(manifest, root=release_root)
        assert projection['questions'][fact['id']]['response_kind'] == 'fact'
        assert projection['questions'][fact['id']]['relations'] == fact['relations']
        receipt['requests'][fact['id']]['prompt_sha256'] = fact['prompt_sha256']
        receipt['manifest_sha256'] = sa.digest(manifest)
        run = {key: receipt[key] for key in ('run_id', 'scan_id', 'inputset_id', 'task_mode', 'comparison_group_id')}
        authority = c06_authority.create_authority(manifest,
            manifest_file_sha256=hashlib.sha256(raw).hexdigest(), identity_snapshot_sha256='a'*64,
            run_context=run, contract_versions={'identity_schema':'2.1.0','answer_schema':'1.0.0',
                'observation_schema':'1.1.0','question_catalog':manifest['template_version'],
                'model_policy_schema':'2.0.0'}, producer={'component_version':'fixture','build_id':'fixture'},
            root=release_root)
        assert {'fact_v1', 'score_v1'} <= set(authority['capabilities'])
        record = sa.build_observations(manifest, answers, receipt)['observations'][0]
        assert record['answer']['score'] is None
        assert record['field_id'] == authority['observation_context']['questions'][fact['id']]['metadata']['field_id']
        tampered = copy.deepcopy(manifest)
        tampered['questions'][-1]['relations'] = ['different_relation']
        with pytest.raises(ValueError):
            frozen_release_projection.create_projection(tampered, root=release_root)
        over_limit = {**manifest, 'max_questions': len(manifest['questions']) - 1,
                      'budget_policy': 'basic-required-v1'}
        with pytest.raises(ValueError):
            frozen_release_projection.create_projection(over_limit, root=release_root)


def _run_standard_packet(tmp_path, command, documents, *, output=None):
    arguments = [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/standard_answers.py"), command]
    for field, value in documents.items():
        source = tmp_path / f"{field}.json"
        if isinstance(value, bytes):
            source.write_bytes(value)
        else:
            source.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        arguments.extend([f"--{field}", str(source)])
    if output is not None:
        arguments.extend(["--output", str(output)])
    return subprocess.run(arguments, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=40)


@pytest.mark.parametrize("variant, exit_code", [
    ("confirmed_absence", 0),
    ("still_unknown", 0),
    ("partial_coverage", 2),
    ("no_explanation", 2),
    ("no_evidence", 0),
    ("future_evidence", 2),
    ("wrong_receipt", 2),
])
def test_public_builder_distinguishes_zero_rows_from_unknown(tmp_path, variant, exit_code):
    manifest, answers, receipts = fixture(fact=True)
    answer = next(iter(answers.values()))
    answer.update(items=[], summary="The audited disclosure confirms no commercial customers during the reporting period.",
                  coverage={"status": "complete_for_scope", "reason": "Narrowly scoped to the issuer and disclosed period."})
    answer["evidence"][0]["claim"] = "The factual disclosure explicitly states no customer sales in the period."
    if variant == "still_unknown":
        answer.update(status="insufficient_evidence", evidence=[], summary="Customer data was not disclosed.",
                      coverage={"status": "unknown", "reason": "Only unrelated materials were available."})
    if variant == "partial_coverage":
        answer["coverage"]["status"] = "partial"
    if variant == "no_explanation":
        answer["coverage"]["reason"] = " "
    if variant == "no_evidence":
        answer["evidence"] = []
    if variant == "future_evidence":
        answer["evidence"][0]["published_at"] = "2026-09-24"
    if variant == "wrong_receipt":
        receipts["manifest_sha256"] = "0" * 64
    output = tmp_path / "bundle.json"
    documents = {"manifest": manifest, "answers": answers, "receipts": receipts}
    result = _run_standard_packet(tmp_path, "build", documents, output=output)
    assert result.returncode == exit_code, result.stderr
    if exit_code:
        assert not output.exists()
        return
    assert json.loads(result.stdout)["network_used"] is False
    record = json.loads(output.read_text(encoding="utf-8"))["observations"][0]
    assert record["answer"] == answer
    assert record["execution"] == next(iter(receipts["requests"].values()))
    assert record["observation_id"] == rehash(copy.deepcopy(record))["observation_id"]


@pytest.fixture(scope="module")
def historical_standard_packet(tmp_path_factory):
    from iqs_scan.questions import module_registry

    package_id = "pkg_c569ac9753d6b2848264ace794e99e64e21c688ac550fb56d7fd1a9088ce28dd"
    package, *_ = module_registry.load_package(package_id, root=ROOT)
    assert not module_registry.observation_ingest_ready(package)
    template, _, receipt = fixture()
    composition = tmp_path_factory.mktemp("archive_packet")
    # Only assemble the immutable saved-input shape for offline tests.
    with patch.object(module_registry, "observation_ingest_ready", return_value=True):
        qs.compose(template["profile"], "quick", composition, "standard-1", package_id=package_id)
    manifest = qs.read_json(composition / "manifest.json")
    (composition / "questions.json").unlink()
    (composition / "manifest.json").unlink()
    assert sa.validate_manifest_metric_contract(manifest, root=ROOT)
    question = manifest["questions"][0]
    request = {**next(iter(receipt["requests"].values())), "prompt_sha256": question["prompt_sha256"]}
    receipt.update(manifest_sha256=sa.digest(manifest), requests={question["id"]: request})
    return {"manifest": manifest, "answers": {question["id"]: content(question)}, "receipts": receipt}


def test_public_historical_replay_verifies_saved_inputs_without_issuing_standard_observations(
    tmp_path, historical_standard_packet
):
    packet = historical_standard_packet
    output = tmp_path / "observations.json"
    blocked = _run_standard_packet(tmp_path, "build", packet, output=output)
    assert blocked.returncode == 2 and "historical package cannot issue" in blocked.stderr
    assert not output.exists()
    inputs = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    checked = _run_standard_packet(tmp_path, "replay", packet)
    assert checked.returncode == 0, checked.stderr
    result = json.loads(checked.stdout)
    assert result["protocol"] == "iqs.standard_answer_replay/1.0.0"
    assert result["module_package_id"] == packet["manifest"]["module_package_id"]
    assert result["manifest_sha256"] == packet["receipts"]["manifest_sha256"]
    assert result["validated_question_ids"] == list(packet["answers"])
    assert len(result["missing_question_ids"]) == packet["manifest"]["question_count"] - 1
    assert result["network_used"] is result["observations_issued"] is result["identity_attested"] is False
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == inputs


@pytest.mark.parametrize("fault", [
    "changed_prompt", "wrong_receipt", "duplicate_receipt", "not_executed",
    "invalid_receipt_time", "foreign_answer", "output",
])
def test_public_historical_replay_retains_archive_receipt_and_scope_checks(tmp_path, historical_standard_packet, fault):
    packet = copy.deepcopy(historical_standard_packet)
    manifest, answers, receipts = (packet[k] for k in ("manifest", "answers", "receipts"))
    receipt = next(iter(receipts["requests"].values()))
    output = None
    if fault == "changed_prompt":
        manifest["questions"][0]["prompt"] += " changed outside the archive"
        receipts["manifest_sha256"] = sa.digest(manifest)
    elif fault == "wrong_receipt":
        receipt["prompt_sha256"] = "0" * 64
    elif fault == "duplicate_receipt":
        original = json.dumps(receipts, ensure_ascii=False).encode()
        packet["receipts"] = b'{"manifest_sha256": "wrong", ' + original[1:]
    elif fault == "not_executed":
        receipt.update(search_status="unverified", search_receipt_id=None)
    elif fault == "invalid_receipt_time":
        receipt["started_at"] = "2026-09-23T09:00:00Z"
    elif fault == "foreign_answer":
        next(iter(answers.values()))["entity_id"] = "OTHER_ENTITY"
    else:
        output = tmp_path / "observations.json"
    result = _run_standard_packet(tmp_path, "replay", packet, output=output)
    assert result.returncode == 2 and not result.stdout
    assert set(path.name for path in tmp_path.iterdir()) == {"manifest.json", "answers.json", "receipts.json"}


def test_public_historical_replay_emits_drift_warning_for_unfrozen_and_wording_tweaks(tmp_path, historical_standard_packet):
    unfrozen = copy.deepcopy(historical_standard_packet)
    unfrozen["manifest"].pop("metric_contract_version")
    unfrozen["receipts"]["manifest_sha256"] = sa.digest(unfrozen["manifest"])
    unfrozen_dir = tmp_path / "unfrozen"
    unfrozen_dir.mkdir(exist_ok=True)
    res_unfrozen = _run_standard_packet(unfrozen_dir, "replay", unfrozen)
    assert res_unfrozen.returncode == 0, res_unfrozen.stderr
    parsed_unfrozen = json.loads(res_unfrozen.stdout)
    assert any("replay_unfrozen_manifest" in item for item in parsed_unfrozen["drift_warnings"])

    tweaked = copy.deepcopy(historical_standard_packet)
    q0 = tweaked["manifest"]["questions"][0]
    q0["prompt"] += " (minor wording tweak)"
    q0["prompt_sha256"] = hashlib.sha256(q0["prompt"].encode("utf-8")).hexdigest()
    tweaked["receipts"]["manifest_sha256"] = sa.digest(tweaked["manifest"])
    tweaked["receipts"]["requests"][q0["id"]]["prompt_sha256"] = q0["prompt_sha256"]
    (tmp_path / "tweaked").mkdir(exist_ok=True)
    res_tweaked = _run_standard_packet(tmp_path / "tweaked", "replay", tweaked)
    assert res_tweaked.returncode == 0, res_tweaked.stderr
    parsed_tweaked = json.loads(res_tweaked.stdout)
    assert parsed_tweaked["validated_question_ids"] == [q0["id"]]
    assert any("manifest_frozen_release_drift" in item for item in parsed_tweaked["drift_warnings"])
    assert not any("replay_unfrozen_manifest" in item for item in parsed_tweaked["drift_warnings"])


@pytest.mark.parametrize("mode", ["drifted_package", "unfrozen_no_package"])
@pytest.mark.parametrize("tamper", ["duplicate_id", "scope_flip", "kind_flip", "metric_contract", "metric_version"])
def test_replay_rejects_structural_and_contract_tampering_on_drifted_and_unfrozen_manifests(
    tmp_path, historical_standard_packet, mode, tamper
):
    packet = copy.deepcopy(historical_standard_packet)
    manifest = packet["manifest"]
    q0 = manifest["questions"][0]
    if mode == "drifted_package":
        q0["prompt"] += " (wording tweak)"
        q0["prompt_sha256"] = hashlib.sha256(q0["prompt"].encode("utf-8")).hexdigest()
        packet["receipts"]["requests"][q0["id"]]["prompt_sha256"] = q0["prompt_sha256"]
    else:
        manifest.pop("module_package_id")
        if tamper not in {"metric_contract", "metric_version"}:
            manifest.pop("metric_contract_version", None)

    if tamper == "duplicate_id":
        manifest["questions"].append(copy.deepcopy(q0))
    elif tamper == "scope_flip":
        q0["scope"] = "security" if q0["scope"] == "entity" else "entity"
    elif tamper == "kind_flip":
        q0["response_kind"] = "fact"
    elif tamper == "metric_contract":
        q0["metric_contract"] = {**q0["metric_contract"], "aggregation_role": "diagnostic_only"}
    elif tamper == "metric_version":
        manifest["metric_contract_version"] = "9.9.9"

    packet["receipts"]["manifest_sha256"] = sa.digest(manifest)
    run_dir = tmp_path / f"{mode}_{tamper}"
    run_dir.mkdir(exist_ok=True)
    res = _run_standard_packet(run_dir, "replay", packet)
    assert res.returncode == 2 and not res.stdout


def test_replay_rejects_tampered_fact_relations_on_drifted_and_unfrozen_manifests(tmp_path):
    manifest, answers, receipt = frozen_zero_row_fact_packet(tmp_path)
    for mode in ("drifted_package", "unfrozen"):
        m = copy.deepcopy(manifest)
        r = copy.deepcopy(receipt)
        fact = next(q for q in m["questions"] if q["id"] == "FACT_10")
        if mode == "drifted_package":
            fact["prompt"] += " (wording tweak)"
            fact["prompt_sha256"] = hashlib.sha256(fact["prompt"].encode("utf-8")).hexdigest()
            r["requests"]["FACT_10"]["prompt_sha256"] = fact["prompt_sha256"]
        else:
            m.pop("module_package_id")
            m.pop("metric_contract_version", None)
        fact["relations"] = ["invented_relation"]
        r["manifest_sha256"] = sa.digest(m)
        run_dir = tmp_path / f"fact_{mode}"
        run_dir.mkdir(exist_ok=True)
        res = _run_standard_packet(run_dir, "replay", {"manifest": m, "answers": answers, "receipts": r})
        assert res.returncode == 2 and not res.stdout


def test_unfrozen_observation_ingest_enforces_scope_and_construct_id():
    import warnings

    manifest, answers, receipt = fixture(fact=False)
    record = sa.build_observations(manifest, answers, receipt)["observations"][0]
    assert "module_package_id" not in record

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        validated = sa.validate_observation(
            record, require_published=True, expected_observation_id=record["observation_id"]
        )
    assert validated["observation_id"] == record["observation_id"]
    assert any("unfrozen_observation_ingest" in str(item.message) for item in caught)

    bad_scope = copy.deepcopy(record)
    bad_scope["scope"] = "security"
    bad_scope["security_id"] = "SEC_WRONG"
    bad_scope["observation_id"] = "obs_" + sa.digest({k: v for k, v in bad_scope.items() if k != "observation_id"})
    with pytest.raises(ValueError, match="scope differs"):
        sa.validate_observation(bad_scope, require_published=True, expected_observation_id=bad_scope["observation_id"])

    bad_construct = copy.deepcopy(record)
    bad_construct["construct_id"] = "WRONG_CONSTRUCT"
    bad_construct["observation_id"] = "obs_" + sa.digest({k: v for k, v in bad_construct.items() if k != "observation_id"})
    with pytest.raises(ValueError, match="construct mismatch"):
        sa.validate_observation(
            bad_construct, require_published=True, expected_observation_id=bad_construct["observation_id"]
        )


def frozen_zero_row_fact_packet(tmp_path, *, entity_id=None):
    package_id = "pkg_275761474d11d99f115bec6824ad722452f564b20cc88e2761532097dad03129"
    template, answers, receipt = fixture(fact=True)
    from iqs_scan.questions import module_registry, routing

    composition = tmp_path / "compose"
    profile = {**template["profile"]}
    if entity_id is not None:
        profile["entity_id"] = entity_id
    rules = {row["module_id"]: row for row in module_registry.load_routing_policy(package_id)["rules"]}
    facts = [{
        "module_id": name, "confidence": "high", "evidence_type": rules[name]["evidence_tags"][0],
        "rationale": "Synthetic operating scope", "sources": [{"title": "Issuer source",
            "url": "https://example.invalid/" + name, "published_at": "2026-09-20",
            "entity_id": profile["entity_id"], "claim": "Synthetic operating scope"}],
    } for name in ("operating", "industrial", "mature")]
    facts[1]["materiality"] = {"revenue_share": 0.75}
    now = "2026-09-22T08:00:00Z"
    route = routing.resolve_route_decision(
        {**profile, "identity_ref": "synthetic:owner:fixture", "verified_facts": facts},
        package_id=package_id, now_utc=now,
    )
    qs.compose_from_route(route, composition, now_utc=now, expected_route_decision_id=route["decision_id"],
                          answer_format="standard-1", fact_question_ids=["FACT_10"])
    manifest = qs.read_json(composition / "manifest.json")
    question = next(q for q in manifest["questions"] if q["id"] == "FACT_10")
    answer = answers["FACT_10"]
    answer.update(items=[], summary="The issuer reports no commercial customers in this specific period.",
                  coverage={"status": "complete_for_scope", "reason": "The disclosure covers the reporting issuer."})
    answer["evidence"][0]["claim"] = "The issuer reports no commercial customers in this reporting period."
    receipt["manifest_sha256"] = sa.digest(manifest)
    receipt["requests"]["FACT_10"]["prompt_sha256"] = question["prompt_sha256"]
    return manifest, answers, receipt


def test_public_replay_preserves_confirmed_zero_fact_with_frozen_fact_release(tmp_path):
    manifest, answers, receipt = frozen_zero_row_fact_packet(tmp_path)
    packet = {"manifest": manifest, "answers": answers, "receipts": receipt}
    observed = _run_standard_packet(tmp_path, "replay", packet)
    assert observed.returncode == 0, observed.stderr
    result = json.loads(observed.stdout)
    assert result["validated_question_ids"] == ["FACT_10"] and result["observations_issued"] is False


class StandardAnswerTests(unittest.TestCase):
    def record(self, fact=False):
        return sa.build_observations(*fixture(fact))['observations'][0]

    def test_fact_library_covers_types_industries_and_stages(self):
        expected_facts = len(qs.read_json(ROOT / 'questions/facts.json')['questions'])
        self.assertGreaterEqual(expected_facts, 64)
        self.assertEqual(sa.validate_fact_library()['questions'], expected_facts)
        _, modules = qs.load_library()
        profile = fixture()[0]['profile']
        for kind, key in [('types', 'company_type'), ('industries', 'industry_modules'), ('stages', 'stage')]:
            for name, m in modules.items():
                if m['kind'] != kind or name == 'cyclical': continue
                p = {**profile, key: [name] if kind == 'industries' else name}
                _, selected = sa.select_facts(p)
                self.assertIn('FACT_' + name.upper(), {q['id'] for q in selected})

    def test_facts_export_uses_existing_question_file_shape_and_no_fake_score(self):
        with tempfile.TemporaryDirectory() as tmp:
            sa.compose_facts(fixture()[0]['profile'], 'quick', tmp)
            exported = qs.read_json(Path(tmp) / 'questions.json')
            self.assertTrue(all(isinstance(q, str) for group in exported for q in group['questions']))
            self.assertIn('不使用score/description外层兼容包装', exported[0]['questions'][0])
            with self.assertRaises(ValueError): sa.compose_facts(fixture()[0]['profile'], 'full', tmp)

    def test_fact_scores_wrong_relations_and_unbound_names_rejected(self):
        m, a, r = fixture(True)
        for mutation in ('score', 'relation', 'evidence'):
            bad = copy.deepcopy(a); answer = next(iter(bad.values()))
            if mutation == 'score': answer['score'] = 5
            elif mutation == 'relation': answer['items'][0]['relation'] = 'made_up_relationship'
            else: answer['items'][0]['evidence_ids'] = []
            with self.subTest(mutation=mutation), self.assertRaises(ValueError): sa.build_observations(m, bad, r)

    def test_visible_model_note_never_overrides_receipt_and_document_bodies_stay_rejected(self):
        m, a, r = fixture()
        body = next(iter(a.values()))
        body.update(model='self-claimed-model', summary='x' * 801)
        record = sa.build_observations(m, a, r)['observations'][0]
        self.assertEqual(record['answer'], body)
        self.assertEqual(record['execution']['model_resolved'], 'EXAMPLE_MODEL_A')
        self.assertNotEqual(record['execution']['model_resolved'], body['model'])
        body['raw_html'] = '<html>whole document body</html>'
        with self.assertRaises(ValueError): sa.build_observations(m, a, r)

    def test_future_sources_and_invalid_dates_rejected(self):
        m, a, r = fixture()
        # +1d timezone skew (2026-09-23 vs cutoff 2026-09-22) is tolerated
        tz_ok = copy.deepcopy(a); next(iter(tz_ok.values()))['evidence'][0]['published_at'] = '2026-09-23'
        sa.build_observations(m, tz_ok, r)
        # Beyond +1d tolerance (+2d) and invalid dates still fail closed
        for value in ('2026-09-24', 'not-a-date'):
            bad = copy.deepcopy(a); next(iter(bad.values()))['evidence'][0]['published_at'] = value
            with self.assertRaises(Exception): sa.build_observations(m, bad, r)

    def test_receipts_bind_manifest_and_exact_prompt(self):
        m, a, r = fixture()
        for mutation in ('manifest', 'prompt', 'missing'):
            bad = copy.deepcopy(r)
            if mutation == 'manifest': bad['manifest_sha256'] = '0' * 64
            elif mutation == 'prompt': next(iter(bad['requests'].values()))['prompt_sha256'] = '0' * 64
            else: bad['requests'] = {}
            with self.assertRaises(ValueError): sa.build_observations(m, a, bad)

    def test_no_executed_search_receipt_cannot_produce_success(self):
        m, a, r = fixture()
        for key, value in [('search_status', 'unverified'), ('search_receipt_id', None)]:
            bad = copy.deepcopy(r); next(iter(bad['requests'].values()))[key] = value
            with self.assertRaises(ValueError): sa.build_observations(m, a, bad)

    def test_observation_is_immutable_and_reimport_does_not_refresh_timestamp(self):
        m, a, r = fixture()
        first = sa.build_observations(m, a, r)['observations'][0]
        second = sa.build_observations(m, a, r)['observations'][0]
        self.assertEqual(first, second)
        second['answer']['score'] = 9
        with self.assertRaises(ValueError): sa.validate_observation(second)

    def test_timestamp_order_and_utc_required(self):
        m, a, r = fixture()
        for value in ('2026-09-22T08:59:00Z', '2026-09-22T17:01:00+08:00'):
            bad = copy.deepcopy(r); next(iter(bad['requests'].values()))['answered_at'] = value
            with self.assertRaises(ValueError): sa.build_observations(m, a, bad)

    def test_three_axes_do_not_confuse_models_and_business_changes(self):
        a = self.record(); b = copy.deepcopy(a)
        b['entity_id'] = 'EXAMPLE_ENTITY_B'; rehash(b)
        self.assertTrue(sa.compare(a, b, 'company')['comparable'])
        self.assertFalse(sa.compare(a, b, 'time')['comparable'])
        b = copy.deepcopy(a); b['execution']['model_resolved'] = 'EXAMPLE_MODEL_B'; b['answer']['score'] = 6; rehash(b)
        self.assertEqual(sa.compare(a, b, 'model')['score_difference'], -2)
        self.assertFalse(sa.compare(a, b, 'time')['comparable'])
        b['task_mode'] = 'primary'; rehash(b)
        self.assertFalse(sa.compare(a, b, 'model')['comparable'])

    def test_unresolved_model_and_rubric_drift_disable_score_difference(self):
        a = self.record()
        for key, value in [('question_version', '9.0.0'), ('method_id', 'new-method')]:
            b = copy.deepcopy(a); b[key] = value; rehash(b)
            self.assertIsNone(sa.compare(a, b, 'time')['score_difference'])
        b = copy.deepcopy(a); b['execution']['model_resolved'] = None; rehash(b)
        self.assertIn('resolved_model_unknown', sa.compare(a, b, 'model')['reasons'])

    def test_fact_unknown_is_not_an_empty_assertion(self):
        m, a, r = fixture(True); answer = next(iter(a.values())); answer['items'] = []
        with self.assertRaises(ValueError): sa.build_observations(m, a, r)
        answer['status'] = 'insufficient_evidence'; answer['coverage']['status'] = 'unknown'
        result = sa.build_observations(m, a, r)
        self.assertIsNone(result['observations'][0]['answer']['score'])

    def test_standard_scoring_requires_receipts_not_legacy_normalizer(self):
        with tempfile.TemporaryDirectory() as tmp:
            qs.compose(fixture()[0]['profile'], 'quick', tmp, 'standard-1')
            m = qs.read_json(Path(tmp) / 'manifest.json')
            self.assertIn('questions/scoring-contexts.json', m['source_sha256'])
            with self.assertRaises(ValueError): qs.normalize(m, {})

    def test_core_quality_does_not_change_with_supplemental_question_count(self):
        results = []
        for mode in ('quick', 'full'):
            with tempfile.TemporaryDirectory() as tmp:
                qs.compose(fixture()[0]['profile'], mode, tmp)
                m = qs.read_json(Path(tmp) / 'manifest.json')
                answers = {}
                for q in m['questions']:
                    score = 5 if q['comparison_role'] == 'core' else 10
                    inner = dict(id=q['id'], status='scored', score=score, confidence='high', rationale='fixture',
                                 evidence=[dict(claim='fixture', title='fixture', url='https://example.invalid/',
                                                published_at='2026-09-01', period='2026H1')],
                                 counterevidence='fixture', sensitivity='fixture', metrics={})
                    answers[q['prompt']] = dict(score=score, description=json.dumps(inner))
                review = dict(company=m['profile']['company'], as_of=m['profile']['as_of'], search_verified=True,
                              search_basis='OFFLINE FIXTURE', accepted_ids=[q['id'] for q in m['questions']])
                results.append(qs.normalize(m, answers, review)['summary']['quality_score'])
        self.assertEqual(results, [5, 5])

    def test_subtype_is_routed_and_incompatible_subtype_rejected(self):
        p = {**fixture()[0]['profile'], 'industry_modules': ['semiconductors'], 'business_subtype': 'fabless'}
        _, modules = qs.load_library(); selected, _, _ = qs.select_questions(p, 'quick', modules)
        self.assertIn('自有工厂利用率不适用', qs.render_question(selected[0], p))
        with self.assertRaises(ValueError): qs.select_questions({**p, 'business_subtype': 'hospital'}, 'quick', modules)

    def test_compatibility_export_matches_current_source(self):
        _, modules = qs.load_library()
        self.assertEqual(qs.read_json(ROOT / 'main_questions.json'),
                         qs.export_questions(sorted(modules['common']['questions'], key=lambda q: q['id'])))

    def test_same_name_fact_prompts_preserve_entity_and_listing_identity(self):
        m, _, _ = fixture(True); q = m['questions'][0]
        other = {**m['profile'], 'entity_id': 'OTHER_ENTITY', 'ticker': 'OTHER_TICKER'}
        self.assertNotEqual(sa.standard_prompt(q, m['profile']), sa.standard_prompt(q, other))
        self.assertIn('OTHER_TICKER', sa.standard_prompt(q, other))

    def test_information_date_and_period_cadence_must_align(self):
        a = self.record(); b = copy.deepcopy(a)
        b['answer']['information_as_of'] = '2025-09-01'; rehash(b)
        self.assertIn('information_as_of_changed', sa.compare(a, b, 'model')['reasons'])
        b = copy.deepcopy(a); b['answer']['period_start'] = '2025-01-01'; b['answer']['period_end'] = '2025-12-31'; rehash(b)
        self.assertIsNone(sa.compare(a, b, 'time')['score_difference'])
        b = copy.deepcopy(a); b['execution']['model_revision'] = None; rehash(b)
        self.assertTrue(any('model_revision_unknown' in w for w in sa.compare(a, b, 'model')['warnings']))

    def test_prompt_definition_change_cannot_hide_behind_same_version_label(self):
        m, a, r = fixture(); first = sa.build_observations(m, a, r)['observations'][0]
        m['questions'][0]['question'] += ' 新增不同判断条件。'
        q = m['questions'][0]; q['prompt'] = sa.standard_prompt(q, m['profile'])
        r['manifest_sha256'] = sa.digest(m)
        r['requests'][q['id']]['prompt_sha256'] = hashlib.sha256(q['prompt'].encode()).hexdigest()
        second = sa.build_observations(m, a, r)['observations'][0]
        self.assertIn('method_id_changed', sa.compare(first, second, 'time')['reasons'])

    def test_published_same_method_is_comparable_across_company_identity(self):
        first = sa.build_observations(*published_fixture())['observations'][0]
        second = sa.build_observations(*published_fixture(
            entity_id='EXAMPLE_ENTITY_B', company='另一家虚构工业设备公司', ticker='EXAMPLE_B'))['observations'][0]
        self.assertNotEqual(first['execution']['prompt_sha256'], second['execution']['prompt_sha256'])
        self.assertEqual(first['method_id'], second['method_id'])
        self.assertTrue(sa.compare(first, second, 'company')['comparable'])

    def test_published_manifest_forgery_fails_before_observation_even_with_new_receipt_hash(self):
        manifest, answers, receipts = published_fixture()
        forged = copy.deepcopy(manifest)
        question = forged['questions'][0]
        question['question'] += ' 伪造额外的评分条件。'
        question['prompt'] = sa.standard_prompt(question, forged['profile'])
        question['prompt_sha256'] = hashlib.sha256(question['prompt'].encode()).hexdigest()
        forged_receipts = copy.deepcopy(receipts)
        forged_receipts['manifest_sha256'] = sa.digest(forged)
        forged_receipts['requests'][question['id']]['prompt_sha256'] = question['prompt_sha256']
        with self.assertRaises(ValueError):
            sa.build_observations(forged, answers, forged_receipts)

    def test_published_observation_rejects_forged_or_removed_package_binding(self):
        record = sa.build_observations(*published_fixture())['observations'][0]
        self.assertEqual(record['schema_version'], '1.1.0')
        self.assertTrue(record['method_id'].startswith('module-locked-v1/'))
        with self.assertRaisesRegex(ValueError, 'independently stored observation ID'):
            sa.validate_observation(record, require_published=True)
        self.assertEqual(sa.validate_observation(record, require_published=True,
                         expected_observation_id=record['observation_id']), record)
        forged = copy.deepcopy(record)
        forged['module_package_id'] = 'pkg_' + '0' * 64
        rehash(forged)
        with self.assertRaisesRegex(ValueError, 'module package unavailable'):
            sa.validate_observation(forged)
        stripped = copy.deepcopy(record)
        del stripped['module_release_id']
        rehash(stripped)
        with self.assertRaisesRegex(ValueError, 'complete module package binding'):
            sa.validate_observation(stripped)

        import warnings

        false_semantic = copy.deepcopy(record)
        false_semantic['question_definition_sha256'] = 'e' * 64
        false_semantic['question_semantic_sha256'] = 'f' * 64
        false_semantic['method_id'] = false_semantic['method_id'][:-16] + 'f' * 16
        rehash(false_semantic)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            self.assertEqual(sa.validate_observation(false_semantic), false_semantic)
        messages = [str(item.message) for item in caught]
        self.assertTrue(any('question_definition_sha256_drift' in msg for msg in messages))
        self.assertTrue(any('question_semantic_sha256_drift' in msg for msg in messages))

        all_binding_removed = copy.deepcopy(record)
        for key in ('module_package_id', 'module_release_id',
                    'question_definition_sha256', 'question_semantic_sha256'):
            del all_binding_removed[key]
        rehash(all_binding_removed)
        with self.assertRaisesRegex(ValueError, 'published observation missing package binding'):
            sa.validate_observation(all_binding_removed)

        rewritten = copy.deepcopy(record)
        rewritten['answer']['score'] = 7
        rehash(rewritten)
        with self.assertRaisesRegex(ValueError, 'immutable stored identity'):
            sa.validate_observation(rewritten, require_published=True,
                                    expected_observation_id=record['observation_id'])

        legacy = self.record()
        self.assertEqual(sa.validate_observation(legacy), legacy)
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always')
            self.assertEqual(
                sa.validate_observation(legacy, require_published=True,
                                        expected_observation_id=legacy['observation_id']),
                legacy,
            )
        self.assertTrue(any('unfrozen_observation_ingest' in str(item.message) for item in caught))

    def test_canonical_units_and_unmapped_metric_comparison(self):
        m, a, r = fixture(); answer = next(iter(a.values()))
        metric = dict(metric_id='operating.repeat_purchase_share', value=82, unit='percent', currency=None,
                      unit_detail=None, period_start='2026-01-01', period_end='2026-06-30', basis='current',
                      definition='同一期间的重复采购客户占比', evidence_ids=['e1'])
        answer['metrics'] = [metric]
        first = sa.build_observations(m, a, r)['observations'][0]
        metric['unit'] = 'ratio'
        mismatched = sa.build_observations(m, a, r)['observations'][0]
        self.assertFalse(sa.compare(first, mismatched, 'time')['metrics'][0]['comparable'])
        metric.update(metric_id='custom.repeat_ratio', unit='ratio')
        custom = sa.build_observations(m, a, r)['observations'][0]
        self.assertFalse(sa.compare(custom, custom, 'time')['metrics'][0]['comparable'])
        self.assertTrue(sa.compare(first, first, 'time')['metrics'][0]['comparable'])


class MetricCoordinatesTests(unittest.TestCase):
    def answer(self):
        manifest, answers, _ = fixture()
        body = next(iter(answers.values()))
        body['metrics'] = [dict(metric_id='financial.fcf', value=100, unit='currency',
            currency='CNY', unit_detail=None, period_start='2024-01-01',
            period_end='2024-12-31', basis='trailing', definition='Consolidated free cash flow',
            evidence_ids=['e1'])]
        return manifest['questions'][0], body

    def validate(self, question, body):
        return sa.validate_content(body, question, '2026-09-22')

    def test_unregistered_metric_name_is_preserved_without_claiming_comparability(self):
        manifest, answers, receipt = fixture()
        body = next(iter(answers.values()))
        body["metrics"] = self.answer()[1]["metrics"]
        body["metrics"][0]["metric_id"] = "financial.fcf_2024"
        before = copy.deepcopy(body)
        record = sa.build_observations(manifest, answers, receipt)["observations"][0]
        result = sa.compare(record, record, "time")
        self.assertEqual(body, before)
        self.assertEqual(record["answer"]["metrics"][0]["metric_id"], "financial.fcf_2024")
        self.assertFalse(result["metrics"][0]["mapped"])
        self.assertFalse(result["metrics"][0]["comparable"])
        self.assertIn("financial.fcf_2024", result["unmapped_metric_ids"])
        self.assertTrue(any("unmapped" in warning for warning in result["warnings"]))

    def test_exact_repeated_metric_and_evidence_records_do_not_discard_answer(self):
        manifest, answers, receipt = fixture()
        body = next(iter(answers.values()))
        body["metrics"] = self.answer()[1]["metrics"]
        body["metrics"].append(copy.deepcopy(body["metrics"][0]))
        body["evidence"].append(copy.deepcopy(body["evidence"][0]))
        before = copy.deepcopy(body)
        record = sa.build_observations(manifest, answers, receipt)["observations"][0]
        self.assertEqual(record["answer"], before)
        self.assertEqual(body, before)
        self.assertEqual(len(sa.compare(record, record, "time")["metrics"]), 1)

    def test_same_metric_retains_each_explicit_year_even_when_values_equal(self):
        question, body = self.answer()
        body['metrics'].append(dict(body['metrics'][0], period_start='2025-01-01', period_end='2025-12-31'))
        self.assertEqual(len(self.validate(question, body)['metrics']), 2)

    def test_optional_metric_over_gates_removed_while_pit_still_fails_closed(self):
        question, body = self.answer()
        # Repeated metrics without period_end, differing definitions/units, missing
        # evidence_ids/currency/unit_detail all pass validation after over-gate cleanup.
        body['metrics'].extend([
            dict(body['metrics'][0], value=101, definition='A different segment'),
            dict(body['metrics'][0], period_start=None, period_end=None, evidence_ids=[]),
            dict(body['metrics'][0], period_start=None, currency=None),
            dict(body['metrics'][0], metric_id='custom.segment.cash_flow',
                 period_start='2025-01-01', period_end='2025-12-31', unit='other',
                 currency=None, unit_detail=None, evidence_ids=[]),
        ])
        validated = self.validate(question, body)
        self.assertEqual(len(validated['metrics']), 5)

        # Strict historical PiT rails remain enforced on metrics.
        reversed_period = copy.deepcopy(body)
        reversed_period['metrics'][0].update(period_start='2025-12-31', period_end='2025-01-01')
        with self.assertRaisesRegex(ValueError, 'reversed metric period'):
            self.validate(question, reversed_period)

        future_metric = copy.deepcopy(body)
        future_metric['metrics'][0].update(basis='current', period_start='2026-09-23', period_end='2026-12-31')
        with self.assertRaisesRegex(ValueError, 'future historical metric'):
            self.validate(question, future_metric)

    def test_provisional_empty_evidence_and_real_https_url_pass_while_pit_and_identity_fail_closed(self):
        manifest, answers, receipt = fixture()
        question = manifest['questions'][0]
        body = next(iter(answers.values()))

        # Provisional scored answer with evidence == [] passes.
        provisional = copy.deepcopy(body)
        provisional['evidence'] = []
        provisional['confidence'] = 'low'
        self.assertEqual(sa.validate_content(provisional, question, '2026-09-22')['evidence'], [])
        provisional_record = sa.build_observations(
            manifest, {question['id']: provisional}, receipt
        )['observations'][0]
        self.assertEqual(provisional_record['answer']['status'], 'scored')
        self.assertEqual(provisional_record['answer']['evidence'], [])

        # Non-verbatim real HTTPS URL passes as long as published_at <= cutoff.
        real_url = copy.deepcopy(body)
        real_url['evidence'][0]['url'] = 'https://ir.example.org/filings/2026-h1-report?section=customers#p4'
        real_url['evidence'][0]['published_at'] = '2026-09-22'
        self.assertEqual(
            sa.validate_content(real_url, question, '2026-09-22')['evidence'][0]['url'],
            'https://ir.example.org/filings/2026-h1-report?section=customers#p4',
        )

        # Public filing URL with benign ?key= parameter is now allowed (bare "key" removed from secret list).
        key_param_url = copy.deepcopy(body)
        key_param_url['evidence'][0]['url'] = 'https://ir.example.org/report?key=public-doc-id'
        self.assertEqual(
            sa.validate_content(key_param_url, question, '2026-09-22')['evidence'][0]['url'],
            'https://ir.example.org/report?key=public-doc-id',
        )

        # Non-HTTP(S) URL, credential-bearing URLs, and post-cutoff (+2d) evidence still fail closed.
        for bad_url in (
            'file:///etc/passwd',
            'https://user:pass@ir.example.org/report',
            'https://user@ir.example.org/report',
            'https://ir.example.org/report?api_key=test-leak',
            'https://ir.example.org/report?access_token=test-leak',
            'https://ir.example.org/report?token=test-leak',
            'https://ir.example.org/report?secret=test-leak',
            'https://ir.example.org/report?password=test-leak',
            'https://ir.example.org/report?authorization=test-leak',
            'https://ir.example.org/report?auth=test-leak',
            'https://ir.example.org/report?signature=test-leak',
            'https://ir.example.org/report?APIKEY=test-leak',
        ):
            bad_link = copy.deepcopy(body)
            bad_link['evidence'][0]['url'] = bad_url
            with self.subTest(bad_url=bad_url), self.assertRaises(Exception):
                sa.validate_content(bad_link, question, '2026-09-22')

        # 1-day timezone skew (cutoff + 1d) is tolerated; >= +2d still fails when no valid citation remains.
        tz_skew = copy.deepcopy(body)
        tz_skew['evidence'][0]['published_at'] = '2026-09-23'
        self.assertEqual(
            sa.validate_content(tz_skew, question, '2026-09-22')['evidence'][0]['published_at'],
            '2026-09-23',
        )

        post_cutoff = copy.deepcopy(body)
        post_cutoff['evidence'][0]['published_at'] = '2026-09-24'
        with self.assertRaisesRegex(ValueError, 'invalid URL or future source'):
            sa.validate_content(post_cutoff, question, '2026-09-22')

        # Wrong issuer entity_id still fails closed in observation validation.
        wrong_entity = copy.deepcopy(body)
        wrong_entity['entity_id'] = 'WRONG_ENTITY_ID'
        with self.assertRaisesRegex(ValueError, 'answer subject differs'):
            sa.build_observations(manifest, {question['id']: wrong_entity}, receipt)

    def test_basis_and_currency_are_explicit_economic_coordinates(self):
        question, body = self.answer()
        body['metrics'].extend([dict(body['metrics'][0], basis='normalized'),
                                dict(body['metrics'][0], currency='USD')])
        self.assertEqual(len(self.validate(question, body)['metrics']), 3)

    def test_fact_items_keep_their_own_metric_scope(self):
        manifest, answers, _ = fixture(fact=True)
        body = next(iter(answers.values()))
        metric = self.answer()[1]['metrics'][0]
        body['items'][0]['metrics'] = [copy.deepcopy(metric)]
        body['items'].append(dict(copy.deepcopy(body['items'][0]), name='Second customer', segment='Second segment'))
        self.validate(manifest['questions'][0], body)

    def test_compare_preserves_multiple_years_instead_of_last_metric_only(self):
        manifest, answers, receipt = fixture()
        body = next(iter(answers.values()))
        body['metrics'] = self.answer()[1]['metrics']
        body['metrics'].append(dict(body['metrics'][0], period_start='2025-01-01', period_end='2025-12-31'))
        record = sa.build_observations(manifest, answers, receipt)['observations'][0]
        rows = sa.compare(record, record, 'time')['metrics']
        self.assertEqual({row['left']['period_end'] for row in rows}, {'2024-12-31', '2025-12-31'})
        self.assertTrue(all(row['comparable'] for row in rows))

    def test_compare_keeps_unmatched_years_when_series_overlap_only_partially(self):
        manifest, answers, receipt = fixture()
        body = next(iter(answers.values()))
        metric = self.answer()[1]['metrics'][0]
        body['metrics'] = [dict(metric, period_start=f'{year}-01-01', period_end=f'{year}-12-31')
                           for year in (2023, 2024)]
        left = sa.build_observations(manifest, answers, receipt)['observations'][0]
        body['metrics'] = [dict(metric, period_start=f'{year}-01-01', period_end=f'{year}-12-31')
                           for year in (2024, 2025)]
        right = sa.build_observations(manifest, answers, receipt)['observations'][0]
        before_left, before_right = copy.deepcopy(left), copy.deepcopy(right)
        rows = sa.compare(left, right, 'time')['metrics']
        self.assertEqual(len(rows), 3)
        by_year = {(row['left'] or row['right'])['period_end'][:4]: row for row in rows}
        self.assertIsNone(by_year['2023']['right'])
        self.assertIsNone(by_year['2025']['left'])
        self.assertTrue(by_year['2024']['comparable'])
        self.assertFalse(by_year['2023']['comparable'])
        self.assertFalse(by_year['2025']['comparable'])
        self.assertEqual(left, before_left)
        self.assertEqual(right, before_right)


if __name__ == '__main__':
    unittest.main()


class VisibleExplanationCompatibilityTests(unittest.TestCase):
    def test_fact_display_limit_does_not_discard_supported_rows(self):
        manifest, answers, receipt = fixture(True)
        question = manifest['questions'][0]
        answer = answers[question['id']]
        answer['items'] = [dict(copy.deepcopy(answer['items'][0]), name=f'Synthetic customer {i}')
                           for i in range(question['max_items'] + 1)]
        before = copy.deepcopy(answer)
        record = sa.build_observations(manifest, answers, receipt)['observations'][0]
        self.assertEqual(record['answer'], before)
        self.assertEqual(sa.validate_observation(record), record)
        answer['items'][-1]['evidence_ids'] = ['missing']
        with self.assertRaisesRegex(ValueError, 'evidence binding'):
            sa.validate_content(answer, question, manifest['profile']['as_of'])

    def test_nested_explanation_lengths_are_not_acceptance_limits(self):
        manifest, answers, receipt = fixture()
        answer = next(iter(answers.values()))
        answer['metrics'] = [dict(metric_id='custom.synthetic', value=1, unit='ratio',
            currency=None, unit_detail='口径说明。' * 100, definition='定义。' * 200,
            period_start=None, period_end=None, basis='current', evidence_ids=['e1'])]
        answer['evidence'][0]['claim'] = '有据可查的公开解释。' * 150
        before = copy.deepcopy(answer)
        record = sa.build_observations(manifest, answers, receipt)['observations'][0]
        self.assertEqual(record['answer'], before)
        self.assertEqual(sa.validate_observation(record), record)

    def test_forward_period_is_distinct_from_future_information(self):
        manifest, answers, receipt = fixture()
        question = manifest['questions'][0]
        answer = answers[question['id']]
        answer.update(basis='forward', period_start='2027-01-01', period_end='2027-12-31')
        before = copy.deepcopy(answer)
        sa.validate_content(answer, question, '2026-09-22')
        self.assertEqual(answer, before)
        record = sa.build_observations(manifest, answers, receipt)['observations'][0]
        self.assertEqual(sa.validate_observation(record)['answer'], before)
        for fault in ('actual', 'future_publication', 'future_information'):
            bad = copy.deepcopy(answer)
            if fault == 'actual':
                bad['basis'] = 'current'
            elif fault == 'future_publication':
                bad['evidence'][0]['published_at'] = '2027-01-01'
            else:
                bad['information_as_of'] = '2027-01-01'
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                sa.validate_content(bad, question, '2026-09-22')

    def test_long_and_extended_visible_explanation_preserves_raw_observation(self):
        manifest, answers, receipt = fixture()
        answer = next(iter(answers.values()))
        answer.update(
            summary="公开业务理由。" * 160,
            confidence_rationale={
                "text": "The evidence is partial.",
                "limitations": ["Synthetic example"],
            },
        )
        raw = copy.deepcopy(answer)
        record = sa.build_observations(manifest, answers, receipt)["observations"][0]
        self.assertEqual(record["answer"], raw)
        self.assertEqual(sa.validate_observation(record), record)

    def test_historical_answer_schema_is_compatibly_read_without_rewriting_it(self):
        manifest, answers, _ = fixture()
        answer = next(iter(answers.values()))
        old = sa.read_resource(ROOT / "schemas/answer-content.schema.json")
        old["properties"]["summary"]["maxLength"] = 800
        old["additionalProperties"] = False
        before = copy.deepcopy(old)
        answer.update(summary="公开业务理由。" * 160, confidence_rationale="Business rationale")
        sa.validate_content(
            answer, manifest["questions"][0], manifest["profile"]["as_of"], answer_schema=old
        )
        self.assertEqual(old, before)

    def test_visible_extensions_do_not_hide_actual_private_or_subject_conflicts(self):
        for fault in ("private", "entity"):
            manifest, answers, receipt = fixture()
            answer = next(iter(answers.values()))
            answer["confidence_rationale"] = (
                {"thinking_content": "SYNTHETIC_PRIVATE"}
                if fault == "private"
                else "Business rationale"
            )
            if fault == "entity":
                answer["entity_id"] = "A_DIFFERENT_ISSUER"
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                sa.build_observations(manifest, answers, receipt)
