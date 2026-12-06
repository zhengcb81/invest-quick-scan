"""Typed, single-responsibility capability ports used by one product request.

The workbench used to hand every request an untyped bag of eight callables.
Each collaborator a request needs is now described by a narrow ``Protocol``
(never more than five methods) so a request handler depends only on the
capabilities of its own domain. The concrete deployment composes the ports;
a test can substitute an in-memory object without inheriting production code.

Every port is a *provider* callable: resolving a port is deferred until the
handler actually needs it, so a read-only request (for example the setup view)
never constructs an execution gateway it would not use.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol


# --------------------------------------------------------------------- owner
class OwnerStatusPort(Protocol):
    """The native owner's health projection."""

    def status(self) -> dict[str, Any]: ...


class OwnerSearchPort(Protocol):
    """The bounded company-result search surface."""

    def search(self, query: str = "", limit: int = 50, offset: int = 0,
               filters: Any = None, *, conditions: Any = None, condition_combine: str = "all",
               snapshot: Any = None, view: str = "all_relevant") -> dict[str, Any]: ...

    def coverage(self) -> dict[str, Any]: ...


class OwnerEntityPort(Protocol):
    """Entity-scoped reads of the original owner records."""

    def entity(self, entity_id: str) -> dict[str, Any]: ...

    def entity_view(self, entity_id: str) -> dict[str, Any]: ...

    def history(self, entity_id: str) -> dict[str, Any]: ...

    def facts(self, entity_id: str) -> dict[str, Any]: ...


class OwnerUniversePort(Protocol):
    """Universe membership and delivery reads/writes."""

    def universe_list(self, universe_id: str = "default") -> dict[str, Any]: ...

    def delivery_status(self, package_id: str | None = None) -> dict[str, Any]: ...

    def universe_preview(self, payload: Any) -> dict[str, Any]: ...

    def universe_apply(self, payload: Any) -> dict[str, Any]: ...


class OwnerCompanyResultPort(Protocol):
    """Immutable company assessment snapshots and their bounded history."""

    def company_result(self, entity_id: str, result_id: str | None = None) -> dict[str, Any]: ...

    def company_history(self, entity_id: str, limit: int = 20, offset: int = 0) -> dict[str, Any]: ...


class OwnerMembershipPort(Protocol):
    """Keyed universe-membership requests and their bounded history."""

    def universe_preview(self, payload: Any) -> dict[str, Any]: ...

    def membership_request_read(self, payload: Any) -> dict[str, Any]: ...

    def membership_request_apply(self, payload: Any) -> dict[str, Any]: ...

    def membership_history(self, payload: Any) -> dict[str, Any]: ...


class OwnerImportPort(Protocol):
    """Registered import-bundle preview and apply, plus the receiver identity."""

    def status(self) -> dict[str, Any]: ...

    def import_preview(self, payload: Any) -> dict[str, Any]: ...

    def import_apply(self, payload: Any) -> dict[str, Any]: ...


# ----------------------------------------------------------------- execution
class ExecutionReadPort(Protocol):
    """Read-only view of the registered execution bundles."""

    def status(self) -> dict[str, Any]: ...

    def settings(self) -> dict[str, Any]: ...

    def tasks(self, *, inspect_owner: bool = False, limit: int = 50,
              offset: int = 0) -> dict[str, Any]: ...


class ExecutionWritePort(Protocol):
    """Settings and task controls that mutate the original execution owner."""

    def save_settings(self, body: Any) -> dict[str, Any]: ...

    def export_delivery(self, body: Any) -> dict[str, Any]: ...

    def preview(self, body: Any) -> dict[str, Any]: ...

    def start(self, body: Any) -> dict[str, Any]: ...

    def control(self, task_id: str, action: str) -> dict[str, Any]: ...


# ---------------------------------------------------------------------- work
class PreparerPort(Protocol):
    """The bank-preparation preview surface."""

    def status(self) -> dict[str, Any]: ...

    def bank_preview(self, payload: Any) -> dict[str, Any]: ...


