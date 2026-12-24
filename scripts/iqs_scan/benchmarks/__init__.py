"""Historical Red/Green adversarial benchmark harness for invest-quick-scan."""
from .red_green import (
    DEFAULT_COHORT_PATH,
    compare_scorecards,
    evaluate_live_run,
    load_cohort,
    prepare_live_run,
    render_scorecard_markdown,
    simulate_cohort,
    validate_cohort,
)

__all__ = [
    "DEFAULT_COHORT_PATH",
    "compare_scorecards",
    "evaluate_live_run",
    "load_cohort",
    "prepare_live_run",
    "render_scorecard_markdown",
    "simulate_cohort",
    "validate_cohort",
]
