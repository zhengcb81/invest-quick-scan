# invest-quick-scan & StockQAbyLLM 架构瘦身计划（路线 1）

> 归档基线：`archive/pre-simplification-2026-12-23`（IQS `7fcc9b16` / StockQAbyLLM `04c9bf8`）
> 设计锚点：`SKILL.md`、`docs/modular-question-bank-design.md`、`AGENTS.md`

## 目标与原则

1. **回归初心**：保留「联网 LLM 快速评分 + 61 道结构化事实题 + 后台有限补扫 + `investment-dashboard` HTTP API」的极简核心，去除一切历史施工壳、实验包与过度门禁。
2. **路线 1 兼容边界**：
   - `investment-dashboard`：100% 兼容 `/api/product/*` 全部在用 HTTP 路由与 `scripts/owner_job_cli.py`（`iqs-job/1`）。
   - `StockQAbyLLM`：同步瘦身并保持 `answer_validation.py`（`iqs.answer-validation-api/1.1.0`）与核心执行/交付 CLI 100% 互通。
   - `StockWiki`（主力机本地独占，本次不动）：完整保持其 CLI 调用协议与 `observations.sqlite`/`scan.sqlite` 兼容。
3. **守住四条底线**：`$2.00/day` 预算硬顶、实体/证券身份严格绑定、零凭据泄漏、评分与事实诚实。

## 分波施工

- **Wave 0（IQS 清仓降噪）**：归档 Tag；迁移 3 个纯 stdlib 测试辅助至 `tests/support/` 及 29 KB 有效夹具至 `tests/fixtures/`；删除 `docs/implementation/`（301.94 MB）、`docs/plans/`、`runs/` 追踪快照、`tools/anti_trick_gate_spec/`（5.2K LOC）、根日志及旧追加式 PWF；建立三文件 PWF。
- **Wave 1（IQS 删死包/退役旧 UI 与共享实验室）**：删除 `iqs_scan/experiments/`、`iqs_scan/tools/`、`iqs_scan/acceptance/`、退役 `shared_company_*` 与旧独立 UI 入口（`view_quick_scan`、`workbench_snapshot*`）、死 `execution/` 脚本、无用顶层 shim、废弃 Schema 与过时测试；更新 `pyproject.toml` 与 `tests/suites.json`。
- **Wave 2（IQS 砍过度门禁 & 破循环依赖）**：移除 `iqs_temporal_vendor/`（1,265L）与废弃历史 `query/`/`refresh-v1..v1.5` 校验器；简化 `dashboard_prepare`/`dashboard_execution`/`dashboard_batches`/`dashboard_delivery_jobs`/`dashboard_http`/`question_sets` 的多代协议仪式与冗余字节指纹门禁；打破 `workbench/` 5 文件循环依赖。
- **Wave 3（StockQAbyLLM 清仓与删死代码）**：打归档 Tag；删除 `tools/anti_trick_gate_spec/`（5.2K LOC）、`tools/installed_acceptance/`（3.0K LOC）、`pilot_runs/`（3.5 MB）、`experiments/`、`.planning/`、退役 `shared_company` / `owner_research` / `company_runtime` / `company_api`（2.5K LOC）及其他零调用死模块，建立三文件 PWF。
- **Wave 4（StockQAbyLLM 去过度门禁与核心去重）**：精简 `StockQAbyLLM/src/` 中冗余协议门禁、死分支与循环依赖，保持 `main_with_llm.py`、6 个在用 `quick_scan_*_cli`、`$2/day` 预算与 `work.sqlite` 兼容。
- **Wave 5（三仓离线验收 & PWF 收口）**：离线全量验收 `invest-quick-scan`、`StockQAbyLLM`、`investment-dashboard`（27 个 IQS 集成/适配测试），核验 0 循环依赖、0 凭据泄漏、更新最终指标并提交。
