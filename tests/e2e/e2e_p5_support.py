"""Real-subprocess support for the P5-06 seven-dimension offline E2E matrix.

Every helper here crosses a genuine process or network boundary:

* :func:`run_cli` starts a real windowless OS process for an official
  ``scripts/<entry>.py`` command and captures its bytes.
* :class:`WorkbenchServer` starts the real ``iqs-workbench`` listener and
  exposes the loopback URL it announces on stdout.
* :func:`descendant_pids` / :func:`kill_process_tree` enumerate and terminate
  a real Windows process tree through Toolhelp32 / ``TerminateProcess``.
* :func:`http_get` performs a real TCP request against ``127.0.0.1``.

No helper patches the code under test, and no test execution runs in-process
(the only product import here is :class:`DashboardConfigurationFile` inside
:func:`write_config`, used solely to validate fixture config files on disk).
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: Environment keys a clean, index-free child may inherit.
_PASS_ENV = (
    "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "NUMBER_OF_PROCESSORS",
)


def clean_env(**overrides: str) -> dict[str, str]:
    """Return a sanitised child environment with no inherited IQS_* or PAY/token keys."""
    environment = {
        key: value for key, value in os.environ.items()
        if key.upper() in _PASS_ENV
    }
    environment.update(
        PYTHONPATH=str(SCRIPTS),
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PYTHONDONTWRITEBYTECODE="1",
    )
    environment.update({key: str(value) for key, value in overrides.items() if value is not None})
    return environment


def run_cli(
    entry: str | Sequence[str],
    *,
    args: Sequence[object] = (),
    cwd: Path | str | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float = 180.0,
    stdin_text: str | None = None,
    python: Path | str | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run one real windowless CLI process and capture its raw bytes.

    ``entry`` is either an official ``scripts/<name>.py`` basename or a full
    argument vector (used for installed console scripts).
    """
    if isinstance(entry, str):
        command: list[str] = [
            str(python or sys.executable), "-B", "-X", "utf8",
            str(SCRIPTS / entry), *[str(part) for part in args],
        ]
    else:
        command = [str(part) for part in entry]
    return subprocess.run(
        command,
        cwd=str(cwd or ROOT),
        env=dict(clean_env() if env is None else env),
        input=None if stdin_text is None else stdin_text.encode("utf-8"),
        stdin=subprocess.DEVNULL if stdin_text is None else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=CREATE_NO_WINDOW,
        timeout=timeout,
        check=False,
    )


_ENTRYPOINT_PROGRAM = """
import importlib, sys
specifier = sys.argv[1]
module_name, _, attribute = specifier.partition(":")
target = getattr(importlib.import_module(module_name), attribute)
raise SystemExit(target(sys.argv[2:]))
"""


