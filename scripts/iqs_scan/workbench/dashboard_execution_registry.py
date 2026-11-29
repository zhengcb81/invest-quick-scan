"""Frozen registered-bundle inputs for an execution view."""

from __future__ import annotations

from copy import deepcopy
import re

from .dashboard_errors import DashboardExecutionError


class ExecutionBundleRegistry:
    __slots__ = ("__entries",)

    def __init__(self, bundles):
        if not isinstance(bundles, dict):
            raise DashboardExecutionError("execution_config_invalid", "bundles必须是对象")
        self.__entries = deepcopy(bundles)

    def __contains__(self, bundle_id):
        return bundle_id in self.__entries

    def snapshot(self):
        return deepcopy(self.__entries)

    def bundle(self, bundle_id):
        return deepcopy(self.__entries.get(bundle_id))

    def select(self, payload, *, launching=False, recovery=False):
        if not isinstance(payload, dict) or set(payload) - ({"bundle_id", "entity_id", "preview_id"} if launching else {"bundle_id", "entity_id"}):
            raise DashboardExecutionError("selection_invalid", "只允许选择已注册的公司和执行包")
        bundle_id = payload.get("bundle_id")
        bundles = self.__entries
        if bundle_id is None:
            choices = [key for key, bundle in bundles.items() if bundle.get("entity_id") == payload.get("entity_id")]
            if len(choices) != 1:
                raise DashboardExecutionError("bundle_selection_required", "该公司需要选择一个已配置执行包", 409)
            bundle_id = choices[0]
        if not isinstance(bundle_id, str) or re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", bundle_id) is None or bundle_id not in bundles:
            raise DashboardExecutionError("bundle_unknown", "未注册的执行包", 404)
        bundle = bundles[bundle_id]
        if not isinstance(bundle, dict) or payload.get("entity_id", bundle.get("entity_id")) != bundle.get("entity_id"):
            raise DashboardExecutionError("entity_mismatch", "公司身份与执行包不一致", 409)
        if not recovery and 'work_lease_seconds' in bundle and (type(bundle['work_lease_seconds']) is not int
                or not 1 <= bundle['work_lease_seconds'] <= 86400):
            raise DashboardExecutionError('invalid_work_lease', '新工作租约须为1至86400整秒；不更新已有租约。')
        return bundle_id, deepcopy(bundle)
