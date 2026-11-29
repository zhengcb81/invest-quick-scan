
"""The published legacy files keep their own module identity and one native owner."""

import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
LEGACY_OPERATIONS = (
    ("c06_authority", "main"),
    ("dashboard_execution", "ExecutionGateway"),
    ("dashboard_http", "product_handler"),
    ("dashboard_prepare", "worker_main"),
    ("dashboard_service", "DashboardService"),
    ("open_dashboard", "main"),
    ("view_quick_scan", "main"),
)
CHECK_ENTRY = """
from importlib import import_module
import sys

scripts, name, operation = sys.argv[1:]
sys.path.insert(0, scripts)
entry = import_module(name)
owner = import_module("iqs_scan.workbench." + name)
assert entry is not owner and entry.__name__ == name, "legacy entry replaced its loaded module: " + name
assert getattr(entry, operation) is getattr(owner, operation)
"""


def invoke(tmp_path, *args):
    environment = dict(os.environ, IQS_FEEDBACK_RUNS_ROOT=str(tmp_path / "diagnostics"))
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *map(str, args)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )


@pytest.mark.parametrize(("name", "operation"), LEGACY_OPERATIONS)
def test_published_workbench_file_is_a_static_entrypoint(tmp_path, name, operation):
    result = invoke(tmp_path, "-I", "-c", CHECK_ENTRY, ROOT / "scripts", name, operation)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", ["c06_authority", "open_dashboard", "view_quick_scan"])
def test_published_legacy_help_requires_no_data_or_running_service(tmp_path, name):
    result = invoke(tmp_path, ROOT / f"scripts/{name}.py", "--help")
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout
    assert not (tmp_path / "diagnostics").exists()
