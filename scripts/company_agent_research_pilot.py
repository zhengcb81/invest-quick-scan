"""Public compatibility entry for iqs_scan.experiments.company_agent_research_pilot."""

from iqs_scan.experiments.company_agent_research_pilot import (
    AnswerSink,
    SAFE_VALIDATION_MESSAGES,
    build_prefix,
    canonical,
    load,
    main,
    public_board,
    run_session,
    safe_validation_error,
    sha,
    write,
)

__all__ = [
    "AnswerSink",
    "SAFE_VALIDATION_MESSAGES",
    "build_prefix",
    "canonical",
    "load",
    "main",
    "public_board",
    "run_session",
    "safe_validation_error",
    "sha",
    "write",
]

if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(main, stage="iqs.company_agent_research_pilot"))
