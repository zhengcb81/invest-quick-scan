"""Run IQS local/CI quality checks directly: ruff, mypy, and offline pytest."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from iqs_scan import REPO_ROOT

DEFAULT_RUFF_TARGETS: tuple[str, ...] = ("scripts", "tests")
DEFAULT_MYPY_TARGETS: tuple[str, ...] = ("scripts",)
DEFAULT_PYTEST_TARGETS: tuple[str, ...] = ("tests",)


def default_markexpr(platform_name: str | None = None) -> str:
    """Return the default offline pytest marker expression for the host platform."""
    active_platform = os.name if platform_name is None else platform_name
    if active_platform == "nt":
        return "not live and not owner_assets"
    return "not live and not owner_assets and not windows_only"


def build_commands(
    *,
    python_executable: str = sys.executable,
    skip_ruff: bool = False,
    skip_mypy: bool = False,
    skip_pytest: bool = False,
    markexpr: str | None = None,
    output: Path | None = None,
    pytest_args: Sequence[str] = (),
) -> list[tuple[str, list[str]]]:
    """Build direct ruff, mypy, and pytest commands without gate or shard ceremony."""
    commands: list[tuple[str, list[str]]] = []
    if not skip_ruff:
        commands.append(
            ("ruff", [python_executable, "-B", "-m", "ruff", "check", *DEFAULT_RUFF_TARGETS])
        )
    if not skip_mypy:
        commands.append(
            ("mypy", [python_executable, "-B", "-m", "mypy", *DEFAULT_MYPY_TARGETS])
        )
    if not skip_pytest:
        selected_marks = default_markexpr() if markexpr is None else markexpr
        pytest_cmd = [
            python_executable,
            "-B",
            "-m",
            "pytest",
            "--strict-markers",
            "-m",
            selected_marks,
        ]
        if output is not None:
            pytest_cmd.extend(("--junitxml", str(output / "pytest-junit.xml")))
        if pytest_args:
            pytest_cmd.extend(pytest_args)
        else:
            pytest_cmd.extend(DEFAULT_PYTEST_TARGETS)
        commands.append(("pytest", pytest_cmd))
    return commands


def run_checks(
    commands: Sequence[tuple[str, Sequence[str]]],
    *,
    cwd: Path = REPO_ROOT,
    output: Path | None = None,
) -> int:
    """Run each command in order and return the first non-zero exit code."""
    if output is not None:
        output.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    for _step, cmd in commands:
        completed = subprocess.run(
            list(cmd),
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
        if completed.returncode != 0:
            return int(completed.returncode)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-ruff", action="store_true", help="Skip ruff check.")
    parser.add_argument("--skip-mypy", action="store_true", help="Skip mypy type check.")
    parser.add_argument("--skip-pytest", action="store_true", help="Skip pytest run.")
    parser.add_argument(
        "-m",
        "--markexpr",
        default=None,
        help="Override the default offline pytest marker expression.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional directory for pytest JUnit XML output (existing directories are reused).",
    )
    parser.add_argument(
        "pytest_args",
        nargs=argparse.REMAINDER,
        help="Optional extra pytest targets or flags (prefix with --).",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    extra_pytest = list(args.pytest_args)
    if extra_pytest and extra_pytest[0] == "--":
        extra_pytest = extra_pytest[1:]
    output_dir = args.output.resolve() if args.output is not None else None
    commands = build_commands(
        skip_ruff=args.skip_ruff,
        skip_mypy=args.skip_mypy,
        skip_pytest=args.skip_pytest,
        markexpr=args.markexpr,
        output=output_dir,
        pytest_args=extra_pytest,
    )
    return run_checks(commands, cwd=REPO_ROOT, output=output_dir)


if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(main, stage="iqs.ci_tests"))
