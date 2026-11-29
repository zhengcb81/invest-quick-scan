"""The Workbench's physical settings file and its compare-and-replace boundary."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import secrets

from ..foundation.api import ControlBusyError, control_lock
from .dashboard_configuration import ProductError


@dataclass(frozen=True, slots=True)
class ConfigurationRevision:
    content: bytes

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.content).hexdigest()


class DashboardConfigurationFile:
    def __init__(self, path: Path):
        self.__path = path

    def read(self) -> ConfigurationRevision:
        content = self.__path.read_bytes() if self.__path.is_file() else b""
        return ConfigurationRevision(content)

    def commit(self, config: dict, *, expected_sha256: str) -> ConfigurationRevision:
        text = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
        committed = ConfigurationRevision(text.replace("\n", os.linesep).encode("utf-8"))
        self.__path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.__path.with_name(self.__path.name + ".lock")
        try:
            with control_lock(lock_path):
                if self.read().sha256 != expected_sha256:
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
