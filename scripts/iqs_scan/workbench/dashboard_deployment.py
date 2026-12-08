"""Compose immutable workbench registrations with an owned native runtime."""

from __future__ import annotations

import threading
from copy import deepcopy
from functools import partial
from pathlib import Path
from typing import Any

from ..execution.api import provider_credential_presence
from .dashboard_batches import BatchGateway
from .dashboard_configuration import ProductError
from .dashboard_delivery_jobs import (
    LEGACY_DEPLOYMENT_PROFILE,
    PREVIOUS_DEPLOYMENT_PROFILE,
    STABLE_DEPLOYMENT_PROFILE,
    DeliveryJobs,
    delivery_deployment_fingerprint,
)
from .dashboard_execution import ExecutionGateway
from .dashboard_import_delivery import deliver_scope
from .dashboard_job_facade import OwnerJobFacade
from .dashboard_jobs import DEFAULT_RECORD_LOCK_TIMEOUT_SECONDS, PreparationJobs
from .dashboard_owner import OwnerGateway
from .dashboard_prepare import PrepareGateway
from .dashboard_request_ports import (
    DiagnosticPorts,
    ExecutionPorts,
    OwnerPorts,
    RequestPorts,
    WorkPorts,
)
from .dashboard_return_bridge import ReturnBridge


def _configuration_without_registries(config):
    return {key: value for key, value in config.items() if key not in {"execution_bundles", "import_bundles"}}


def _contains_registrations(current, candidate):
    return all(
        all(candidate[registry].get(name) == row for name, row in current[registry].items())
        for registry in ("execution_bundles", "import_bundles")
    )


