"""Pure settings and errors for IQS's original recovery selection."""

import copy
import re


class DashboardPrepareError(ValueError):
    def __init__(self, code, message, status=400, details=None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status
        self.details = details or {}


def parse_recovery_refs(options):
    """Validate the optional recovery selection and return detached references."""
    if "recovery_work_decision_refs" not in options:
        return None
    refs = options["recovery_work_decision_refs"]
    if not isinstance(refs, list) or not 1 <= len(refs) <= 500:
        raise DashboardPrepareError("recovery_refs_invalid", "Recovery needs exact original work-decision references", 409)
    seen = set()
    for row in refs:
        if (not isinstance(row, dict) or set(row) != {"work_item_id", "decision_id"}
            or re.fullmatch(r"WORK_[a-f0-9]{32}", str(row.get("work_item_id", ""))) is None
            or re.fullmatch(r"owd1_[a-f0-9]{64}", str(row.get("decision_id", ""))) is None
            or row["work_item_id"] in seen):
            raise DashboardPrepareError("recovery_refs_invalid", "Recovery references must be exact and unique", 409)
        seen.add(row["work_item_id"])
    return copy.deepcopy(refs)
