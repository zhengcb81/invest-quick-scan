"""Typed, strictly validated runtime settings for invest-quick-scan."""
from __future__ import annotations

import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

API_PROTOCOL = "iqs.settings-api/1.0.0"
DEFAULT_WORKBENCH_PORT = 8766
MIN_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS = 2.0

_ASCII_INT_RE = re.compile(r"[+-]?[0-9]+")
_ASCII_FLOAT_RE = re.compile(
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?",
)

PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL",
    "DEFAULT_WORKBENCH_PORT",
    "DEFAULT_SETTINGS",
    "IQSSettings",
    "load_settings",
})


def _validate_int(
    name: str,
    value: object,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer (bool rejected)")
    if min_value is not None and value < min_value:
        raise ValueError(f"{name} must be >= {min_value}")
    if max_value is not None and value > max_value:
        raise ValueError(f"{name} must be <= {max_value}")
    return value


def _validate_optional_int(
    name: str,
    value: object,
    *,
    min_value: int | None = None,
    max_value: int | None = None,
) -> int | None:
    if value is None:
        return None
    return _validate_int(name, value, min_value=min_value, max_value=max_value)


def _validate_float(
    name: str,
    value: object,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strictly_positive: bool = False,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number (bool rejected)")
    try:
        numeric = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} must be finite (overflow rejected)") from error
    if not math.isfinite(numeric):
        raise ValueError(f"{name} must be finite (NaN/Inf rejected)")
    if strictly_positive and numeric <= 0:
        raise ValueError(f"{name} must be > 0")
    if min_value is not None and numeric < min_value:
        raise ValueError(f"{name} must be >= {min_value}")
    if max_value is not None and numeric > max_value:
        raise ValueError(f"{name} must be <= {max_value}")
    return numeric


def _validate_optional_float(
    name: str,
    value: object,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strictly_positive: bool = False,
) -> float | None:
    if value is None:
        return None
    return _validate_float(
        name,
        value,
        min_value=min_value,
        max_value=max_value,
        strictly_positive=strictly_positive,
    )


def _validate_path_str(name: str, value: object) -> str:
    if not isinstance(value, str) or "\0" in value:
        raise ValueError(f"{name} must be a path string without NUL bytes")
    return value


def _validate_optional_nonempty_str(name: str, value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip() or "\0" in value:
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _read_raw_env(key: str, env: Mapping[str, str] | None) -> str | None:
    source = os.environ if env is None else env
    raw: object = source.get(key)
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise ValueError(f"{key} must be a string")
    return raw


def _parse_ascii_int(key: str, stripped: str) -> int:
    if _ASCII_INT_RE.fullmatch(stripped) is None:
        raise ValueError(f"{key} must be an integer")
    try:
        return int(stripped)
    except ValueError as error:
        raise ValueError(f"{key} must be an integer") from error


def _parse_ascii_float(key: str, stripped: str) -> float:
    if _ASCII_FLOAT_RE.fullmatch(stripped) is None:
        raise ValueError(f"{key} must be a finite number")
    try:
        return float(stripped)
    except (ValueError, OverflowError) as error:
        raise ValueError(f"{key} must be a finite number") from error


@dataclass(frozen=True, slots=True)
class IQSSettings:
    """Immutable, strictly validated runtime settings for IQS subsystems."""

    workbench_port: int = DEFAULT_WORKBENCH_PORT
    stockwiki_root: str = ""
    stockqa_root: str = ""
    ui_root: str = ""
    viewer_root: str = ""
    module_package_id: str | None = None

    dashboard_timeout_seconds: int = 60
    dashboard_timeout_seconds_max: int = 600
    owner_default_timeout_seconds: float = 30.0
    execution_call_timeout_seconds: float = 130.0
    prepare_snapshot_timeout_seconds: int = 60
    prepare_worker_timeout_seconds: int = 900
    prepare_native_timeout_seconds: int = 300
    record_lock_timeout_seconds: float = 10.0

    http_max_body_bytes: int = 128 * 1024 * 1024
    http_body_timeout_seconds: float = 60.0
    http_setup_upload_timeout_seconds: float | None = None
    http_max_json_depth: int = 512
    max_record_bytes: int = 16 * 1024 * 1024
    dashboard_setup_max_bytes: int | None = None

    runtime_log_max_bytes: int = 2 * 1024 * 1024
    runtime_log_backup_count: int = 2
    runtime_log_lock_timeout_seconds: float = 5.0

    thin_scan_source_summary_limit: int = 2400
    thin_scan_search_pool_size: int = 20
    thin_scan_search_sources_used: int = 5
    thin_scan_source_total_limit: int = 12000
    thin_scan_bank_max_tokens: int = 12000
    thin_scan_flat_max_tokens: int = 4096
    thin_scan_search_timeout_seconds: float = 30.0

    def __post_init__(self) -> None:
        _validate_int("workbench_port", self.workbench_port, min_value=0, max_value=65535)
        _validate_path_str("stockwiki_root", self.stockwiki_root)
        _validate_path_str("stockqa_root", self.stockqa_root)
        _validate_path_str("ui_root", self.ui_root)
        _validate_path_str("viewer_root", self.viewer_root)
        _validate_optional_nonempty_str("module_package_id", self.module_package_id)

        timeout_max = _validate_int(
            "dashboard_timeout_seconds_max", self.dashboard_timeout_seconds_max, min_value=1,
        )
        try:
            timeout_max_float = float(timeout_max)
        except OverflowError as error:
            raise ValueError("dashboard_timeout_seconds_max must fit in a finite float") from error
        if not math.isfinite(timeout_max_float):
            raise ValueError("dashboard_timeout_seconds_max must fit in a finite float")
        _validate_int(
            "dashboard_timeout_seconds",
            self.dashboard_timeout_seconds,
            min_value=1,
            max_value=timeout_max,
        )
        _validate_float(
            "owner_default_timeout_seconds",
            self.owner_default_timeout_seconds,
            min_value=1.0,
            max_value=timeout_max_float,
        )
        _validate_float(
            "execution_call_timeout_seconds",
            self.execution_call_timeout_seconds,
            strictly_positive=True,
        )
        _validate_int(
            "prepare_snapshot_timeout_seconds",
            self.prepare_snapshot_timeout_seconds,
            min_value=1,
        )
        worker = _validate_int(
            "prepare_worker_timeout_seconds",
            self.prepare_worker_timeout_seconds,
            min_value=60,
            max_value=3600,
        )
        native = _validate_int(
            "prepare_native_timeout_seconds",
            self.prepare_native_timeout_seconds,
            min_value=30,
            max_value=900,
        )
        if native > worker:
            raise ValueError("prepare_native_timeout_seconds must be <= prepare_worker_timeout_seconds")
        _validate_float(
            "record_lock_timeout_seconds",
            self.record_lock_timeout_seconds,
            min_value=0.0,
            max_value=timeout_max_float,
        )

        _validate_int("http_max_body_bytes", self.http_max_body_bytes, min_value=1)
        _validate_float(
            "http_body_timeout_seconds",
            self.http_body_timeout_seconds,
            strictly_positive=True,
        )
        _validate_optional_float(
            "http_setup_upload_timeout_seconds",
            self.http_setup_upload_timeout_seconds,
            strictly_positive=True,
        )
        _validate_int("http_max_json_depth", self.http_max_json_depth, min_value=1)
        _validate_int("max_record_bytes", self.max_record_bytes, min_value=1)
        _validate_optional_int(
            "dashboard_setup_max_bytes", self.dashboard_setup_max_bytes, min_value=1,
        )

        _validate_int("runtime_log_max_bytes", self.runtime_log_max_bytes, min_value=0)
        _validate_int("runtime_log_backup_count", self.runtime_log_backup_count, min_value=0)
        _validate_float(
            "runtime_log_lock_timeout_seconds",
            self.runtime_log_lock_timeout_seconds,
            min_value=MIN_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS,
        )

        _validate_int("thin_scan_source_summary_limit", self.thin_scan_source_summary_limit, min_value=1)
        _validate_int("thin_scan_search_pool_size", self.thin_scan_search_pool_size, min_value=1)
        _validate_int("thin_scan_search_sources_used", self.thin_scan_search_sources_used, min_value=1)
        _validate_int("thin_scan_source_total_limit", self.thin_scan_source_total_limit, min_value=1)
        _validate_int("thin_scan_bank_max_tokens", self.thin_scan_bank_max_tokens, min_value=1)
        _validate_int("thin_scan_flat_max_tokens", self.thin_scan_flat_max_tokens, min_value=1)
        _validate_float(
            "thin_scan_search_timeout_seconds",
            self.thin_scan_search_timeout_seconds,
            strictly_positive=True,
        )

    @staticmethod
    def read_env_str(
        key: str,
        default: str = "",
        *,
        env: Mapping[str, str] | None = None,
    ) -> str:
        raw = _read_raw_env(key, env)
        if raw is None:
            return _validate_path_str(key, default)
        return _validate_path_str(key, raw.strip())

    @staticmethod
    def read_env_optional_str(
        key: str,
        *,
        env: Mapping[str, str] | None = None,
    ) -> str | None:
        raw = _read_raw_env(key, env)
        if raw is None or not raw.strip():
            return None
        return _validate_optional_nonempty_str(key, raw)

    @staticmethod
    def read_env_int(
        key: str,
        default: int,
        *,
        min_value: int | None = None,
        max_value: int | None = None,
        env: Mapping[str, str] | None = None,
    ) -> int:
        raw = _read_raw_env(key, env)
        if raw is None or not raw.strip():
            return _validate_int(key, default, min_value=min_value, max_value=max_value)
        parsed = _parse_ascii_int(key, raw.strip())
        return _validate_int(key, parsed, min_value=min_value, max_value=max_value)

    @staticmethod
    def read_env_optional_int(
        key: str,
        *,
        min_value: int | None = None,
        max_value: int | None = None,
        env: Mapping[str, str] | None = None,
    ) -> int | None:
        raw = _read_raw_env(key, env)
        if raw is None:
            return None
        stripped = raw.strip()
        if not stripped:
            raise ValueError(f"{key} must be an integer")
        parsed = _parse_ascii_int(key, stripped)
        return _validate_int(key, parsed, min_value=min_value, max_value=max_value)

    @staticmethod
    def read_env_float(
        key: str,
        default: float,
        *,
        min_value: float | None = None,
        max_value: float | None = None,
        strictly_positive: bool = False,
        env: Mapping[str, str] | None = None,
    ) -> float:
        raw = _read_raw_env(key, env)
        if raw is None or not raw.strip():
            return _validate_float(
                key,
                default,
                min_value=min_value,
                max_value=max_value,
                strictly_positive=strictly_positive,
            )
        parsed = _parse_ascii_float(key, raw.strip())
        return _validate_float(
            key,
            parsed,
            min_value=min_value,
            max_value=max_value,
            strictly_positive=strictly_positive,
        )

    @staticmethod
    def read_env_optional_float(
        key: str,
        *,
        min_value: float | None = None,
        max_value: float | None = None,
        strictly_positive: bool = False,
        env: Mapping[str, str] | None = None,
    ) -> float | None:
        raw = _read_raw_env(key, env)
        if raw is None:
            return None
        stripped = raw.strip()
        if not stripped:
            raise ValueError(f"{key} must be a finite number")
        parsed = _parse_ascii_float(key, stripped)
        return _validate_float(
            key,
            parsed,
            min_value=min_value,
            max_value=max_value,
            strictly_positive=strictly_positive,
        )

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> IQSSettings:
        """Resolve validated runtime settings from defaults and explicit environment overrides."""
        return cls(
            workbench_port=cls.read_env_int(
                "IQS_WORKBENCH_PORT", DEFAULT_SETTINGS.workbench_port, min_value=0, max_value=65535, env=env,
            ),
            stockwiki_root=cls.read_env_str("IQS_STOCKWIKI_ROOT", "", env=env),
            stockqa_root=cls.read_env_str("IQS_STOCKQA_ROOT", "", env=env),
            ui_root=cls.read_env_str("IQS_UI_ROOT", "", env=env),
            viewer_root=cls.read_env_str("IQS_VIEWER_ROOT", "", env=env),
            module_package_id=cls.read_env_optional_str("IQS_MODULE_PACKAGE_ID", env=env),
            execution_call_timeout_seconds=cls.read_env_float(
                "IQS_EXECUTION_CALL_TIMEOUT_SECONDS",
                DEFAULT_SETTINGS.execution_call_timeout_seconds,
                strictly_positive=True,
                env=env,
            ),
            record_lock_timeout_seconds=cls.read_env_float(
                "IQS_RECORD_LOCK_TIMEOUT_SECONDS",
                DEFAULT_SETTINGS.record_lock_timeout_seconds,
                min_value=0.0,
                max_value=float(DEFAULT_SETTINGS.dashboard_timeout_seconds_max),
                env=env,
            ),
            http_max_body_bytes=cls.read_env_int(
                "IQS_DASHBOARD_MAX_BODY_BYTES",
                DEFAULT_SETTINGS.http_max_body_bytes,
                min_value=1,
                env=env,
            ),
            http_setup_upload_timeout_seconds=cls.read_env_optional_float(
                "IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS",
                strictly_positive=True,
                env=env,
            ),
            dashboard_setup_max_bytes=cls.read_env_optional_int(
                "IQS_DASHBOARD_SETUP_MAX_BYTES",
                min_value=1,
                env=env,
            ),
            runtime_log_max_bytes=cls.read_env_int(
                "IQS_RUNTIME_LOG_MAX_BYTES",
                DEFAULT_SETTINGS.runtime_log_max_bytes,
                min_value=0,
                env=env,
            ),
            runtime_log_backup_count=cls.read_env_int(
                "IQS_RUNTIME_LOG_BACKUP_COUNT",
                DEFAULT_SETTINGS.runtime_log_backup_count,
                min_value=0,
                env=env,
            ),
            runtime_log_lock_timeout_seconds=cls.read_env_float(
                "IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS",
                DEFAULT_SETTINGS.runtime_log_lock_timeout_seconds,
                min_value=MIN_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS,
                env=env,
            ),
        )


DEFAULT_SETTINGS = IQSSettings()


def load_settings(env: Mapping[str, str] | None = None) -> IQSSettings:
    """Load validated IQS runtime settings with optional explicit environment mapping."""
    return IQSSettings.from_env(env)