class _DeploymentRuntime:
    """One set of native coordinators, locks and process handles for one active deployment."""

    def __init__(self, root, config, *, owner_factory, execution_factory, prepare_factory, on_prepared):
        self.__root = root
        self.__settings = deepcopy(_configuration_without_registries(config))
        self.__execution_bundles = deepcopy(config["execution_bundles"])
        self.__state_root = Path(self.__settings["state_root"])
        self.__owner_factory = owner_factory
        self.__execution_factory = execution_factory
        self.__prepare_factory = prepare_factory
        self.__on_prepared = on_prepared
        self.__execution: ExecutionGateway | None = None
        self.__prepare: PrepareGateway | None = None
        self.__batch: BatchGateway | None = None
        self.__jobs: PreparationJobs | None = None
        self.__delivery: DeliveryJobs | None = None
        self.__lock = threading.RLock()

    def execution(self) -> ExecutionGateway:
        with self.__lock:
            if self.__execution is None:
                factory = self.__execution_factory or ExecutionGateway
                config = deepcopy({
                    **self.__settings, "iqs_root": str(self.__root),
                    "execution_bundles": self.__execution_bundles,
                })
                config["bundles"] = config["execution_bundles"]
                self.__execution = factory(config)
            return self.__execution

    def publish_execution_bundles(self, bundles):
        with self.__lock:
            if self.__execution_bundles == bundles:
                return
            detached = deepcopy(bundles)
            if self.__execution is not None:
                self.__execution.replace_registered_bundles(detached)
            self.__execution_bundles = detached

    def preparer(self) -> PrepareGateway:
        with self.__lock:
            if self.__prepare is None:
                self.__prepare = (self.__prepare_factory or PrepareGateway)(
                    {**deepcopy(self.__settings), "iqs_root": str(self.__root)}
                )
            return self.__prepare

    def batches(self) -> BatchGateway:
        with self.__lock:
            if self.__batch is None:
                self.__batch = BatchGateway(
                    self.execution(), self.__state_root / "batches",
                    max_concurrency=self.__settings["batch"].get("max_concurrency", 1),
                    diagnostic_root=self.__state_root,
                )
            return self.__batch

    def preparation_jobs(self) -> PreparationJobs:
        with self.__lock:
            if self.__jobs is None:
                self.__jobs = PreparationJobs(
                    self.preparer(), self.__state_root / "preparation-jobs",
                    partial(self.__on_prepared, deployment=deepcopy(self.__settings)),
                    diagnostic_root=self.__state_root,
                    record_lock_timeout_seconds=self.__settings["prepare"].get(
                        "record_lock_timeout_seconds", DEFAULT_RECORD_LOCK_TIMEOUT_SECONDS,
                    ),
                )
            return self.__jobs

    def delivery_jobs(self) -> DeliveryJobs:
        with self.__lock:
            if self.__delivery is None:
                digest = delivery_deployment_fingerprint({**self.__settings, "iqs_root": str(self.__root)})
                previous = {
                    profile: delivery_deployment_fingerprint(self.__settings, profile=profile)
                    for profile in (LEGACY_DEPLOYMENT_PROFILE, PREVIOUS_DEPLOYMENT_PROFILE)
                }
                # Receiver identity is stable across registrations. A request's
                # registered-import view is separately owned by its generation.
                receiver = self._receiver({})
                execution = self.execution()
                self.__delivery = DeliveryJobs(
                    execution, self.__state_root / "delivery-jobs", digest,
                    self._deliver_with(execution), self._read_batch, fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,
                    deployment_fingerprints=previous, receiver_status=receiver.status,
                    diagnostic_root=self.__state_root,
                )
            return self.__delivery

    def _receiver(self, bundles):
        return _owner_gateway(self.__owner_factory, self.__root, self.__settings, bundles)

    def _deliver_with(self, execution):
        return partial(deliver_scope, execution=execution, receiver=self._receiver,
                       workspace=self.__settings["workspace_root"], diagnostic_root=self.__state_root)

    def delivery_request(self, execution):
        return self.delivery_jobs().for_request(execution, self._deliver_with(execution))

    def _read_batch(self, batch_id):
        return self.batches().get(batch_id)

    def close_batch(self):
        with self.__lock:
            batch = self.__batch
        if batch is not None:
            batch.close()

    def assert_inactive(self, current_config, next_config):
        with self.__lock:
            execution = self.__execution
            if execution is None and ExecutionGateway.has_records(self.__state_root):
                execution = self.execution()
            if self.__jobs is None and PreparationJobs.has_records(self.__state_root / "preparation-jobs"):
                self.preparation_jobs()
            if self.__delivery is None and DeliveryJobs.has_records(self.__state_root / "delivery-jobs"):
                self.delivery_jobs()
            if self.__batch is None and BatchGateway.has_records(self.__state_root / "batches"):
                self.batches()
            if execution is not None:
                refs = execution.active_references() if hasattr(execution, "active_references") else execution.tasks(
                    inspect_owner=False, limit=2000,
                )
                if any(row.get("process_state") in {"running", "starting", "needs_original_inspection"}
                       for row in refs.get("items", refs.get("tasks", []))):
                    raise ProductError("execution_active", "运行期间不切换工作区；请等待当前公司安全结束。", 409)
            if self.__batch is not None and self.__batch.active():
                raise ProductError("batch_active", "批扫描尚未安全结束；先暂停并核对原任务。", 409)
            if self.__jobs is not None and self.__jobs.active():
                raise ProductError("preparation_active", "准备结果尚未处理；先查看或核对原准备记录。", 409)
            if self.__delivery is not None:
                target = None
                if (next_config is not None and next_config["state_root"] == current_config["state_root"]
                        and _contains_registrations(current_config, next_config)):
                    target = delivery_deployment_fingerprint({**next_config, "iqs_root": str(self.__root)})
                if self.__delivery.active(compatible_target_sha256=target):
                    raise ProductError(
                        "delivery_active", "交付仍在运行或目标将变化；请等当前操作结束或保留原接收设置。", 409,
                    )


def _owner_gateway(factory, root, settings, bundles):
    config = {**deepcopy(settings), "iqs_root": str(root), "bundles": deepcopy(bundles)}
    return (factory or OwnerGateway)(config)