class PreparationJobsPort(Protocol):
    """Durable preparation job references."""

    def list(self) -> dict[str, Any]: ...

    def get(self, job_id: str) -> dict[str, Any]: ...

    def submit(self, payload: Any) -> dict[str, Any]: ...

    def reconcile(self, job_id: str) -> dict[str, Any]: ...

    def abandon(self, job_id: str) -> dict[str, Any]: ...


class DeliveryJobsPort(Protocol):
    """Durable delivery job references for one request's execution view."""

    def list(self) -> dict[str, Any]: ...

    def get(self, job_id: str) -> dict[str, Any]: ...

    def submit(self, payload: Any) -> dict[str, Any]: ...

    def control(self, job_id: str, action: str) -> dict[str, Any]: ...


class BatchesPort(Protocol):
    """Durable company-batch references."""

    def list(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]] | dict[str, Any]: ...

    def registration_preview(self, payload: Any, *, execution: Any = None) -> dict[str, Any]: ...

    def start(self, payload: Any, *, execution: Any = None) -> dict[str, Any]: ...

    def control(self, batch_id: str, action: str) -> dict[str, Any]: ...


class JobFacadePort(Protocol):
    """The public owner-job façade: command ledger and job projection."""

    def list_jobs(self, *, cursor: str | None = None, limit: Any = 50) -> dict[str, Any]: ...

    def get_status(self, owner_job_id: str) -> dict[str, Any]: ...

    def get_command(self, command_id: str) -> dict[str, Any]: ...

    def submit_run_scan(self, body: Any) -> dict[str, Any]: ...

    def act(self, owner_job_id: str, body: Any) -> dict[str, Any]: ...


# --------------------------------------------------------------- diagnostics
class ReturnVerifierPort(Protocol):
    """Cross-workspace identity verification for a return hop."""

    def verify(self, entity_id: str, return_to: Any) -> dict[str, Any]: ...


class SetupPort(Protocol):
    """The reconfiguration entry that stays owned by the service."""

    def write(self, body: Any) -> dict[str, Any]: ...


# --------------------------------------------------------------------- ports
@dataclass(frozen=True, slots=True)
class OwnerPorts:
    """Owner capabilities, grouped by the read/write domain that uses them."""

    status: Callable[[], OwnerStatusPort]
    search: Callable[[], OwnerSearchPort]
    entity: Callable[[], OwnerEntityPort]
    universe: Callable[[], OwnerUniversePort]
    membership: Callable[[], OwnerMembershipPort]
    company_result: Callable[[], OwnerCompanyResultPort]
    import_apply: Callable[[], OwnerImportPort]


@dataclass(frozen=True, slots=True)
class ExecutionPorts:
    """Execution capabilities split into reads and mutating controls."""

    read: Callable[[], ExecutionReadPort]
    write: Callable[[], ExecutionWritePort]


@dataclass(frozen=True, slots=True)
class WorkPorts:
    """Durable job and batch coordinators used by the work routes."""

    preparer: Callable[[], PreparerPort]
    preparation_jobs: Callable[[], PreparationJobsPort]
    delivery_jobs: Callable[[], DeliveryJobsPort]
    batches: Callable[[], BatchesPort]
    job_facade: Callable[[], JobFacadePort]


@dataclass(frozen=True, slots=True)
class DiagnosticPorts:
    """Non-business collaborators: identity bridge, credentials, setup."""

    return_verifier: Callable[[], ReturnVerifierPort]
    credential_presence: Callable[[], dict[str, bool]]
    setup: Callable[[], SetupPort]


@dataclass(frozen=True, slots=True)
class RequestPorts:
    """The typed capabilities of one captured deployment for one request."""

    owner: OwnerPorts
    execution: ExecutionPorts
    work: WorkPorts
    diagnostics: DiagnosticPorts
