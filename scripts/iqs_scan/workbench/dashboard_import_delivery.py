"""Apply an import using the exact receiver and original execution owners."""

import contextlib
import logging
from functools import partial

from ..foundation.api import record_operation_failure
from .dashboard_configuration import ProductError

_LOGGER = logging.getLogger(__name__)


def record_partial_failure(error, stage, directory):
    failure = record_operation_failure(error, stage, code=getattr(error, "code", "owner_unavailable"),
                                       directory=directory)
    return {"recorded": failure["recorded"], "details_ref": failure.get("details_ref")}


def apply_import(
    owner,
    bundle,
    body,
    *,
    execution,
    workspace,
    record_failure,
    automatic=False,
    owner_status=None,
):
    mapped = bool(bundle.get('work_store') and bundle.get('work_item_ids'))
    if mapped or automatic:
        preview=owner.import_preview({'bundle_id':body.get('bundle_id')})
        if automatic:
            body={**body,'preview_token':preview.get('preview_token')}
        if body.get('preview_token') != preview.get('preview_token'):
            raise ProductError('preview_stale','请重新预览原接收目标再导入。',409)
    if mapped:
        status = owner_status if isinstance(owner_status, dict) else owner.status()
        if not status.get('available') or not status.get('store_id'):
            raise ProductError('receiver_unavailable','无法核实原StockWiki接收目标。',409)
        target={'component':'StockWiki','namespace':'quick_scan','store_id':status['store_id']}
        execution.bind_delivery_consumer(bundle,target,'dashboard-owner-status:'+workspace)
    result=owner.import_apply(body)
    if isinstance(result.get('receipt'),dict):
        if mapped:
            try:
                result['ack_reconciliation']=execution.acknowledge_delivery(bundle,result['receipt'])
            except Exception as exc:
                _LOGGER.debug("Delivery ack reconciliation failed", exc_info=True)
                result['ack_reconciliation']={'status':'pending','error_code':getattr(exc,'code','ack_reconciliation_failed'),
                    'failure_diagnostic': record_failure(exc, 'delivery.ack.apply'),
                    'notice':'StockWiki已产生回执；原StockQA未确认，重试会复用原回执。'}
        else:
            result['ack_reconciliation']={'status':'not_configured','notice':'没有原StockQA账本映射，不能宣称执行器delivered。'}
    return result


def deliver_scope(bundle_id, *, execution, receiver, workspace, diagnostic_root):
    """Reconcile and deliver an original scope using the attempt's captured owners."""
    log_failure = partial(record_partial_failure, directory=diagnostic_root)
    outcomes, recovered, referenced = [], set(), []
    original = []
    cached_status = None

    # Read accepted ACKs first. The receiver may have committed before a
    # process interruption or loss of the optional UI release archive.
    if callable(getattr(execution, "delivery_receivers", None)):
        try:
            snapshot = execution.delivery_receivers(bundle_id)
            referenced = [row["question_id"] for row in snapshot.get("items", []) if row.get("status") == "referenced"]
            original = snapshot.get("consumers", [])
            owner = receiver({})
            status = owner.status()
            if isinstance(status, dict) and status.get("available") and status.get("store_id"):
                cached_status = status
            target = {"component": "StockWiki", "namespace": "quick_scan", "store_id": status.get("store_id")}
            groups = {}
            for row in original:
                if (status.get("available") and target["store_id"] and row.get("consumer") == target
                        and row.get("package_id") and row.get("observation_id") and row.get("work_store")):
                    groups.setdefault((row["work_store"], row["package_id"]), []).append(row)
            for (ledger, package_id), rows in groups.items():
                try:
                    mapping = {row["observation_id"]: row["work_item_id"] for row in rows}
                    acks = [row["ack"] for row in owner.delivery_status(package_id).get("receipts", [])
                            if isinstance(row.get("ack"), dict) and row["ack"].get("observation_id") in mapping
                            and row["ack"].get("status") in {"accepted", "already_present"}]
                    if not acks:
                        continue
                    result = execution.acknowledge_delivery({"work_store": ledger, "work_item_ids": mapping}, {"acks": acks})
                    done = {row["work_item_id"] for row in result.get("items", []) if row.get("state") == "delivered"}
                    if result.get("status") == "delivered":
                        done.update(mapping.values())
                    recovered.update(done)
                    if set(mapping.values()) <= done:
                        outcomes.append({"package_id": package_id, "status": "already_present", "ack_reconciliation": result})
                except Exception as error:
                    _LOGGER.debug("Delivery ack lookup failed for package %s", package_id, exc_info=True)
                    log_failure(error, "delivery.ack.lookup")
        except Exception as error:
            _LOGGER.debug("Delivery receivers lookup failed for %s", bundle_id, exc_info=True)
            log_failure(error, "delivery.receivers.lookup")

    result = {"status": "delivered", "items": outcomes, "referenced_question_ids": referenced,
              "API_requests": 0, "financial_accuracy_proven": False}
    if original and all(row["work_item_id"] in recovered for row in original):
        return result

    try:
        exported = execution.export_delivery({"bundle_id": bundle_id})
    except Exception as error:
        if not recovered:
            raise
        outcomes.append({"status": "pending", "error_code": getattr(error, "code", "delivery_interrupted"),
                         "failure_diagnostic": log_failure(error, "delivery.export")})
        return {**result, "status": "partial"}

    import_bundles = exported.get("import_bundles") or {}
    pending_bundles = {
        name: bundle
        for name, bundle in import_bundles.items()
        if not (bundle.get("work_item_ids") and set(bundle["work_item_ids"].values()) <= recovered)
    }
    bulk_owner = receiver(pending_bundles) if len(pending_bundles) > 1 else None
    session_cm = (
        bulk_owner.import_session()
        if bulk_owner is not None and callable(getattr(bulk_owner, "import_session", None))
        else contextlib.nullcontext()
    )
    with session_cm:
        for name, bundle in pending_bundles.items():
            try:
                item_owner = bulk_owner if bulk_owner is not None else receiver({name: bundle})
                imported = apply_import(
                    item_owner,
                    bundle,
                    {"bundle_id": name},
                    execution=execution,
                    workspace=workspace,
                    record_failure=log_failure,
                    automatic=True,
                    owner_status=cached_status,
                )
                outcomes.append({"bundle_id": name, "status": imported.get("status"),
                                 "package_id": imported.get("receipt", {}).get("package_id"),
                                 "ack_reconciliation": imported.get("ack_reconciliation")})
            except Exception as error:
                _LOGGER.debug("Delivery import failed for bundle %s", name, exc_info=True)
                outcomes.append({"bundle_id": name, "status": "pending",
                                 "error_code": getattr(error, "code", "delivery_interrupted"),
                                 "failure_diagnostic": log_failure(error, "delivery.import")})

    referenced = exported.get("referenced_question_ids", [])
    reference_only = (bool(referenced) and not exported["import_bundles"]
                      and len(exported["items"]) == len(referenced)
                      and all(row.get("status") == "referenced" for row in exported["items"]))
    delivered = ((bool(outcomes) or reference_only) and exported["status"] == "exported"
                 and all(row.get("ack_reconciliation", {}).get("status") == "delivered" for row in outcomes))
    return {**result, "status": "delivered" if delivered else "partial" if outcomes else "pending",
            "referenced_question_ids": referenced}
