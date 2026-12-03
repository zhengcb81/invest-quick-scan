# IQS 只读刷新预览验收

已验收 G06 和 G07 中刷新预览的只读子项。正式源版本 e031c51ea854d49675f28fd5fccc42c7be433888，已并入 master@76710c7efcea8469695ed19ff78cd4f60f729324。[PR](https://github.com/zhengcb81/invest-quick-scan/pull/21) · [正式 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47005073072)

旧的公开 validate-preview 为当前执行确认重新比对。用它读取同一份归档时，也会执行这一轮确认检查。基线的有效新鲜记录通过，超过原到期点、外层带兼容字段、单份预览 10,861,570 字节均拒绝。更改原 owner 字节也会拒绝。

查询层公开的 inspect-preview 接受已冻结的 request、owner_state、preview 和读取时点。它核对同一份原始内容和 ID、来源范围、投影报价与归属。兼容外层字段不影响内部验证。回复完整原档，额外给出年龄、是否过期和本次读取无需确认。旧档自身的确认字段及哈希保留。大记录仍验证真实的 JSON 数组去重、结构、所有者绑定及范围，没有重新走当前规划器。

原 validate-preview 仍被 StockWiki 的旧付费确认与预算复核使用，StockQA 仍以原 frozen-record 协议读回已付数据。两个既有接口保持原检查、结果和限额。当前 IQS 生产代码没有把付费确认入口作为显示或只读门。调度、Dashboard、StockWiki 和 StockQA 均未改动。这个子项不会派发请求、登记资金或改原文件。

本机按同一版本通过 79 项关联检查。独审及正式六个 Linux、Windows 和覆盖聚合检查均通过。真实命令现在可读回 14,500 行、10,861,570 字节的完整预览；文件和标准输入均验。另用 Python 审计钩子禁止网络、子进程及文件写入，真实读取仍通过。有效旧档三个协议方言保留。独审另从实际入口读回 19,900 行、14,786,770 字节，并核对输入文件 SHA。错 owner、重封报价、错 scope、未来记录、重复键和重复数据行拒绝。

复跑使用短临时根和无窗启动。在已装本仓测试依赖的干净 IQS 工区运行：

    python -B -m pytest -q tests/test_frozen_refresh_record.py tests/test_refresh_contract.py tests/test_refresh_owner_control_contract.py tests/test_refresh_ordered_routes.py tests/test_query_refresh_entrypoints.py

需要复验原生命令时，测试文件的 _read_request 与 _reseal 可生成离线原档，对照使用 validate-preview；读取使用 inspect-preview。回执记录双方的预期行为和版本。所有样本为离线合成数据，没有新增消耗。

[机器回执](handoff.json)
