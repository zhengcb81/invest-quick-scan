"""Tests for the simplified direct ruff + mypy + pytest runner in scripts/ci_tests.py."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import ci_tests


def test_default_markexpr_matches_platform():
    assert ci_tests.default_markexpr("nt") == "not live and not owner_assets"
    assert ci_tests.default_markexpr("posix") == "not live and not owner_assets and not windows_only"


def test_build_commands_runs_direct_ruff_mypy_and_pytest_without_gate_ceremony(tmp_path):
    commands = ci_tests.build_commands(
        python_executable="python",
        markexpr="not live",
        output=tmp_path,
    )
    assert [step for step, _ in commands] == ["ruff", "mypy", "pytest"]

    ruff_cmd = commands[0][1]
    mypy_cmd = commands[1][1]
    pytest_cmd = commands[2][1]

    assert ruff_cmd == ["python", "-B", "-m", "ruff", "check", "scripts", "tests"]
    assert mypy_cmd == ["python", "-B", "-m", "mypy", "scripts"]
    assert "--warn-unused-ignores" not in mypy_cmd
    assert "pytest" in pytest_cmd
    assert "--junitxml" in pytest_cmd
    assert "tools.anti_trick_gate_spec.pytest_probe" not in pytest_cmd
    assert "tools.ci_test_shards" not in pytest_cmd


def test_ci_tests_does_not_block_on_dirty_checkout_or_reused_output_dir(tmp_path, monkeypatch):
    # Pre-populate an existing output directory with a stale file to verify reuse is allowed.
    output_dir = tmp_path / "existing-out"
    output_dir.mkdir()
    (output_dir / "pytest-junit.xml").write_text("<stale/>", encoding="utf-8")

    # Ensure git is never even invoked (no clean-checkout gate).
    recorded: list[tuple[list[str], Path]] = []

    def fake_run(cmd, *, cwd, env, stdin, creationflags, check):
        assert cmd[0] != "git", "ci_tests must not block on git status"
        assert env["PYTHONUTF8"] == "1"
        assert env["PYTHONDONTWRITEBYTECODE"] == "1"
        assert stdin is subprocess.DEVNULL
        assert check is False
        recorded.append((list(cmd), Path(cwd)))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ci_tests.subprocess, "run", fake_run)
    exit_code = ci_tests.main(["--output", str(output_dir), "--", "tests/test_ci_tests.py"])

    assert exit_code == 0
    assert len(recorded) == 3
    assert recorded[0][0][3:5] == ["ruff", "check"]
    assert recorded[1][0][3:4] == ["mypy"]
    assert recorded[2][0][-1] == "tests/test_ci_tests.py"


def test_ci_tests_stops_and_returns_first_failure_code(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        return SimpleNamespace(returncode=1 if "mypy" in cmd else 0)

    monkeypatch.setattr(ci_tests.subprocess, "run", fake_run)
    assert ci_tests.main([]) == 1
    assert len(calls) == 2
