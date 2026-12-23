# invest-quick-scan & StockQAbyLLM 架构瘦身计划（路线 1）

> 归档基线：`archive/pre-simplification-2026-12-23`（IQS `7fcc9b16` / StockQAbyLLM `04c9bf8`）
> 状态：**Wave 0–5 全部完成并离线验收通过（2026-12-23）**

## 已完成分波记录

| Wave | 仓库 | 提交 | 核心改动 | 状态 |
|---|---|---|---|---|
| Wave 0 | `invest-quick-scan` | `1f90b144` | 归档基线 Tag；清除 305 MB 历史快照、`docs/implementation/`、`tools/anti_trick_gate_spec/`；建立三文件 PWF | 完成 |
| Wave 1 | `invest-quick-scan` | `5f4844ff` | 删除 `experiments`/`tools`/`acceptance` 死子包、退役 `shared_company` 与旧独立 UI、清理 71 死 shim / 9 Schema / 67 测试 | 完成 |
| Wave 2 | `invest-quick-scan` | `8a63af5e` | 移除 `iqs_temporal_vendor` 与 `dashboard_temporal`；提取 `worker_catalog.py` 清零 5 文件循环依赖；清除 `shared_company_config` | 完成 |
| Wave 3 | `StockQAbyLLM` | `2b342c7` | 归档基线 Tag；清除 `tools/`、`pilot_runs/`、`experiments/`、`.planning/`、死文档与退役 `shared_company`/`company_agent_lab`/`llm_research_client`；建立三文件 PWF | 完成 |
| Wave 4 | `StockQAbyLLM` | `06b2ee4` | 提取 `src/storage/external_journal_read.py` 彻底打破 23 文件 `storage ↔ utils` 循环依赖至 0 环；移除 `company_agent_public_api` | 完成 |
| Wave 5 | 三仓联验 | 收口提交 | `invest-quick-scan` + `StockQAbyLLM` + `investment-dashboard` 离线全链路验收、15 项 CLI 冒烟、洁净 wheel 安装冷恢复、PWF 收口 | 完成 |

## 后续（回到主力机 `StockWiki` 所在环境后）

- 在具备本地 `StockWiki` 的主力机上运行带真实 `StockWiki` 夹具的集成测试（本机因缺少 `StockWiki` 自动 skip 了 17 项）。
- 确认 `StockWiki` 侧无对已退役 `shared_company` / `iqs_temporal_vendor` / `workbench_snapshot` 的调用（本轮保留了全部 `stockwiki.quick_scan_*_cli`、`query_contract_cli`、`refresh_contract_cli` 及 SQLite 兼容）。
