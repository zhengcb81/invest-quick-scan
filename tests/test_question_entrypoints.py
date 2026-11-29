"""Native compatibility for supported IQS questions entrypoints."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]

LEGACY_IMPORTS = """
import importlib.abc
import importlib.machinery
import importlib.util
from pathlib import Path
import sys

scripts = Path(sys.argv[1])
sys.path.insert(0, str(scripts))

class StableEntry(importlib.machinery.SourceFileLoader):
    def exec_module(self, module):
        super().exec_module(module)
        if sys.modules[module.__name__] is not module:
            raise RuntimeError("legacy entry attempted to replace " + module.__name__)

class LegacyEntryGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname not in {"question_sets", "routing"}:
            return None
        filename = str(scripts / (fullname + ".py"))
        return importlib.util.spec_from_file_location(
            fullname, filename, loader=StableEntry(fullname, filename)
        )

sys.meta_path.insert(0, LegacyEntryGuard())
from importlib import import_module
entry = import_module(sys.argv[2])
from iqs_scan.questions import api

if entry.__name__ == "question_sets":
    from iqs_scan.questions import question_sets as composition
    assert entry.compose_from_route is api.compose_from_route
    assert entry.normalize is composition.normalize
    assert not hasattr(entry, "_selection_contract")
else:
    assert entry.resolve_route_decision is api.resolve_route_decision
    assert callable(entry.build_route_request)
    assert not hasattr(entry, "_utc")
"""


def run_python(tmp_path, *args):
    env = dict(os.environ, IQS_FEEDBACK_RUNS_ROOT=str(tmp_path / "diagnostics"))
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *map(str, args)],
        cwd=tmp_path,
        env=env,
        text=True,
        encoding="utf-8",
        capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=45,
        check=False,
    )


@pytest.mark.parametrize("module", ["question_sets", "routing"])
def test_question_entrypoints_keep_their_module_identity(tmp_path, module):
    completed = run_python(tmp_path, "-I", "-c", LEGACY_IMPORTS, ROOT / "scripts", module)
    assert completed.returncode == 0, completed.stderr


def test_documented_question_compose_cli_still_publishes_real_files(tmp_path):
    output = tmp_path / "composition"
    completed = run_python(
        tmp_path, ROOT / "scripts/question_sets.py", "compose",
        "--profile", ROOT / "examples/profile.json", "--mode", "quick",
        "--answer-format", "screening-1", "--out-dir", output,
    )
    assert completed.returncode == 0, completed.stderr
    manifest = json.loads((output / "manifest.json").read_bytes())
    assert manifest["answer_format"] == "screening-1"
    assert manifest["questions"]
    assert manifest["profile"]["ticker"] == "EXAMPLE"
    assert (output / "questions.json").is_file()
    assert not (tmp_path / "diagnostics").exists()
