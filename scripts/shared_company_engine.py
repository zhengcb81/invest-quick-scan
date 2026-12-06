"""Legacy IQS entry for the declared execution capability."""

from iqs_scan.execution.shared_company_engine import (
    PROTOCOL,
    SharedEngineInterrupted,
    SharedEngineRejected,
    capabilities,
    execute_shared_engine,
    finalize_shared_engine,
    inspect_native_recovery,
    main,
    preflight,
    resume_shared_engine,
)

__all__ = [
    "PROTOCOL",
    "SharedEngineInterrupted",
    "SharedEngineRejected",
    "capabilities",
    "execute_shared_engine",
    "finalize_shared_engine",
    "inspect_native_recovery",
    "main",
    "preflight",
    "resume_shared_engine",
]


if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(main, stage="iqs.shared_company_engine"))
