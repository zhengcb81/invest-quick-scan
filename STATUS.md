# invest-quick-scan 当前状态（PWF）

> 最后更新：2026-12-24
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

### 提交记录（已同步推送至 `origin/master`）

- Wave 0 (`1f90b144`)：归档基线 Tag `archive/pre-simplification-2026-12-23`，清理 `docs/implementation/`（301.94 MB）、`docs/plans/`、`runs/` 快照、`tools/anti_trick_gate_spec/` 与旧 PWF，迁移 3 个纯 stdlib 测试辅助至 `tests/support/` 与有效夹具至 `tests/fixtures/`。
- Wave 1 (`5f4844ff`)：删除零调用死子包（`experiments/`、`tools/`、`acceptance/`），退役 `shared_company_*` 与旧独立 UI（`workbench_snapshot*`、`view_quick_scan`），`open_dashboard.py` 默认以 API-only 模式服务 `investment-dashboard`，删除 71 个死顶层 shim、9 个无用 Schema、`owner_tests/` 与 67 个过时测试；顺带修复 `owner_job_cli.py` 异常消息脱敏与 `dashboard_configuration.py` 路径 `resolve()` 重复系统调用瓶颈。
- Wave 2 (`8a63af5e`)：删除 `iqs_temporal_vendor/` 与 `dashboard_temporal.py`（`-1,283` LOC），提取只读叶模块 `worker_catalog.py` 彻底打破 `workbench/` 5 文件循环依赖至 **0 环**，清除 `shared_company_config` 残留布线，收敛 `pyproject.toml` 为 3 个在用控制台入口（`iqs-query`、`iqs-thin-scan`、`iqs-workbench`）。

### 保留与兼容边界（路线 1）

- **`investment-dashboard`**：全部 17 个 `/api/product/*` HTTP 路由 + `scripts/owner_job_cli.py`（`iqs-job/1`）+ `dashboard_return_bridge.py` 100% 保持兼容（Dashboard 侧 219 项离线 IQS/QuickScan/Universe/M8-Job 测试全绿）。
- **`StockQAbyLLM`**：`scripts/answer_validation.py`（`iqs.answer-validation-api/1.1.0`）与 `main_with_llm.py` / 6 个 `quick_scan_*_cli` 协作边界保持兼容（详见 `C:\Projects\StockQAbyLLM\STATUS.md`）。
- **62 道结构化事实题**：`questions/facts.json`（`1.1.0`，62 题，含 `FACT_AEROSPACE_DEFENSE`）、`background_worker` `facts` stage 与 `query_facts_contract.py` 完整保留。
- **主力机 `StockWiki`（本次未改）**：完整保留 `stockwiki.quick_scan_*_cli` 协议、`query_contract_cli` / `refresh_contract_cli` 及 `observations.sqlite` / `scan.sqlite` / `work.sqlite` 兼容；回到主力机后仅需在 `StockWiki` 侧对照验证一次联调即可。

### 买方视角题库与排行榜第一阶段升级（2026-12-23 ~ 2026-12-24，Wave A 已完成）

