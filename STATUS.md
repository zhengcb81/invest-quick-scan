# invest-quick-scan 当前状态（PWF）

> 最后更新：2026-12-23
> 归档基线 Tag：`archive/pre-simplification-2026-12-23`（commit `7fcc9b16`）
> 本文件与 `AGENTS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF。

## 当前主线：回归初心瘦身与去过度门禁（路线 1）

- **审查基线（`7fcc9b16`）**：全仓追踪 `17,154` 文件 / `315.47 MB`；生产代码 `scripts/` `300` 文件 `54,879` LOC + `tools/anti_trick_gate_spec/` `11` 文件 `5,241` LOC；48 个 JSON Schema；1 组 5 文件循环依赖。
- **保留范围**：
  - `investment-dashboard` 对接的 17 个 `/api/product/*` HTTP 路由 + `scripts/owner_job_cli.py`（`iqs-job/1`）；
  - `StockQAbyLLM` 对接的 `scripts/answer_validation.py`（`iqs.answer-validation-api/1.1.0`）与 `main_with_llm.py` / 6 个 `quick_scan_*_cli` 协作边界；
  - 完整 48 模块评分题库（222 题，基础 36 题）+ **61 道结构化事实题**（`questions/facts.json`、`background_worker` `facts` stage、`query_facts_contract`）；
  - 主力机 `StockWiki` 只读/写入数据结构与现有 `observations.sqlite`/`work.sqlite` 兼容。
- **退役范围**：`docs/implementation/`（301.94 MB）、`runs/` 追踪快照、`tools/anti_trick_gate_spec/`、`experiments/`、`tools/`、`acceptance/`、`shared_company_engine`（`company_agent_lab`/`runtime_lab`）、旧独立 UI（`iqs-question-bank-ui-lab` / `view_quick_scan` / `workbench_snapshot`）、`iqs_temporal_vendor/` 双协议时间影子公司、多余历史协议与过紧门禁。

| Wave | 范围 | 状态 |
|---|---|---|
| Wave 0 | 归档 Tag + 清理 305 MB 历史快照/`anti_trick_gate_spec`/脏日志 + 建立三文件 PWF | 进行中 |
| Wave 1 | 删除零调用死子包（`experiments`/`tools`/`acceptance`）、退役 `shared_company`/旧 UI、清理死 shim/Schema/测试 | 待执行 |
| Wave 2 | 拆除 `iqs_temporal_vendor` 与历史协议门禁，瘦身 `workbench/`/`questions/`/`query/`/`foundation/`，清零循环依赖 | 待执行 |
| Wave 3–4 | 同步清理 `StockQAbyLLM`（`anti_trick`/`installed_acceptance`/`pilot_runs`/`shared_company` 死代码与过度门禁） | 待执行 |
| Wave 5 | `invest-quick-scan` + `StockQAbyLLM` + `investment-dashboard` 三仓离线验收与 PWF 收口 | 待执行 |
