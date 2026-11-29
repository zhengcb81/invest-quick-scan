"""Owner adapters for an exact workbench deployment."""

from __future__ import annotations

from copy import deepcopy
from functools import partial
from pathlib import Path
import threading

from .dashboard_configuration import ProductError
from .dashboard_job_facade import OwnerJobFacade
from .dashboard_request_context import RequestPorts


class DashboardDeployment:
    """Lazily compose the native owners once per deployment."""

    def __init__(self, root, config, *, owner_factory, execution_factory, prepare_factory,
                 return_bridge_factory, on_prepared, deliver_scope, resolve_batch):
        self.__root = root
        self.__config = deepcopy(config)
        self.__owner_factory = owner_factory
        self.__execution_factory = execution_factory
        self.__prepare_factory = prepare_factory
        self.__return_bridge_factory = return_bridge_factory
        self.__on_prepared = on_prepared
        self.__deliver_scope = deliver_scope
        self.__resolve_batch = resolve_batch
        self.__owner = self.__execution = self.__return_bridge = None
        self.__prepare = self.__batch = self.__jobs = self.__delivery = None
        self.__lock = threading.RLock()

    def with_added_bundles(self, config):
        with self.__lock:
            current = DashboardDeployment(
                self.__root, config, owner_factory=self.__owner_factory,
                execution_factory=self.__execution_factory, prepare_factory=self.__prepare_factory,
                return_bridge_factory=self.__return_bridge_factory, on_prepared=self.__on_prepared,
                deliver_scope=self.__deliver_scope, resolve_batch=self.__resolve_batch,
            )
            if self.__execution is not None and self.__config["execution_bundles"] != config["execution_bundles"]:
                self.__execution.replace_registered_bundles(deepcopy(config["execution_bundles"]))
            current.__execution = self.__execution
            current.__prepare, current.__batch = self.__prepare, self.__batch
            current.__jobs, current.__delivery = self.__jobs, self.__delivery
            return current

    def close_batch(self):
        with self.__lock:
            if self.__batch is not None:
                self.__batch.close()

    def assert_inactive(self, next_config):
        with self.__lock:
            from .dashboard_batches import BatchGateway
            from .dashboard_delivery_jobs import DeliveryJobs
            from .dashboard_execution import ExecutionGateway
            from .dashboard_jobs import PreparationJobs
            state=Path(self.__config['state_root'])
            if self.__execution is None and ExecutionGateway.has_records(state):
                self.gateway('execution')
            if self.__jobs is None and PreparationJobs.has_records(state/'preparation-jobs'):
                self.preparation_jobs()
            if self.__delivery is None and DeliveryJobs.has_records(state/'delivery-jobs'):
                self.delivery_jobs()
            if self.__batch is None and BatchGateway.has_records(state/'batches'):
                self.batches()
            if self.__execution is not None:
                execution = self.__execution
                refs = execution.active_references() if hasattr(execution, 'active_references') else execution.tasks(inspect_owner=False, limit=2000)
                if any(row.get('process_state') in {'running', 'starting', 'needs_original_inspection'} for row in refs.get('items', refs.get('tasks', []))):
                    raise ProductError('execution_active', '运行期间不切换工作区；请等待当前公司安全结束。', 409)
            if self.__batch is not None and self.__batch.active():
                raise ProductError('batch_active', '批扫描尚未安全结束；先暂停并核对原任务。', 409)
            if self.__jobs is not None and self.__jobs.active():
                raise ProductError('preparation_active', '准备结果尚未处理；先查看或核对原准备记录。', 409)
            if self.__delivery is not None:
                target=None
                if (next_config is not None and next_config['state_root']==self.__config['state_root']
                    and all(all(next_config[key].get(name)==row for name,row in self.__config[key].items())
                        for key in ('execution_bundles','import_bundles'))):
                    from .dashboard_delivery_jobs import delivery_deployment_fingerprint
                    target=delivery_deployment_fingerprint({**next_config,'iqs_root':str(self.__root)})
                if self.__delivery.active(compatible_target_sha256=target):
                    raise ProductError('delivery_active','交付仍在运行或目标将变化；请等当前操作结束或保留原接收设置。',409)

    def gateway(self, kind):
        with self.__lock:
            gateway = self.__owner if kind == 'owner' else self.__execution
            if gateway is not None:
                return gateway
            config = {**deepcopy(self.__config), 'iqs_root': str(self.__root)}
            config['bundles'] = config['import_bundles'] if kind == 'owner' else config['execution_bundles']
            factory = self.__owner_factory if kind == 'owner' else self.__execution_factory
            if factory is None:
                if kind == 'owner':
                    from .dashboard_owner import OwnerGateway
                    factory = OwnerGateway
                else:
                    from .dashboard_execution import ExecutionGateway
                    factory = ExecutionGateway
            gateway = factory(config)
            if kind == 'owner':
                self.__owner = gateway
            else:
                self.__execution = gateway
            return gateway

    def preparer(self):
        with self.__lock:
            if self.__prepare is None:
                from .dashboard_prepare import PrepareGateway
                self.__prepare = (self.__prepare_factory or PrepareGateway)({**deepcopy(self.__config), 'iqs_root':str(self.__root)})
            return self.__prepare

    def batches(self):
        with self.__lock:
            if self.__batch is None:
                from .dashboard_batches import BatchGateway
                self.__batch = BatchGateway(self.gateway('execution'), Path(self.__config['state_root'])/'batches',
                    max_concurrency=self.__config['batch'].get('max_concurrency',1),
                    diagnostic_root=self.__config['state_root'])
            return self.__batch

    def preparation_jobs(self):
        with self.__lock:
            if self.__jobs is None:
                from .dashboard_jobs import DEFAULT_RECORD_LOCK_TIMEOUT_SECONDS, PreparationJobs
                frozen = {key: deepcopy(value) for key, value in self.__config.items()
                          if key not in {'execution_bundles', 'import_bundles'}}
                self.__jobs = PreparationJobs(self.preparer(), Path(self.__config['state_root'])/'preparation-jobs',
                    partial(self.__on_prepared, deployment=frozen), diagnostic_root=self.__config["state_root"],
                    record_lock_timeout_seconds=self.__config["prepare"].get(
                        "record_lock_timeout_seconds", DEFAULT_RECORD_LOCK_TIMEOUT_SECONDS,
                    ))
            return self.__jobs

    def delivery_jobs(self):
        with self.__lock:
            if self.__delivery is None:
                from .dashboard_delivery_jobs import (DeliveryJobs, delivery_deployment_fingerprint,
                    LEGACY_DEPLOYMENT_PROFILE, PREVIOUS_DEPLOYMENT_PROFILE, STABLE_DEPLOYMENT_PROFILE)
                digest=delivery_deployment_fingerprint({**self.__config,'iqs_root':str(self.__root)})
                previous={profile:delivery_deployment_fingerprint(self.__config,profile=profile)
                    for profile in (LEGACY_DEPLOYMENT_PROFILE,PREVIOUS_DEPLOYMENT_PROFILE)}
                self.__delivery=DeliveryJobs(self.gateway('execution'),Path(self.__config['state_root'])/'delivery-jobs',digest,
                    self.__deliver_scope,self.__resolve_batch,
                    fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,deployment_fingerprints=previous,
                    receiver_status=self.gateway('owner').status, diagnostic_root=self.__config["state_root"])
            return self.__delivery

    def return_verifier(self):
        """CROSS-ID-DASHBOARD-RETURN: the dual-workspace identity verifier."""
        with self.__lock:
            if self.__return_bridge is None:
                from .dashboard_return_bridge import ReturnBridge
                self.__return_bridge = (self.__return_bridge_factory or ReturnBridge)(deepcopy(self.__config))
            return self.__return_bridge

    def request_ports(self):
        return RequestPorts(
            self.gateway, self.preparer, self.preparation_jobs, self.delivery_jobs,
            self.batches, self.job_facade, self.return_verifier,
        )

    def job_facade(self):
        return OwnerJobFacade(
            Path(self.__config["state_root"]) / "owner-jobs",
            execution=partial(self.gateway, "execution"),
            preparation_jobs=self.preparation_jobs,
            delivery_jobs=self.delivery_jobs,
            batches=self.batches,
            universe_id=self.__config["universe_id"],
        )