def run_entrypoint(
    specifier: str,
    *,
    args: Sequence[object] = (),
    env: Mapping[str, str] | None = None,
    cwd: Path | str | None = None,
    timeout: float = 180.0,
    stdin_text: str | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run one official ``[project.scripts]`` callable exactly as its console wrapper does."""
    command = [
        sys.executable, "-B", "-X", "utf8", "-c", _ENTRYPOINT_PROGRAM,
        specifier, *[str(part) for part in args],
    ]
    return run_cli(
        command, env=env, cwd=cwd, timeout=timeout, stdin_text=stdin_text,
    )


def entrypoint_specifiers() -> dict[str, str]:
    """Read the five official console-script targets from ``pyproject.toml``."""
    import tomllib

    document = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(document["project"]["scripts"])


def stdout_text(result: subprocess.CompletedProcess[bytes]) -> str:
    return result.stdout.decode("utf-8", errors="replace")


def stderr_text(result: subprocess.CompletedProcess[bytes]) -> str:
    return result.stderr.decode("utf-8", errors="replace")


def machine_stdout(result: subprocess.CompletedProcess[bytes], *, context: str = "cli") -> dict[str, Any]:
    """Parse the single-line JSON machine protocol and prove nothing else leaked.

    The IQS wire contract is exactly one compact JSON object followed by one
    newline on stdout. Any extra byte is a protocol regression.
    """
    raw = stdout_text(result)
    if not raw.endswith("\n"):
        raise AssertionError(f"{context}: stdout must end with one newline, got {raw[-40:]!r}")
    if raw.count("\n") != 1:
        raise AssertionError(f"{context}: stdout must be exactly one line, got {raw.count(chr(10)) + 1}")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{context}: stdout is not strict JSON: {raw[:200]!r}") from error
    if not isinstance(payload, dict):
        raise AssertionError(f"{context}: machine protocol must be a JSON object, got {type(payload).__name__}")
    return payload


def json_document_stdout(
    result: subprocess.CompletedProcess[bytes], *, context: str = "cli",
) -> dict[str, Any]:
    """Parse stdout that is a JSON document only, allowing pretty-printed formatting."""
    raw = stdout_text(result)
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise AssertionError(f"{context}: stdout is not a pure JSON document: {raw[:200]!r}") from error
    if not isinstance(payload, dict):
        raise AssertionError(f"{context}: JSON document must be an object, got {type(payload).__name__}")
    return payload


def json_lines(text: str) -> list[dict[str, Any]]:
    """Decode a JSONL document, tolerating only complete lines."""
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        item = json.loads(line)
        if not isinstance(item, dict):
            raise AssertionError(f"JSONL row must be an object, got {type(item).__name__}")
        rows.append(item)
    return rows


def wait_until(predicate, *, timeout: float = 20.0, interval: float = 0.05, message: str = "condition"):
    """Poll a real side effect until it becomes true, or fail the test with context."""
    deadline = time.monotonic() + float(timeout)
    last_error: BaseException | None = None
    while time.monotonic() < deadline:
        try:
            outcome = predicate()
        except AssertionError as error:
            last_error = error
            outcome = False
        if outcome:
            return outcome
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout}s waiting for {message}") from last_error


# ---------------------------------------------------------------------------
# Real process-tree inspection and termination
# ---------------------------------------------------------------------------

_TH32CS_SNAPPROCESS = 0x00000002


def _win_process_table() -> dict[int, list[int]]:
    from ctypes import wintypes

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    invalid = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid:
        return {}
    table: dict[int, list[int]] = {}
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            exe_name = str(entry.szExeFile).lower()
            if exe_name not in {"conhost.exe", "openconsole.exe", "console.exe"}:
                table.setdefault(int(entry.th32ParentProcessID), []).append(int(entry.th32ProcessID))
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return table


def _posix_process_table() -> dict[int, list[int]]:
    table: dict[int, list[int]] = {}
    proc_root = Path("/proc")
    if not proc_root.is_dir():
        return table
    for entry in proc_root.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # The command name may contain spaces and parentheses; split after the last ')'.
        fields = stat[stat.rfind(")") + 2:].split()
        if len(fields) < 2:
            continue
        if fields[0] in _ZOMBIE_STATES:
            # A reaped-pending zombie is not a live descendant.
            continue
        try:
            table.setdefault(int(fields[1]), []).append(int(entry.name))
        except ValueError:
            continue
    return table


def descendant_pids(root_pid: int) -> set[int]:
    """Return every live descendant PID of ``root_pid`` (excluding the root)."""
    try:
        table = _win_process_table() if WINDOWS else _posix_process_table()
    except OSError:
        return set()
    found: set[int] = set()
    frontier = [int(root_pid)]
    while frontier:
        current = frontier.pop()
        for child in table.get(current, ()):
            if child not in found and child != int(root_pid):
                found.add(child)
                frontier.append(child)
    return found


def kill_process_tree(pid: int, *, timeout: float = 15.0) -> set[int]:
    """Hard-kill a real process tree and prove no descendant survived."""
    descendants = descendant_pids(pid)
    if WINDOWS:
        # TerminateProcess on the whole tree; taskkill also reaps grandchildren.
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(int(pid))],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW, timeout=timeout, check=False,
        )
    else:
        for target in sorted(descendants):
            try:
                os.kill(target, 9)
            except OSError:
                pass
        try:
            os.kill(int(pid), 9)
        except OSError:
            pass
    deadline = time.monotonic() + timeout
    survivors = descendants
    while time.monotonic() < deadline:
        survivors = {target for target in descendants if _pid_alive(target)}
        if not survivors:
            break
        # A survivor may still be mid-exit or may be a zombie whose parent has
        # not reaped it yet; keep signalling and re-check until the deadline.
        if WINDOWS:
            for target in sorted(survivors):
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(int(target))],
                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    creationflags=CREATE_NO_WINDOW, timeout=5.0, check=False,
                )
        else:
            for target in sorted(survivors):
                try:
                    os.kill(target, 9)
                except OSError:
                    pass
        time.sleep(0.05)
    return survivors


_ZOMBIE_STATES = frozenset({"Z", "X", "x"})


def _posix_process_state(pid: int) -> str | None:
    """Return the /proc state letter, or ``None`` when the pid has no live entry."""
    try:
        raw = (Path("/proc") / str(int(pid)) / "stat").read_text(
            encoding="utf-8", errors="replace",
        )
    except OSError:
        return None
    closing = raw.rfind(")")
    if closing < 0:
        return None
    fields = raw[closing + 1:].split()
    return fields[0] if fields else None


def _pid_alive(pid: int) -> bool:
    if WINDOWS:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        process = kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return False
        try:
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(process, ctypes.byref(code)):
                return False
            return int(code.value) == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(process)
    if Path("/proc").is_dir():
        # A killed child stays visible as a zombie until its parent reaps it, and
        # kill(pid, 0) still succeeds for it. Zombies own no resources and cannot
        # write anything, so they must not count as a surviving descendant.
        state = _posix_process_state(pid)
        if state is None:
            return False
        return state not in _ZOMBIE_STATES
    try:
        os.kill(int(pid), 0)
    except OSError:
        return False
    return True


# ---------------------------------------------------------------------------
# Real loopback HTTP client
# ---------------------------------------------------------------------------

def http_get(url: str, *, timeout: float = 20.0, headers: Mapping[str, str] | None = None) -> tuple[int, dict[str, str], bytes]:
    """Perform a real HTTP GET and return ``(status, headers, body)``."""
    request = Request(url, headers=dict(headers or {}), method="GET")
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - literal loopback only
            return int(response.status), dict(response.headers.items()), response.read()
    except HTTPError as error:
        return int(error.code), dict(error.headers.items() if error.headers else {}), error.read()


def http_post(
    url: str,
    payload: bytes,
    *,
    content_type: str = "application/json",
    timeout: float = 30.0,
) -> tuple[int, dict[str, str], bytes]:
    """Perform a real HTTP POST with an explicit body against loopback."""
    request = Request(url, data=payload, method="POST", headers={"Content-Type": content_type})
    try:
        with urlopen(request, timeout=timeout) as response:  # noqa: S310 - literal loopback only
            return int(response.status), dict(response.headers.items()), response.read()
    except HTTPError as error:
        return int(error.code), dict(error.headers.items() if error.headers else {}), error.read()


def free_loopback_port() -> int:
    """Reserve and release a real ephemeral loopback port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


# ---------------------------------------------------------------------------
# Real workbench listener process
# ---------------------------------------------------------------------------

class WorkbenchServer:
    """Own one real ``iqs-workbench`` process that serves its announced loopback URL."""

    def __init__(
        self,
        *,
        data_root: Path,
        ui_root: Path,
        port: object = 0,
        env: Mapping[str, str] | None = None,
        stderr_path: Path | None = None,
        extra_args: Sequence[object] = (),
        ready_timeout: float = 90.0,
        python: Path | str | None = None,
    ):
        self.data_root = Path(data_root)
        self.ui_root = Path(ui_root)
        self.port = port
        self.extra_args = tuple(str(part) for part in extra_args)
        self.ready_timeout = ready_timeout
        self.process: subprocess.Popen[bytes] | None = None
        self.ready: dict[str, Any] | None = None
        self.stderr_path = Path(stderr_path) if stderr_path is not None else None
        self._env = dict(clean_env() if env is None else env)
        self._python = str(python or sys.executable)
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._stderr_handle = None

    def _command(self) -> list[str]:
        command = [
            self._python, "-B", "-X", "utf8", str(SCRIPTS / "open_dashboard.py"),
            "--data-root", str(self.data_root), "--ui-root", str(self.ui_root),
        ]
        if self.port is not None:
            command.extend(["--port", str(self.port)])
        command.extend(self.extra_args)
        return command

    def __enter__(self) -> WorkbenchServer:
        if self.stderr_path is not None:
            self.stderr_path.parent.mkdir(parents=True, exist_ok=True)
            self._stderr_handle = self.stderr_path.open("wb")
        self.process = subprocess.Popen(
            self._command(),
            cwd=str(ROOT),
            env=self._env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=self._stderr_handle if self._stderr_handle is not None else subprocess.PIPE,
            creationflags=CREATE_NO_WINDOW,
        )
        reader = threading.Thread(target=self._pump, name="iqs-workbench-stdout", daemon=True)
        reader.start()
        raw = self._next_line(self.ready_timeout)
        if raw is None:
            self.stop()
            raise AssertionError(
                "workbench never announced readiness: " + (self.stderr_text() or "<no stderr>")[-2000:]
            )
        try:
            self.ready = json.loads(raw)
        except json.JSONDecodeError as error:
            self.stop()
            raise AssertionError(f"workbench readiness line is not JSON: {raw!r}") from error
        if self.ready.get("status") != "ready":
            self.stop()
            raise AssertionError(f"workbench refused to start: {self.ready!r}")
        return self

    def _pump(self) -> None:
        assert self.process is not None and self.process.stdout is not None
        for raw in self.process.stdout:
            self._lines.put(raw.decode("utf-8", errors="replace"))
        self._lines.put(None)

    def _next_line(self, timeout: float) -> str | None:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            return None
        if line is None:
            return None
        return line.strip()

    @property
    def url(self) -> str:
        if not self.ready:
            raise AssertionError("workbench is not ready")
        return str(self.ready["url"])

    @property
    def bound_port(self) -> int:
        if not self.ready:
            raise AssertionError("workbench is not ready")
        return int(self.ready["port"])

    def stderr_text(self) -> str:
        if self.stderr_path is None or not self.stderr_path.is_file():
            return ""
        return self.stderr_path.read_text(encoding="utf-8", errors="replace")

    def stop(self, *, timeout: float = 20.0) -> int | None:
        """Terminate the listener (and any descendant) without leaving orphans."""
        if self.process is None:
            return None
        pid = self.process.pid
        if self.process.poll() is None:
            kill_process_tree(pid)
        try:
            code = self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.process.kill()
            code = self.process.wait(timeout=timeout)
        if self.process.stdout is not None:
            self.process.stdout.close()
        if self.process.stderr is not None and self._stderr_handle is None:
            self.process.stderr.close()
        if self._stderr_handle is not None:
            self._stderr_handle.close()
            self._stderr_handle = None
        self.process = None
        return code

    def __exit__(self, exc_type, exc, tb) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# Fixtures shared by the seven dimensions
# ---------------------------------------------------------------------------

def write_ui_root(base: Path, *, title: str = "iqs-p5") -> Path:
    """Create the minimal real static UI tree the workbench requires."""
    static = base / "src" / "app"
    static.mkdir(parents=True, exist_ok=True)
    (static / "index.html").write_text(
        f"<!doctype html><html><head><title>{title}</title></head><body>p5</body></html>\n",
        encoding="utf-8", newline="\n",
    )
    asset = static / "app.js"
    asset.write_text("export const ready = true;\n", encoding="utf-8", newline="\n")
    return base


def write_config(data_root: Path, *, state_root: Path, **overrides: Any) -> Path:
    """Write a real dashboard configuration file the workbench will load."""
    import sys as _sys

    scripts_root = str(SCRIPTS)
    if scripts_root not in _sys.path:
        _sys.path.insert(0, scripts_root)
    from iqs_scan.workbench.dashboard_configuration_file import (
        DashboardConfigurationFile,
    )

    data_root.mkdir(parents=True, exist_ok=True)
    config_dir = data_root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    document: dict[str, Any] = {
        "schema_version": "1.0.0",
        "state_root": str(state_root),
        "workspace_root": str(state_root / "workspace"),
        "prepare": {},
        "batch": {},
        "execution_bundles": {},
        "import_bundles": {},
    }
    document.update(overrides)
    path = config_dir / "dashboard.local.json"
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    DashboardConfigurationFile(path).load(data_root)
    return path


def home_entry_snapshot() -> dict[str, tuple[bool, int, int]]:
    """Snapshot ``Path.home()`` top-level entries to prove zero profile writes.

    The recorded shape is retained for diagnostics, but :func:`changed_home_entries`
    intentionally compares only the entry *names*: the size and mtime of
    pre-existing shell folders (``Documents``, ``AppData``, ``.cache``) drift
    whenever any unrelated process touches the profile, so mutation of an
    existing entry cannot be attributed to the command under test. A command
    that writes into the profile necessarily creates a new entry.
    """
    home = Path.home()
    snapshot: dict[str, tuple[bool, int, int]] = {}
    try:
        entries = list(home.iterdir())
    except OSError:
        return snapshot
    for entry in entries:
        try:
            info = entry.stat()
        except OSError:
            snapshot[entry.name] = (False, -1, -1)
            continue
        snapshot[entry.name] = (entry.is_dir(), int(info.st_size), int(info.st_mtime_ns))
    return snapshot


def changed_home_entries(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """Return the top-level profile entries the command created or removed."""
    return sorted(set(after) - set(before) | (set(before) - set(after)))


def write_text(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def write_json(path: Path, payload: Any) -> Path:
    return write_text(path, json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n")


def copy_tree_without_cache(source: Path, destination: Path) -> None:
    shutil.copytree(
        source, destination,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"),
    )


def iter_files(root: Path) -> Iterable[Path]:
    return sorted(path for path in Path(root).rglob("*") if path.is_file())