class DashboardDeployment:
    """One captured configuration and its request-facing views."""

    def __init__(self, root, config, runtime: _DeploymentRuntime, *, owner_factory, return_bridge_factory):
        self.__root = root
        self.__config = deepcopy(config)
        self.__runtime = runtime
        self.__owner_factory = owner_factory
        self.__return_bridge_factory = return_bridge_factory
        self.__owner = self.__return_bridge = None
        self.__request_execution = None
        self.__lock = threading.RLock()

    @classmethod
    def create(cls, root, config, *, owner_factory, execution_factory, prepare_factory,
               return_bridge_factory, on_prepared):
        runtime = _DeploymentRuntime(
            root, config, owner_factory=owner_factory, execution_factory=execution_factory,
            prepare_factory=prepare_factory, on_prepared=on_prepared,
        )
        return cls(root, config, runtime, owner_factory=owner_factory, return_bridge_factory=return_bridge_factory)

    def with_added_bundles(self, config) -> DashboardDeployment | None:
        if (_configuration_without_registries(self.__config) != _configuration_without_registries(config)
                or not _contains_registrations(self.__config, config)):
            return None
        self.__runtime.publish_execution_bundles(config["execution_bundles"])
        return DashboardDeployment(
            self.__root, config, self.__runtime, owner_factory=self.__owner_factory,
            return_bridge_factory=self.__return_bridge_factory,
        )

    def close_batch(self):
        self.__runtime.close_batch()

    def assert_inactive(self, next_config):
        self.__runtime.assert_inactive(self.__config, next_config)

    def gateway(self, kind: str) -> Any:
        if kind != "owner":
            return self.__runtime.execution()
        with self.__lock:
            if self.__owner is None:
                self.__owner = _owner_gateway(
                    self.__owner_factory, self.__root, self.__config, self.__config["import_bundles"],
                )
            return self.__owner

    def request_gateway(self, kind):
        if kind == "owner":
            return self.gateway(kind)
        with self.__lock:
            if self.__request_execution is None:
                gateway = self.__runtime.execution()
                bind = getattr(gateway, "bind_registered_bundles", None)
                self.__request_execution = bind(self.__config["execution_bundles"]) if bind else gateway
            return self.__request_execution

    def preparer(self):
        return self.__runtime.preparer()

    def preparation_jobs(self):
        return self.__runtime.preparation_jobs()

    def delivery_jobs(self):
        return self.__runtime.delivery_jobs()

    def delivery_request(self):
        return self.__runtime.delivery_request(self.request_gateway("execution"))

    def return_verifier(self):
        """CROSS-ID-DASHBOARD-RETURN: the dual-workspace identity verifier."""
        with self.__lock:
            if self.__return_bridge is None:
                self.__return_bridge = (self.__return_bridge_factory or ReturnBridge)(deepcopy(self.__config))
            return self.__return_bridge

    def request_ports(self, setup):
        """Compose the typed per-request capabilities for this deployment.

        Every owner/execution provider stays lazy: a read-only request such as
        the setup view must never construct a gateway it would not use.
        """
        owner = partial(self.request_gateway, "owner")
        return RequestPorts(
            owner=OwnerPorts(
                status=owner, search=owner, entity=owner, universe=owner,
                membership=owner, company_result=owner, import_apply=owner,
            ),
            execution=ExecutionPorts(
                read=partial(self.request_gateway, "execution"),
                write=partial(self.request_gateway, "execution"),
            ),
            work=WorkPorts(
                preparer=self.__runtime.preparer,
                preparation_jobs=self.__runtime.preparation_jobs,
                delivery_jobs=self.delivery_request,
                batches=self.__runtime.batches,
                job_facade=self.job_facade,
            ),
            diagnostics=DiagnosticPorts(
                return_verifier=self.return_verifier,
                credential_presence=partial(
                    provider_credential_presence, self.__root / "config/models.json"),
                setup=setup,
            ),
        )

    def job_facade(self):
        return OwnerJobFacade(
            Path(self.__config["state_root"]) / "owner-jobs",
            execution=partial(self.request_gateway, "execution"),
            preparation_jobs=self.__runtime.preparation_jobs,
            delivery_jobs=self.delivery_request,
            batches=self.__runtime.batches,
            universe_id=self.__config["universe_id"],
        )
