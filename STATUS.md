# invest-quick-scan 当前状态（PWF）

> 最后更新：2026-12-23
> 归档基线 Tag：`archive/pre-simplification-2026-12-23`（commit `7fcc9b16`）
> 本文件与 `AGENTS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF。

## 回归初心瘦身与去过度门禁（路线 1）— 已完成

| 指标 | 基线（`7fcc9b16`） | 收口后（Wave 0–2） | 变化 |
|---|---:|---:|---:|
| 全仓追踪文件 | `17,154` | `495` | `-97.1%` |
| 全仓追踪体积 | `315.47 MB` | `7.12 MB` | `-97.7%` |
| 生产代码（`scripts/`） | `300` 文件 / `54,879` LOC | `139` 文件 / `37,680` LOC | `-53.7%` 文件 / `-31.3%` LOC |
| 外部治理工具（`tools/anti_trick_gate_spec/`） | `11` 文件 / `5,241` LOC | `0`（已移除） | `-100%` |
| JSON Schema | `48` | `38` | `-10` |
| Tarjan 循环依赖 | `1` 组（5 文件环） | **`0`** | 清零 |
| 离线测试收集 | — | `1,954` collected, `0` errors | 全部可收集 |

### 提交记录（本地 `master`，未推送）

- Wave 0 (`1f90b144`)：归档基线 Tag `archive/pre-simplification-2026-12-23`，清理 `docs/implementation/`（301.94 MB）、`docs/plans/`、`runs/` 快照、`tools/anti_trick_gate_spec/` 与旧 PWF，迁移 3 个纯 stdlib 测试辅助至 `tests/support/` 与有效夹具至 `tests/fixtures/`。
- Wave 1 (`5f4844ff`)：删除零调用死子包（`experiments/`、`tools/`、`acceptance/`），退役 `shared_company_*` 与旧独立 UI（`workbench_snapshot*`、`view_quick_scan`），`open_dashboard.py` 默认以 API-only 模式服务 `investment-dashboard`，删除 71 个死顶层 shim、9 个无用 Schema、`owner_tests/` 与 67 个过时测试；顺带修复 `owner_job_cli.py` 异常消息脱敏与 `dashboard_configuration.py` 路径 `resolve()` 重复系统调用瓶颈。
- Wave 2 (`8a63af5e`)：删除 `iqs_temporal_vendor/` 与 `dashboard_temporal.py`（`-1,283` LOC），提取只读叶模块 `worker_catalog.py` 彻底打破 `workbench/` 5 文件循环依赖至 **0 环**，清除 `shared_company_config` 残留布线，收敛 `pyproject.toml` 为 3 个在用控制台入口（`iqs-query`、`iqs-thin-scan`、`iqs-workbench`）。

### 保留与兼容边界（路线 1）

- **`investment-dashboard`**：全部 17 个 `/api/product/*` HTTP 路由 + `scripts/owner_job_cli.py`（`iqs-job/1`）+ `dashboard_return_bridge.py` 100% 保持兼容（Dashboard 侧 219 项离线 IQS/QuickScan/Universe/M8-Job 测试全绿）。
- **`StockQAbyLLM`**：`scripts/answer_validation.py`（`iqs.answer-validation-api/1.1.0`）与 `main_with_llm.py` / 6 个 `quick_scan_*_cli` 协作边界保持兼容（详见 `C:\Projects\StockQAbyLLM\STATUS.md`）。
- **61 道结构化事实题**：`questions/facts.json`（61 题）、`background_worker` `facts` stage 与 `query_facts_contract.py` 完整保留。
- **主力机 `StockWiki`（本次未改）**：完整保留 `stockwiki.quick_scan_*_cli` 协议、`query_contract_cli` / `refresh_contract_cli` 及 `observations.sqlite` / `scan.sqlite` / `work.sqlite` 兼容；回到主力机后仅需在 `StockWiki` 侧对照验证一次联调即可。

### 离线验收摘要

- `compileall -q scripts`：PASS；Tarjan 循环依赖：`0`。
- 8 项 CLI 冒烟（`open_dashboard --plan`、`owner_job_cli`、`question_sets validate`、`iqs_background_worker`、`thin_scan`、`query_contract_cli`、`refresh_contract_cli`、`standard_answers`）：**8/8 PASS**。
- 核心离线测试（背景 worker、insights、overgating、owner、job facade、job CLI、delivery、prepare、execution、facts contract、redaction、rollover、question sets、standard answers、clean-wheel 安装冷恢复）：**609 passed, 17 skipped (缺本地 StockWiki), 0 failed**。
