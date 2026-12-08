"""Partition the approved IQS pytest inventory across runner jobs."""

from __future__ import annotations

import hashlib

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--iqs-shard-index", type=int, default=0)
    parser.addoption("--iqs-shard-count", type=int, default=1)


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    count = config.getoption("--iqs-shard-count")
    index = config.getoption("--iqs-shard-index")
    if count < 1 or not 0 <= index < count:
        raise pytest.UsageError("invalid IQS execution shard")
    if count == 1:
        return
    if config.getoption("collectonly"):
        raise pytest.UsageError("collect the complete IQS inventory independently of execution shards")

    own: list[pytest.Item] = []
    rest: list[pytest.Item] = []
    for item in items:
        digest = hashlib.sha256(item.nodeid.encode("utf-8")).digest()
        chosen = int.from_bytes(digest[:8], byteorder="big") % count
        (own if chosen == index else rest).append(item)

    items[:] = own
    config.hook.pytest_deselected(items=rest)
