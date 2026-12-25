"""IQS-G05 regression: a pure list of registered lens ids selects research lenses.

Owner ruling (2026-12-02, card g8-iqs-lens-routing.md): selecting a lens is a
user policy request, so ``enabled_lenses`` accepts a bare list of registered
lens ids without any ``{actor, reason, valid_until}`` authorization object.
Legacy approval mappings and frozen historical decisions keep their original
read-back semantics. Only ``scripts/iqs_scan/questions/routing.py`` changed.
"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

# Shares the offline 48-module package fixture.
from test_routing import RoutingFixture  # noqa: E402

from iqs_scan.questions import module_registry as registry  # noqa: E402
from iqs_scan.questions import question_sets as qs  # noqa: E402
from iqs_scan.questions import routing  # noqa: E402


class RegisteredLensSelectionTests(RoutingFixture):
    """Register real lens modules in the temporary package, then route."""

    def register_lens(self, module_id, question_id):
        module = json.loads((self.root / "questions/industries/semiconductors.json")
                            .read_text(encoding="utf8"))
        question = copy.deepcopy(module["questions"][0])
        question.update(id=question_id, metric_id="score." + question_id.lower(), construct_id=None,
                        comparison_role="context", priority=1)
        module.update(module_id=module_id, version="1.0.0", kind="lenses",
                      name=f"Fixture lens {module_id}", applies_when="Explicit user lens",
                      questions=[question], dependencies=[], conflicts=[], introduced_in="1.0.0",
                      activation={"mode": "manual", "required_evidence": ["User request"],
                                  "exclude_when": [], "minimum_confidence": "high"})
        path = self.root / "questions/lenses" / f"{module_id}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(module), encoding="utf8")
        catalog_path = self.root / "questions/catalog.json"
        catalog = json.loads(catalog_path.read_text(encoding="utf8"))
        catalog["modules"].append({"id": module_id, "kind": "lenses", "name": f"Fixture lens {module_id}",
                                   "path": f"questions/lenses/{module_id}.json", "question_count": 1,
                                   "applies_when": "Explicit user lens"})
        catalog["version"] = "3.11.0"
        catalog_path.write_text(json.dumps(catalog), encoding="utf8")
        contexts_path = self.root / "questions/scoring-contexts.json"
        contexts = json.loads(contexts_path.read_text(encoding="utf8"))
        contexts.setdefault("lenses", {})[module_id] = f"Fixture {module_id} research perspective"
        contexts_path.write_text(json.dumps(contexts), encoding="utf8")

    def publish_with_lenses(self, lens_ids):
        policy = copy.deepcopy(self.policy)
        major, minor, _ = map(int, policy["router_version"].split("."))
        policy["router_version"] = f"{major}.{minor + 1}.0"
        for module_id in lens_ids:
            policy["rules"].append({"module_id": module_id, "axis": "lens", "predicate": "user_lens",
                "minimum_confidence": "high", "evidence_tags": ["user_request"], "excluded_tags": [],
                "mandatory_question_ids": []})
        policy["rules"].sort(key=lambda r: r["module_id"])
        self.package_id = registry.publish(root=self.root, renderer_version=qs.RENDERER_VERSION,
            router_version=policy["router_version"], renderer_rules_sha256=qs.renderer_rules_sha256(),
            routing_policy=policy, activate=False)["package_id"]
        self.policy = registry.load_routing_policy(self.package_id, root=self.root)

    def lens_item(self, decision, module_id):
        return next(d for d in decision["module_decisions"] if d["module_id"] == module_id)

    def test_bare_id_list_selects_lens_without_authorization_object(self):
        self.register_lens("fixture_lens", "FIXTURE_LENS_01")
        self.publish_with_lenses(["fixture_lens"])
        decision = self.route(self.normal() + [self.fact("fixture_lens")],
                              user_policy={"enabled_lenses": ["fixture_lens"]})
        item = self.lens_item(decision, "fixture_lens")
        self.assertEqual(item["decision"], "selected")
        self.assertEqual(item["basis"], "policy")
        self.assertEqual(item["confidence"], "high")
        self.assertEqual(item["reason_code"], "user_requested")
        self.assertNotIn("manual_override", item)
        self.assertEqual(item["sources"], [])
        self.assertEqual(decision["profile_context"]["investment_lenses"], ["fixture_lens"])
        self.assertEqual(decision["profile_context"]["lens_rationale"],
                         {"fixture_lens": "Explicit user lens request"})
        self.assertEqual(decision["status"], "resolved")
        self.assertEqual(decision["dispatch_plan"]["status"], "ready")
        # An empty list behaves like an empty policy.
        empty = self.route(self.normal() + [self.fact("fixture_lens")], user_policy={"enabled_lenses": []})
        self.assertEqual(empty["profile_context"]["investment_lenses"], [])
        # A fact or model return mentioning the lens never auto-selects it.
        unrequested = self.route(self.normal() + [self.fact("fixture_lens")])
        self.assertEqual(self.lens_item(unrequested, "fixture_lens")["reason_code"], "not_requested")
        self.assertNotIn("fixture_lens", self.selected(unrequested))

    def test_two_registered_lenses_generalize_and_duplicates_collapse(self):
        self.register_lens("fixture_lens", "FIXTURE_LENS_01")
        self.register_lens("lens_two", "FIXTURE_LENS_TWO_01")
        self.publish_with_lenses(["fixture_lens", "lens_two"])
        decision = self.route(self.normal(),
                              user_policy={"enabled_lenses": ["lens_two", "fixture_lens", "lens_two"]})
        self.assertEqual(decision["profile_context"]["investment_lenses"], ["fixture_lens", "lens_two"])
        entries = [d for d in decision["module_decisions"] if d["module_id"] in {"fixture_lens", "lens_two"}]
        self.assertEqual(len(entries), 2)
        self.assertEqual({d["module_id"] for d in entries}, {"fixture_lens", "lens_two"})
        for item in entries:
            self.assertEqual((item["decision"], item["basis"], item["reason_code"]),
                             ("selected", "policy", "user_requested"))
            self.assertNotIn("manual_override", item)

    def test_objective_classification_risk_coverage_and_question_set_unchanged(self):
        self.register_lens("fixture_lens", "FIXTURE_LENS_01")
        self.publish_with_lenses(["fixture_lens"])
        baseline = self.route(self.normal())
        with_lens = self.route(self.normal() + [self.fact("fixture_lens")],
                               user_policy={"enabled_lenses": ["fixture_lens"]})
        for key in ("company_type", "stage", "industry_modules", "overlays", "cycle_position"):
            self.assertEqual(baseline["profile_context"][key], with_lens["profile_context"][key])
        self.assertEqual(baseline["dispatch_plan"]["mandatory_question_ids"],
                         with_lens["dispatch_plan"]["mandatory_question_ids"])
        self.assertEqual(baseline["dispatch_plan"]["minimum_questions"],
                         with_lens["dispatch_plan"]["minimum_questions"])
        self.assertEqual(baseline["dispatch_plan"]["coverage_gaps"],
                         with_lens["dispatch_plan"]["coverage_gaps"])
        self.assertEqual(baseline["dispatch_plan"]["status"], with_lens["dispatch_plan"]["status"])
        self.assertEqual(sorted(set(baseline["dispatch_plan"]["eligible_module_ids"]) | {"fixture_lens"}),
                         with_lens["dispatch_plan"]["eligible_module_ids"])
        base_dir = self.root / "compose-base"
        lens_dir = self.root / "compose-lens"
        qs.compose_from_route(baseline, base_dir, now_utc=self.now,
                              expected_route_decision_id=baseline["decision_id"], root=self.root)
        lens_summary = qs.compose_from_route(with_lens, lens_dir, now_utc=self.now,
                                             expected_route_decision_id=with_lens["decision_id"],
                                             root=self.root)
        base_manifest = json.loads((base_dir / "manifest.json").read_text(encoding="utf8"))
        lens_manifest = json.loads((lens_dir / "manifest.json").read_text(encoding="utf8"))
        base_ids = {q["id"] for q in base_manifest["questions"]}
        lens_ids = {q["id"] for q in lens_manifest["questions"]}
        self.assertEqual(lens_ids - base_ids, {"FIXTURE_LENS_01"})
        self.assertEqual(lens_manifest["question_count"], base_manifest["question_count"] + 1)
        self.assertIn("fixture_lens", lens_summary["modules"])

    def test_bad_inputs_keep_specific_reasons(self):
        self.register_lens("fixture_lens", "FIXTURE_LENS_01")
        self.publish_with_lenses(["fixture_lens"])
        approval = {"actor": "fixture-user", "reason": "Explicit lens", "valid_until": "2026-09-21T00:00:00Z"}
        cases = [
            ({"enabled_lenses": ["ghost_lens"]}, "unknown user investment lens"),
            ({"enabled_lenses": ["bank"]}, "unknown user investment lens"),
            ({"enabled_lenses": [123]}, "user lens selection must be a registered lens id string"),
            ({"enabled_lenses": [""]}, "user lens selection must be a registered lens id string"),
            ({"enabled_lenses": "fixture_lens"},
             "enabled_lenses must be a list of registered lens ids or a legacy approval mapping"),
            ({"enabled_lenses": {"fixture_lens": {**approval, "module_id": "bank"}}},
             "lens approval must not override module identity or decision"),
        ]
        for user_policy, message in cases:
            with self.subTest(user_policy=user_policy):
                with self.assertRaisesRegex(ValueError, message):
                    self.route(self.normal(), user_policy=user_policy)

    def test_manual_override_keeps_precedence_over_list_selection(self):
        self.register_lens("fixture_lens", "FIXTURE_LENS_01")
        self.publish_with_lenses(["fixture_lens"])
        approval = {"actor": "fixture-user", "reason": "Explicit lens", "valid_until": "2026-09-21T00:00:00Z"}
        decision = self.route(self.normal(), user_policy={"enabled_lenses": ["fixture_lens"],
            "manual_overrides": [{"module_id": "fixture_lens", "decision": "selected", **approval}]})
        entries = [d for d in decision["module_decisions"] if d["module_id"] == "fixture_lens"]
        self.assertEqual(len(entries), 1)
        self.assertEqual((entries[0]["decision"], entries[0]["basis"], entries[0]["reason_code"]),
                         ("selected", "manual", "user_override"))
        self.assertEqual(entries[0]["manual_override"], approval)
        self.assertEqual(decision["profile_context"]["investment_lenses"], ["fixture_lens"])

    def test_legacy_approval_and_frozen_decisions_still_read_back(self):
        self.register_lens("fixture_lens", "FIXTURE_LENS_01")
        self.publish_with_lenses(["fixture_lens"])
        approval = {"actor": "fixture-user", "reason": "Explicit lens", "valid_until": "2026-09-21T00:00:00Z"}
        legacy = self.route(self.normal(), user_policy={"enabled_lenses": {"fixture_lens": approval}})
        legacy_item = self.lens_item(legacy, "fixture_lens")
        self.assertEqual((legacy_item["decision"], legacy_item["basis"]), ("selected", "manual"))
        self.assertEqual(legacy_item["manual_override"], approval)
        routing.validate_route_snapshot(legacy, root=self.root)
        routing.validate_recorded_route_execution(legacy, now_utc=self.now,
                                                  expected_decision_id=legacy["decision_id"], root=self.root)
        expired = json.loads(json.dumps(legacy))
        with self.assertRaisesRegex(ValueError, "manual route override expired at execution"):
            routing.validate_recorded_route_execution(expired, now_utc="2026-09-22T00:00:00Z", root=self.root)
        fresh = self.route(self.normal(), user_policy={"enabled_lenses": ["fixture_lens"]})
        fresh_item = self.lens_item(fresh, "fixture_lens")
        self.assertEqual((fresh_item["decision"], fresh_item["basis"], fresh_item["reason_code"]),
                         ("selected", "policy", "user_requested"))
        routing.validate_route_snapshot(fresh, root=self.root)
        routing.validate_route_for_execution(fresh, now_utc=self.now,
                                             expected_decision_id=fresh["decision_id"], root=self.root)
        with self.assertRaisesRegex(ValueError, "requires independently stored decision identity"):
            routing.validate_route_for_execution(fresh, now_utc=self.now, root=self.root)


if __name__ == "__main__":
    unittest.main()
