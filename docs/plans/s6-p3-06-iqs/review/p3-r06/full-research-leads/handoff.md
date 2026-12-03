# IQS G07 完整研究线索验收

源版本 `a2184c1f3c87386c4633354688681e026510aba4` 合入 IQS `master@21098a8e8e55f14a6c48b37fb51cba2f738ad059`。通过本机 176 项、独审 11 项和正式 CI 6/6。[PR #30](https://github.com/zhengcb81/invest-quick-scan/pull/30) [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47040586937)

实际 IQS 离线研究 CLI 的构建接口是 StockWiki 已有公开调用。旧版面对 1,501 条已有覆盖的观察，明确触发内部 `research_lead_limit_exceeded`。新版本从两组正确归属的原始观察返回全部线索、原 URL 及原数据，并恢复同一研究快照。可留存的原回复和所属方证明合计约 8.3 MB，低于生产来源层 16 MiB 的现有保存限额。

派生线索与来源证据的身份、期间、哈希和原账仍需相符。无图记录的观察标未知，独立性和正式金融证据均为 false。真实传输、保存和图计算边界照常执行。测试用隔离夹具，零供应商请求和数据库写入。

G07 中筛选池、回环请求和其他结果表示仍由所属模块分别推进。
