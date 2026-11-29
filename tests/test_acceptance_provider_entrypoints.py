"""Published acceptance/provider commands bind an explicit, callable owner."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
ENTRIES = [
    ("acceptance", "g0_candidate_manifest"),
    ("acceptance", "observation_import_preflight"),
    ("acceptance", "parallel_handoff_cli"),
    ("acceptance", "stockwiki_g2b_acceptance"),
    ("acceptance", "verified_evidence_audit"),
    ("providers", "model_policy"),
]
CHECK_ENTRY = """
from importlib import import_module
import sys

scripts, owner, name = sys.argv[1:]
sys.path.insert(0, scripts)
entry = import_module(name)
implementation = import_module("iqs_scan." + owner + "." + name)
assert entry is not implementation, "legacy module was replaced: " + name
assert entry.main is implementation.main
"""


@pytest.mark.parametrize(("owner", "name"), ENTRIES)
def test_published_file_keeps_its_declared_acceptance_owner(tmp_path, owner, name):
    kwargs = {
        "cwd": tmp_path,
        "env": {**os.environ, "IQS_FEEDBACK_RUNS_ROOT": str(tmp_path / "runs")},
        "text": True, "encoding": "utf-8", "capture_output": True, "timeout": 25,
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0), "check": False,
    }
    file = ROOT / "scripts" / (name + ".py")
    help_run = subprocess.run([sys.executable, "-B", "-X", "utf8", str(file), "--help"], **kwargs)
    assert help_run.returncode == 0, help_run.stderr
    assert "usage:" in help_run.stdout
    assert not (tmp_path / "runs").exists()

    binding = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", CHECK_ENTRY, str(file.parent), owner, name],
        **kwargs,
    )
    assert binding.returncode == 0, binding.stderr
