"""Legacy IQS entry for the declared execution capability."""

from iqs_scan.execution.shared_company_task import (
    COMPANY_SCAN_TASK_PORT_PROTOCOL,
    NativeTaskRejected,
    create_company_scan_task,
    create_native_task,
)

__all__ = [
    "COMPANY_SCAN_TASK_PORT_PROTOCOL",
    "NativeTaskRejected",
    "create_company_scan_task",
    "create_native_task",
]
