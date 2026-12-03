import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

worktree = Path.cwd()
sys.path.insert(0, str(worktree / "tests"))
from test_registered_lens_selection import RegisteredLensSelectionTests

fixture = RegisteredLensSelectionTests("test_two_registered_lenses_generalize_and_duplicates_collapse")
try:
    fixture.setUp()
    fixture.register_lens("fixture_lens", "FIXTURE_LENS_01")
    fixture.register_lens("lens_two", "FIXTURE_LENS_TWO_01")
    fixture.publish_with_lenses(["fixture_lens", "lens_two"])

    root = fixture.root
    shutil.copytree(worktree / "scripts/iqs_scan", root / "scripts/iqs_scan",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(worktree / "scripts/question_sets.py", root / "scripts/question_sets.py")
    shutil.copytree(worktree / "schemas", root / "schemas", dirs_exist_ok=True)
    root_release = root / "questions/releases"
    def snapshot():
        return {str(p.relative_to(root_release)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root_release.rglob("*") if p.is_file()}
    frozen = snapshot()
    facts = fixture.normal() + [fixture.fact("fixture_lens")]
    input_path = root / "verified.json"
    input_path.write_text(json.dumps({**fixture.identity, "verified_facts": facts}), encoding="utf8")
    cases = [
        ("explicit", {"enabled_lenses": ["lens_two", "fixture_lens", "lens_two"]}, ["fixture_lens", "lens_two"], 0, ""),
        ("legacy", {"enabled_lenses": {"fixture_lens": {
                "actor": "synthetic", "reason": "explicit", "valid_until": "2026-09-21T00:00:00Z"
            }}}, ["fixture_lens"], 0, ""),
        ("unrequested", {}, [], 0, ""),
        ("invalid", {"enabled_lenses": False}, [], 2, "must be a list"),
        ("non_lens", {"enabled_lenses": ["bank"]}, [], 2, "unknown user investment lens"),
        ("foreign_module", {"enabled_lenses": {"fixture_lens":
            {"actor": "synthetic", "reason": "explicit", "valid_until": "2026-09-21T00:00:00Z", "module_id": "bank"}}},
            [], 2, "must not override module identity"),
    ]
    env = {**os.environ, "RESEARCH_FEEDBACK_DIR": str(root / "feedback")}
    env.pop("RESEARCH_FEEDBACK_OUT", None)
    def cli(*args):
        return subprocess.run([sys.executable, "-B", "-I", "-c",
            "import sys,runpy;sys.path.insert(0,'scripts');runpy.run_path('scripts/question_sets.py',run_name='__main__')", *args],
            cwd=root, env=env, text=True, encoding="utf8", capture_output=True, timeout=95)
    result = {}
    for label, payload, expected, exit_code, detail in cases:
        policy = root / (label + "-policy.json")
        policy.write_text(json.dumps(payload), encoding="utf8")
        output = root / (label + "-decision.json")
        generated = cli("resolve-route", "--input", str(input_path),
                        "--module-package-id", fixture.package_id, "--user-policy", str(policy),
                        "--now-utc", fixture.now, "--output", str(output))
        assert generated.returncode == exit_code and detail in generated.stderr, (label, generated)
        result[label] = {"route": generated.returncode}
        if exit_code:
            assert not output.exists()
            continue
        decision = json.loads(output.read_bytes())
        assert decision["profile_context"]["investment_lenses"] == expected, label
        receipt_id = json.loads(generated.stdout)["decision_id"]
        assert receipt_id == decision["decision_id"]
        output_before = output.read_bytes()
        composed = cli("compose-route", "--route-decision", str(output), "--now-utc", fixture.now,
                       "--expected-route-decision-id", receipt_id, "--out-dir", str(root / (label + "-set")))
        assert composed.returncode == 0, (label, composed)
        manifest = json.loads((root / (label + "-set") / "manifest.json").read_bytes())
        question_ids = {q["id"] for q in manifest["questions"]}
        assert ("FIXTURE_LENS_01" in question_ids) == ("fixture_lens" in expected), label
        assert ("FIXTURE_LENS_TWO_01" in question_ids) == ("lens_two" in expected), label
        assert output.read_bytes() == output_before
        result[label].update({"compose": composed.returncode, "lenses": expected, "id": receipt_id})
    assert snapshot() == frozen and frozen
    print(json.dumps({"cases": result, "package_unchanged_files": len(frozen)}, ensure_ascii=True))
finally:
    testroot = getattr(fixture, "root", None)
    assert fixture.doCleanups(), "fixture cleanup failed"
    if testroot is not None:
        assert not testroot.exists()
    print("Independent native root removed.")
