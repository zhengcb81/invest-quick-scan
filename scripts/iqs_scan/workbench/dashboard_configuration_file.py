"""The Workbench's physical settings file and its compare-and-replace boundary."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets

from ..foundation.api import ControlBusyError, control_lock
from .dashboard_configuration import ProductError, validate_config
from .dashboard_json import decode_owner_json


@dataclass(frozen=True, slots=True)
class ConfigurationRevision:
    content: bytes
    exists: bool = True

    def document(self):
        if not self.exists:
            return {}
        return decode_owner_json(self.content.decode("utf-8-sig"))

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


class DashboardConfigurationFile:
    def __init__(self, path: Path):
        self.__path = path
        setting = os.environ.get("IQS_DASHBOARD_SETUP_MAX_BYTES")
        self.max_bytes = None
        if setting is not None:
            try:
                self.max_bytes = int(setting)
                if self.max_bytes <= 0:
                    raise ValueError("nonpositive byte budget")
            except ValueError as error:
                raise ProductError("invalid_setup_byte_budget",
                                   "IQS_DASHBOARD_SETUP_MAX_BYTES 必须为正整数字节数。") from error

    def _check_file_bytes(self, size):
        if self.max_bytes is not None and size > self.max_bytes:
            raise ProductError("setup_file_byte_budget_exceeded",
                               f"设置文件为 {size} 字节，超出配置的 {self.max_bytes} 字节读写预算。", 413)

    def read(self) -> ConfigurationRevision:
        try:
            stream = self.__path.open("rb")
        except FileNotFoundError:
            return ConfigurationRevision(b"", exists=False)
        with stream:
            if self.max_bytes is None:
                return ConfigurationRevision(stream.read())
            self._check_file_bytes(os.fstat(stream.fileno()).st_size)
            # Keep a concurrent in-place edit inside the same budget, even after fstat.
            content = bytearray()
            while chunk := stream.read(min(64 * 1024, self.max_bytes - len(content) + 1)):
                self._check_file_bytes(len(content) + len(chunk))
                content.extend(chunk)
            return ConfigurationRevision(bytes(content))

    def load(self, data_root: Path) -> dict:
        return validate_config(self.read().document(), data_root)

    def commit(self, config: dict, *, expected_sha256: str) -> ConfigurationRevision:
        try:
            text = json.dumps(config, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
            committed = ConfigurationRevision(text.replace("\n", os.linesep).encode("utf-8"))
        except (TypeError, ValueError) as error:
            raise ProductError("config_invalid_json", "设置必须能编码为有效的 UTF-8 JSON。") from error
        self._check_file_bytes(len(committed.content))
        self.__path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.__path.with_name(self.__path.name + ".lock")
        try:
            with control_lock(lock_path):
                current = self.read()
                # Only an absent file represents the initial empty SHA. An existing
                # zero-byte file may have appeared after the request read that SHA.
                if (current.exists and not current.content) or current.sha256 != expected_sha256:
                    raise ProductError(
                        "stale_setup", "连接配置已变化，请刷新重试；原准备不会重做。", 409,
                    )
                temporary = self.__path.with_name(self.__path.name + "." + secrets.token_hex(8) + ".tmp")
                try:
                    temporary.write_bytes(committed.content)
                    os.replace(temporary, self.__path)
                finally:
                    temporary.unlink(missing_ok=True)
        except ControlBusyError as error:
            raise ProductError(
                "setup_busy", "另一个服务正在保存连接，刷新后重试；原准备结果保留。", 409,
            ) from error
        return committed
