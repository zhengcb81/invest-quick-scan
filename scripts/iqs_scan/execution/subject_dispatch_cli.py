"""Fixed offline contract adapter. Validated content does not attest its source."""

import base64
import hashlib
import json
import logging
import sys
from pathlib import Path
from typing import Any

from iqs_scan import REPO_ROOT

from ..foundation import api as module_contract
from ..foundation.api import RuntimeArgumentParser

_LOGGER = logging.getLogger(__name__)
contract: Any = None
questions_api: Any = None
_VALIDATION_IMPORT_ERROR: Exception | None = None
_OPERATIONS = (
    "request",
    "receipt",
    "bind",
    "release",
    "questions",
    "execution-profile",
    "vendor-original",
)
try:
    from iqs_scan.query import api as contract
    from iqs_scan.questions import api as questions_api
except ImportError as _validation_error:
    _LOGGER.debug("Optional subject validation dependencies unavailable at import time (%s)", type(_validation_error).__name__)
    _VALIDATION_IMPORT_ERROR = _validation_error


def _require_validation() -> tuple[Any, Any]:
    if contract is None or questions_api is None:
        if _VALIDATION_IMPORT_ERROR is not None:
            raise _VALIDATION_IMPORT_ERROR
        raise ModuleNotFoundError("iqs_scan subject validation dependencies are unavailable")
    return contract, questions_api


def _execute_operation(
    operation: str,
    value: Any,
    *,
    release_root: Path,
    query_api: Any,
    q_api: Any,
) -> tuple[int, dict[str, Any]]:
    try:
        if operation not in _OPERATIONS or not isinstance(value, dict):
            raise ValueError("subject_contract_input_fields")
        if operation == "request":
            if set(value) != {"dispatch", "registered_at"}:
                raise ValueError("subject_contract_input_fields")
            result = query_api.validate_dispatch_request(
                value["dispatch"], registered_at=value["registered_at"]
            )
        elif operation == "receipt":
            if set(value) != {"receipt", "store_id"}:
                raise ValueError("subject_contract_input_fields")
            result = query_api.validate_dispatch_receipt(
                value["receipt"], store_id=value["store_id"]
            )
        elif operation == "bind":
            required = {
                "receipt",
                "observation",
                "payload_sha256",
                "observation_sequence",
                "ack_sequence",
                "bound_at",
            }
            if not required <= set(value) or set(value) - required - {"research_only"}:
                raise ValueError("subject_contract_input_fields")
            result = query_api.bind_original(**value)
        elif operation == "vendor-original":
            if set(value) != {"observation"}:
                raise ValueError("subject_contract_input_fields")
            observation = value["observation"]
            raw = module_contract.canonical_bytes(observation)
            if observation.get("schema_version") != "1.2.0":
                raise ValueError("subject_original_profile_mismatch")
            result = query_api.original_observation(
                {
                    "original_json_base64": base64.b64encode(raw).decode("ascii"),
                    "raw_sha256": hashlib.sha256(raw).hexdigest(),
                    "payload_sha256": query_api.subject_dispatch_digest(observation),
                    "observation_wire_profile": "stockwiki-portable-observation/1.1.0",
                    "observation_id": observation["observation_id"],
                }
            )
        elif operation == "execution-profile":
            if set(value) != {"manifest", "observation_schema_version"}:
                raise ValueError("subject_contract_input_fields")
            result = q_api.create_execution_profile(root=release_root, **value)
        else:
            if set(value) != {"manifest"}:
                raise ValueError("subject_contract_input_fields")
            project = (
                q_api.create_projection
                if operation == "release"
                else q_api.create_question_config
            )
            result = project(value["manifest"], root=release_root)
        return 0, {
            "protocol": "iqs.subject_dispatch_validation/1.0.0",
            "operation": operation,
            "status": "validated",
            "input_sha256": query_api.subject_dispatch_digest(value),
            "result": result,
            "API_requests": 0,
            "database_writes": 0,
            "identity_attested": False,
        }
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        return 2, {
            "protocol": "iqs.subject_dispatch_validation/1.0.0",
            "operation": operation,
            "status": "rejected",
            "error_code": "subject_dispatch_contract_rejected",
            "API_requests": 0,
            "database_writes": 0,
            "identity_attested": False,
        }


def _serve_ndjson(*, default_release_root: Path, query_api: Any, q_api: Any) -> int:
    for raw_line in sys.stdin.buffer:
        line = raw_line.strip()
        if not line:
            continue
        operation = ""
        try:
            req = json.loads(
                line.decode("utf-8"), object_pairs_hook=module_contract.unique_json_object
            )
            if not isinstance(req, dict):
                raise ValueError("subject_contract_input_fields")
            operation = str(req.get("operation") or "")
            value = req.get("value")
            req_release_root = (
                Path(req["release_root"])
                if isinstance(req.get("release_root"), str) and req["release_root"]
                else default_release_root
            )
            rc, output = _execute_operation(
                operation,
                value,
                release_root=req_release_root,
                query_api=query_api,
                q_api=q_api,
            )
        except (UnicodeDecodeError, ValueError, TypeError, KeyError, RecursionError):
            rc, output = 2, {
                "protocol": "iqs.subject_dispatch_validation/1.0.0",
                "operation": operation,
                "status": "rejected",
                "error_code": "subject_dispatch_contract_rejected",
                "API_requests": 0,
                "database_writes": 0,
                "identity_attested": False,
            }
        sys.stdout.write(
            json.dumps(
                {"returncode": rc, "output": output},
                ensure_ascii=False,
                allow_nan=False,
            )
            + "\n"
        )
        sys.stdout.flush()
    return 0


def main(argv=None):
    parser = RuntimeArgumentParser(description=__doc__)
    parser.add_argument("--operation", choices=_OPERATIONS)
    parser.add_argument("--input")
    parser.add_argument("--release-root", default=str(REPO_ROOT))
    parser.add_argument("--serve-ndjson", action="store_true")
    args = parser.parse_args(argv)
    query_api, q_api = _require_validation()
    if args.serve_ndjson:
        return _serve_ndjson(
            default_release_root=Path(args.release_root),
            query_api=query_api,
            q_api=q_api,
        )
    if not args.operation or not args.input:
        parser.error("--operation and --input are required unless --serve-ndjson is set")
    try:
        value = query_api.load_document(args.input)
    except (ValueError, TypeError, KeyError, OSError, RecursionError):
        print(
            json.dumps(
                {
                    "protocol": "iqs.subject_dispatch_validation/1.0.0",
                    "operation": args.operation,
                    "status": "rejected",
                    "error_code": "subject_dispatch_contract_rejected",
                    "API_requests": 0,
                    "database_writes": 0,
                    "identity_attested": False,
                }
            )
        )
        return 2
    rc, output = _execute_operation(
        args.operation,
        value,
        release_root=Path(args.release_root),
        query_api=query_api,
        q_api=q_api,
    )
    print(json.dumps(output, ensure_ascii=False, allow_nan=False))
    return rc
