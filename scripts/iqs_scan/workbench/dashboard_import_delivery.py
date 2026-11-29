"""Apply an import using the exact receiver and original execution owners."""

from .dashboard_configuration import ProductError


def apply_import(owner, bundle, body, *, execution, workspace, record_failure, automatic=False):
    mapped = bool(bundle.get('work_store') and bundle.get('work_item_ids'))
    if mapped or automatic:
        preview=owner.import_preview({'bundle_id':body.get('bundle_id')})
        if automatic:
            body={**body,'preview_token':preview.get('preview_token')}
        if body.get('preview_token') != preview.get('preview_token'):
            raise ProductError('preview_stale','请重新预览原接收目标再导入。',409)
    if mapped:
        status=owner.status()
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
                result['ack_reconciliation']={'status':'pending','error_code':getattr(exc,'code','ack_reconciliation_failed'),
                    'failure_diagnostic': record_failure(exc, 'delivery.ack.apply'),
                    'notice':'StockWiki已产生回执；原StockQA未确认，重试会复用原回执。'}
        else:
            result['ack_reconciliation']={'status':'not_configured','notice':'没有原StockQA账本映射，不能宣称执行器delivered。'}
    return result
