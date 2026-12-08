"""Client for the StockQA-owned native receipt-presence command."""

import json
import logging
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

_logger = logging.getLogger(__name__)


class ReceiptLookupUnavailable(RuntimeError):
    """The external receipt owner could not attest the supplied references."""


@dataclass(frozen=True, slots=True)
class StockQAReceiptLookup:
    ledger: Path | None
    executable: Path | None = None
    timeout_seconds: float = 30.0

    def __call__(self, operation_ids: tuple[str, ...]) -> set[str]:
        command = str(self.executable) if self.executable is not None else shutil.which("stockqa-execution-inspect")
        if command is None or self.ledger is None:
            raise ReceiptLookupUnavailable("configure the StockQA receipt command and its ledger")
        request = {
            "protocol": "stockqa.external_search_receipt_lookup_request/1.0.0",
            "operation_ids": list(operation_ids),
        }
        with tempfile.TemporaryDirectory(prefix="iqs-receipt-") as directory:
            path = Path(directory) / "request.json"
            path.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            try:
                child = subprocess.run(
                    [command, "--ledger", str(self.ledger), "--request", str(path)],
                    capture_output=True, text=True, encoding="utf-8", check=False,
                    timeout=self.timeout_seconds,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if child.stderr:
                    _logger.debug("StockQA receipt lookup stderr: %s", child.stderr.strip()[:200])
                response = json.loads(child.stdout)
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                raise ReceiptLookupUnavailable("StockQA receipt command could not be read") from error

        if child.returncode or not isinstance(response, dict) or response.get("status") != "ok":
            raise ReceiptLookupUnavailable("StockQA declined to read the exact receipt ledger")
        protocol = response.get("protocol")
        if not isinstance(protocol, str) or not protocol.startswith("stockqa.external_search_receipt_lookup/1."):
            raise ReceiptLookupUnavailable("StockQA returned an incompatible receipt reply")
        rows = response.get("receipts")
        if not isinstance(rows, list):
            raise ReceiptLookupUnavailable("StockQA omitted its receipt results")
        results = {}
        for row in rows:
            if not isinstance(row, dict):
                raise ReceiptLookupUnavailable("invalid StockQA receipt result")
            reference, present = row.get("operation_id"), row.get("found")
            if not isinstance(reference, str) or type(present) is not bool or reference in results:
                raise ReceiptLookupUnavailable("invalid or duplicate StockQA receipt result")
            results[reference] = present
        if results.keys() != set(operation_ids):
            raise ReceiptLookupUnavailable("StockQA returned a different set of receipt references")
        return {reference for reference, present in results.items() if present}