- **排行榜双分数 + 关键否决封顶 + `trend` 透出**：`iqs_queries.py` 通过 SQLite `json_extract` 提取 `confidence`/`trend`；`dashboard_iqs_insights.py` 计算核心加权 `quality_score`（排除杜邦/波特诊断题，`IQS_12/13/16` 及其类型替换题 ≤3 分触发红标并封顶 `4.5`）、`attractiveness_score`（估值/预期 60% + 成长/拐点 40%）与 `improving_count`/`deteriorating_count`，并与 `investment-dashboard` OpenAPI 契约/适配器/前端同步。
- **按维度分层 TTL**：`valuation` / `market_expectations` 14 天，`growth` / `cyclical` / `turnaround` / `distressed` / `recovery` 以及 3 套排雷透镜（`accounting_redflags_deep` / `governance_redflags_deep` / `solvency_stress_deep`）90 天，慢变量、复利深挖透镜与事实题 180 天（可经 `quick_scan_refresh.json` 覆盖）。
- **三层拓扑题库与声明式条件触发器（`3.6.0` / `router 2.9.0` / `69 模块 · 291 题 · 62 事实题`）**：
  - **七大跨行业超级复利原型雷达（`moat_archetypes` `1.1.0`，`ARCH_01..07`）**：在 `ARCH_01..04`（友好中介、低占比关键部件、高值耗材/售后、多边网络效应）基础上新增 `ARCH_05`（规模经济共享）、`ARCH_06`（稀缺特许与无痛提价收费站）、`ARCH_07`（深度工作流嵌入与生态标准锁定），均为 `common_extensions` 诊断题（不适用返 `not_applicable`、零惩罚、不进 24 核心分母）；IQS 与 `investment-dashboard` 排行榜已全部同步为 7 原型徽章与筛选。
  - **新增行业模块 `aerospace_defense`（国防军工与航空航天，4 题 + `FACT_AEROSPACE_DEFENSE`）**，全库 `facts.json` 升版 `1.1.0`（`62` 题，覆盖全部 22 行业/8 类型/6 生命周期）。
  - **新增 14 套条件触发 3 题透镜（共 18 套透镜、54 题，常规无关公司 0 增题/0 开销）**：
    - 3 套新增复利原型深挖：`scale_shared_deep`、`toll_pricing_deep`、`workflow_lockin_deep`（`ARCH_05..07 ≥ 5.0` 触发）；
    - 3 套核心红旗排雷：`accounting_redflags_deep`（`IQS_12` 构念及类型替换题 `≤ 4.0`）、`governance_redflags_deep`（`IQS_13 ≤ 4.0`）、`solvency_stress_deep`（`IQS_16` 构念及类型替换题 `≤ 4.0`），90 天 TTL；
    - 2 套跨行业 Alpha 透镜：`global_expansion_deep`（`cross_border` 叠加触发）、`shareholder_yield_asset_deep`（`IQS_22` 构念及类型替换题 `≥ 7.0` 深度价值/假便宜甄别触发）；
    - 6 套高异质性行业子类型透镜：`semi_equip_mat_deep`（半导体设备/材料）、`semi_foundry_osat_deep`（晶圆代工/封测）、`pharma_biotech_deep`（创新药/Biotech）、`healthcare_services_cxo_deep`（医疗服务/CXO）、`premium_baijiu_luxury_deep`（高端白酒/奢侈品，新增 `consumer.baijiu_luxury` 子类型）、`exchange_data_infra_deep`（交易所/清算/金融数据基础设施）。
  - **声明式触发配置 `questions/lens-triggers.json` 与排行榜透镜预警 `lens_alerts`**：取代 `worker_catalog.py` 硬编码字典，统一管理 `observation_triggers`（支持 `question_id` 与 `construct_id` 跨类型替换题匹配）、`subtype_lenses` 与 `overlay_lenses`，通过原生 `enabled_lenses` 透传至 `background_worker` → `dashboard_prepare` → `routing`；排行榜（IQS + `investment-dashboard`）在不改动 `quality_score` 核心分母的前提下，将已触发透镜的低分项（均分 `≤ 4.5` 或最低单题 `≤ 3.0`）直接透出为 `lens_alerts` 红/黄预警徽章并支持 `exclude_lens_alerts` 过滤，有效补防无造假慢失血陷阱与 LLM 5–7 分压缩场景。
  - **已发布 `3.6.0` / `router 2.9.0` 不可变包**：library：`pkg_8bf4e69e9004feadebbc937d9d1e1de07aca6e5f929942b6fe4012f853df8917`；routing：`pkg_854ea6ff63f4c2aa3bdfbaa38c121723d5909ed943d01e8a7becba965b51b3c1`；含事实库：`pkg_435f7789dc3e72167b77fcb71443e9143b19f1af15d3d58dd4cb7f769b9d4ed9`。旧 `3.2.1`/`3.3.0`/`3.4.0`/`3.5.0` 包完整保留；后台对纯金融/控股跳过物理供应链事实题 `FACT_04..09`。Wave B（既有题干去重与 `StockWiki` 实证核验）已登记至 `docs/ACTIVE_PLAN.md`。
- **60 家三地历史红绿对抗评测体系（`benchmarks/red_green/cohort.v1.json` + `scripts/red_green_benchmark.py`）**：覆盖 A 股 / 港股 / 美股各 10v10（30 真长牛 vs 30 价值陷阱/伪牛股，涵盖 9 类复利模式与 8 类陷阱分型、5 类公司主体、18 个行业），支持离线 5 场景压力仿真（`validate`/`simulate`）与主力机外部 LLM 防泄漏两段式实盘评测（`prepare-live` Pass1/Pass2 + `evaluate-live` 含 AUC/分市场/陷阱分型/5–7 压缩检测/事后引用泄漏审计/单题区分力排名 + 多模型横向 `compare`），详见 `docs/RED_GREEN_BENCHMARK.md`。

### 离线验收摘要

- `compileall -q scripts`：PASS；Tarjan 循环依赖：`0`。
- 8 项 CLI 冒烟（`open_dashboard --plan`、`owner_job_cli`、`question_sets validate`、`iqs_background_worker`、`thin_scan`、`query_contract_cli`、`refresh_contract_cli`、`standard_answers`）：**8/8 PASS**。
- 核心离线测试（背景 worker、insights、overgating、owner、job facade、job CLI、delivery、prepare、execution、facts contract、redaction、rollover、question sets、standard answers、clean-wheel 安装冷恢复）：**609 passed, 17 skipped (缺本地 StockWiki), 0 failed**。
