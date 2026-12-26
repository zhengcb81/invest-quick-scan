#!/usr/bin/env python3
"""Fast pre-push CI preflight for invest-quick-scan (~10s).

Usage:
    python scripts/ci_preflight.py
    python scripts/ci_preflight.py --install-hook
"""

from __future__ import annotations

import argparse
import ast
import re
import stat
import subprocess
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = REPO_ROOT / "scripts"

_WORKFLOW_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_./-])("
    r"(?:tests|scripts|tools)/[A-Za-z0-9_./-]+\.(?:py|json|yaml|yml)"
    r"|requirements(?:-[a-z0-9]+)?\.txt"
    r")(?![A-Za-z0-9_./-])"
)


def _module_exists(mod: str) -> bool:
    parts = mod.split(".")
    target = SRC_ROOT.joinpath(*parts)
    if target.with_suffix(".py").is_file():
        return True
    if target.is_dir() and ((target / "__init__.py").is_file() or any(target.glob("*.py"))):
        return True
    return False


def _iter_internal_imports(path: Path, pkg: str) -> list[str]:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == pkg or alias.name.startswith(pkg + "."):
                    found.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if node.module == pkg or node.module.startswith(pkg + "."):
                found.append(node.module)
    return found


def check_workflow_paths() -> list[str]:
    errors: list[str] = []
    wf_dir = REPO_ROOT / ".github" / "workflows"
    if not wf_dir.is_dir():
        return errors
    for wf in sorted(wf_dir.glob("*.y*ml")):
        rel = wf.relative_to(REPO_ROOT).as_posix()
        for lineno, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            for match in _WORKFLOW_PATH_RE.finditer(line):
                candidate = match.group(1)
                if any(tok in candidate for tok in ("$", "*", "{", "}")):
                    continue
                if not (REPO_ROOT / candidate).exists():
                    errors.append(f"{rel}:{lineno}: missing path '{candidate}'")
    return errors


def check_internal_imports() -> list[str]:
    errors: list[str] = []
    for root in (REPO_ROOT / "scripts", REPO_ROOT / "tests"):
        if not root.is_dir():
            continue
        for pf in sorted(root.rglob("*.py")):
            if "__pycache__" in pf.parts:
                continue
            for mod in _iter_internal_imports(pf, "iqs_scan"):
                if not _module_exists(mod):
                    errors.append(f"{pf.relative_to(REPO_ROOT).as_posix()}: broken import '{mod}'")
    return errors


def run_step(label: str, cmd: list[str]) -> bool:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=REPO_ROOT, check=False)
    dt = time.monotonic() - t0
    status = "PASS" if proc.returncode == 0 else f"FAIL (exit {proc.returncode})"
    print(f"[ci_preflight] {label}: {status} ({dt:.1f}s)", flush=True)
    return proc.returncode == 0


def install_hook() -> int:
    proc = subprocess.run(
        ["git", "rev-parse", "--git-path", "hooks/pre-push"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    hook_path = (
        Path(proc.stdout.strip())
        if proc.returncode == 0 and proc.stdout.strip()
        else REPO_ROOT / ".git" / "hooks" / "pre-push"
    )
    if not hook_path.is_absolute():
        hook_path = REPO_ROOT / hook_path
    hook_path.parent.mkdir(parents=True, exist_ok=True)
    fallback_py = sys.executable.replace("\\", "/")
    script = f"""#!/bin/sh
# Auto-installed by scripts/ci_preflight.py --install-hook
# Bypass in emergencies with: git push --no-verify
set -eu
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

pick_python() {{
  for cand in \\
    "$ROOT/.venv/Scripts/python.exe" \\
    "$ROOT/.venv/bin/python" \\
    "$(command -v python 2>/dev/null || true)" \\
    "$(command -v python3 2>/dev/null || true)" \\
    "{fallback_py}"
  do
    if [ -n "$cand" ] && [ -f "$cand" ] && "$cand" -B -c "import ruff, mypy" >/dev/null 2>&1; then
      printf '%s' "$cand"
      return 0
    fi
  done
  return 1
}}

PY="$(pick_python || true)"
if [ -z "$PY" ]; then
  printf '%s\\n' '[ci_preflight] No Python with ruff and mypy found. Install requirements-ci.txt.' >&2
  exit 1
fi

exec "$PY" -B scripts/ci_preflight.py
"""
    hook_path.write_text(script, encoding="utf-8", newline="\n")
    try:
        mode = hook_path.stat().st_mode
        hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        pass
    print(f"[ci_preflight] Installed pre-push hook at {hook_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--install-hook",
        action="store_true",
        help="Install local .git/hooks/pre-push hook pointing to this script.",
    )
    args = parser.parse_args(argv)
    if args.install_hook:
        return install_hook()

    ok = True
    wf_errors = check_workflow_paths()
    if wf_errors:
        print("[ci_preflight] Workflow path integrity: FAIL", file=sys.stderr)
        for err in wf_errors:
            print(f"  - {err}", file=sys.stderr)
        ok = False
    else:
        print("[ci_preflight] Workflow path integrity: PASS", flush=True)

    imp_errors = check_internal_imports()
    if imp_errors:
        print("[ci_preflight] Internal import integrity: FAIL", file=sys.stderr)
        for err in imp_errors:
            print(f"  - {err}", file=sys.stderr)
        ok = False
    else:
        print("[ci_preflight] Internal import integrity: PASS", flush=True)

    py = sys.executable
    ok = run_step("ruff", [py, "-B", "-m", "ruff", "check", "scripts", "tests"]) and ok
    ok = run_step("mypy (--platform linux)", [py, "-B", "-m", "mypy", "--platform", "linux", "scripts"]) and ok
    ok = (
        run_step(
            "pytest collect",
            [
                py,
                "-B",
                "-m",
                "pytest",
                "--collect-only",
                "-qq",
                "-m",
                "not live and not owner_assets and not windows_only",
                "tests",
            ],
        )
        and ok
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
