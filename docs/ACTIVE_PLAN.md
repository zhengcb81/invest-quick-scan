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

## 买方视角题库与排行榜演进（2026-12-23）

### 第一阶段（已完成，不破坏主力机 `StockWiki` 历史观测）

- **排行榜双分数 + 关键否决封顶 + `trend` 透出**（`invest-quick-scan` + `investment-dashboard` 同步）：
  - `iqs_queries.py` 通过 SQLite `json_extract`（含 `json_valid` 保护）提取 `answer.confidence` 与 `answer.trend`。
  - `dashboard_iqs_insights.py` 计算 `quality_score`（六维核心构念 `QUALITY_WEIGHTS` + 置信度加权，排除杜邦/波特诊断题）、`attractiveness_score`（估值/预期 60% + 成长/拐点 40%）、关键否决封顶（`IQS_12` / `IQS_13` / `IQS_16` 及其 `types` 替换题任一 ≤ 3 分触发 `veto_flags` 并将 `quality_score` 封顶 `4.5`）及 `improving_count` / `deteriorating_count`，同时保留 `avg_reported_score` 兼容。
  - 同步更新 `investment-dashboard` 的 `contracts/openapi.yaml`、`backend/dashboard/generated/`、`apps/web/src/generated/openapi.ts`、adapter 与前端排行榜（默认按质量分排序，展示质量分/否决红标/吸引力分/趋势计数）。
- **按维度分层 TTL**（`worker_catalog.py` + `background_worker.py`）：
  - 默认分层策略：`valuation` 与 `market_expectations` 14 天（336h），`growth` / `cyclical` / `turnaround` / `distressed` / `recovery` 90 天（2160h），其余慢变量与事实题 180 天（4320h）；支持通过 `quick_scan_refresh.json` 覆盖或设置 `use_dimension_ttl: false` 回退统一 TTL。
- **纯独立联网 `market_expectations`（`EXP_01..04`）、`moat_archetypes`（`ARCH_01..04`）及 4 套条件触发深挖透镜（12 题）**：
  - `market_expectations`（`3.3.0`）与 `moat_archetypes`（`3.4.0`，覆盖四大跨行业复利护城河原型：友好中介 `ARCH_01`、复杂系统低占比关键部件 `ARCH_02`、高值耗材与装机后服务年金 `ARCH_03`、单边/双边/三边网络效应 `ARCH_04`）均以 `common_extensions`（`activation.mode=automatic`，`priority=2`）自动挂载到所有路由公司的 `full` 扫与后台 `specialized` 阶段，不依赖跨仓注入，不改变 24 个核心构念分母；其中 `moat_archetypes` 为 `diagnostic` 扩展（180 天 TTL），不适用必须返回 `not_applicable`（零惩罚），已评分项由 IQS 与 `investment-dashboard` 排行榜自动提炼为【已验真 `≥7` / 部分 `5-6` / 伪原型警示 `≤4`】徽章并支持按原型与门槛一键筛选。
  - **三层拓扑 + 声明式条件触发体系（`3.6.0` / `router 2.9.0` / `69 模块 · 291 题 · 62 事实题`，Wave A 完成）**：
    - `moat_archetypes`（`1.0.0 -> 1.1.0`）扩充为七大跨行业超级复利原型雷达：`ARCH_01..04`（原字节不变）+ `ARCH_05`（规模经济共享）、`ARCH_06`（稀缺特许与无痛提价收费站）、`ARCH_07`（深度工作流嵌入与生态标准锁定）；`invest-quick-scan` 与 `investment-dashboard` 排行榜已全面同步为 7 原型徽章与筛选。
    - 新增行业模块 `aerospace_defense`（国防军工与航空航天，`AEROSPACE_DEFENSE_01..04`）及对应事实题 `FACT_AEROSPACE_DEFENSE`（`facts.json` 升版 `1.1.0` 共 62 题）。
    - 新增 14 套 3 题条件透镜（与既有 4 套共 18 套透镜、54 题，全部为 `kind: "lenses"` + `diagnostic`，常规路由默认关闭、无关公司零开销）：
      - 3 套新增复利原型深挖：`scale_shared_deep`（`SCALESHR_01..03`）、`toll_pricing_deep`（`TOLLPRIC_01..03`）、`workflow_lockin_deep`（`WORKFLOW_01..03`）；
      - 3 套核心红旗排雷（90 天 TTL）：`accounting_redflags_deep`（`ACCTFLAG_01..03`）、`governance_redflags_deep`（`GOVFLAG_01..03`）、`solvency_stress_deep`（`SOLVENCY_01..03`）；
      - 2 套跨行业 Alpha 透镜：`global_expansion_deep`（`GLOBALEX_01..03`）、`shareholder_yield_asset_deep`（`SHYIELD_01..03`）；
      - 6 套高异质性行业子类型透镜：`semi_equip_mat_deep`、`semi_foundry_osat_deep`、`pharma_biotech_deep`、`healthcare_services_cxo_deep`、`premium_baijiu_luxury_deep`（新增 `consumer.baijiu_luxury` 子类型）、`exchange_data_infra_deep`。
    - 新增声明式触发规则文件 `questions/lens-triggers.json`（`observation_triggers` 支持 `question_id` 与跨类型替换题 `construct_id` 匹配，含回测校准后的 `IQS_22 ≥ 7.0` 深度价值与假便宜排查阈值 + `subtype_lenses` + `overlay_lenses`），由 `worker_catalog.resolve_triggered_lenses` 统一解析并通过原生 `enabled_lenses` 链路驱动 `background_worker` 与 `dashboard_prepare`（受 `MAX_TRIGGERED_LENSES = 8` 安全上限保护，红旗排雷优先）；并在 IQS 与 `investment-dashboard` 排行榜直接透出 `lens_alerts`（已触发透镜均分 `≤ 4.5` 或最低单题 `≤ 3.0` 的红/黄预警徽章，配 `exclude_lens_alerts` 筛查开关，不改 `quality_score` 核心分母）。
  - 已发布 `3.6.0` / `router 2.9.0` 不可变包（library：`pkg_8bf4e69e...`；routing：`pkg_854ea6ff...`；含事实库：`pkg_435f7789...`）与 **`3.7.0` / `router 2.10.0` 双轨反转不可变包（`71 模块 · 297 题 · 62 事实题`）**：
    - 新增 2 套条件触发 3 题反转深挖透镜（`cycle_clearing_deep` `CYCCLR_01..03` + `turnaround_viability_deep` `TURNVIA_01..03`，90 天 TTL）与声明式 `module_lenses` 规则（`cyclical` / `turnaround` / `declining` + `overlay_lenses.distressed` 自动触发，非周期稳态白马 0 增题/0 开销）；
    - 在 `dashboard_iqs_insights.py` 与 `investment-dashboard` 原生新增双轨 `reversal_score` / `reversal_status` / `reversal_flags`（不改动 `quality_score` 与 `attractiveness_score`），内置 **三道防接飞刀硬闸门**：`structural_disruption`（封顶 `3.5`、`blocked`）、`equity_wipeout_or_veto`（封顶 `3.8`、`blocked`）、`chronic_trough_or_bleeding`（封顶 `4.8`、`premature`），配 24 家三地历史周期底部与困境反转红绿对抗池（`benchmarks/red_green/cyclical_turnaround.v1.json`）实证通过（`REV_AUC = 1.0`）；
    - `3.7.0` 不可变包：library：`pkg_4040c7779f49e09eb3f9e0d5307dd8743b21e6251b85c63f5661ee62f6b6cb92`；routing：`pkg_e23ca5169afd75326d5ad1bf20275145821feece34fa15ead4a4f1719ad828fa`；含事实库：`pkg_5c64dd8ff9dd45230c1cb4fa563f2ed5aa0f1c81fb16937af142faed4d121125`。
    - **`3.9.0` / `router 2.12.0` AIDD 五维卡脖子升级包（`73 模块 · 307 题 · 22 透镜 · 62 事实题`）**：在 `3.8.0` 两条 AIDD 透镜基础上无破坏 Minor 升级至 `1.1.0`（各追加 `04` 跨模态反绕开与竞品进入胜出壁垒、`05` TSMC/HBM 级供给紧缺 5 年高营收增速+底层造血力+PEG/PSG 估值匹配，非 AIDD 公司 0 增题/0 开销）；library：`pkg_3e23507aafab777494529010c27a932ad27cd426b854c4ae7611868a60b65398`；含事实库：`pkg_3a696621d9169f0164715129768c10c27f22c2950d6eb57f698f1a2f43a67c24`。
    - **`3.10.0` / `router 2.13.0` AI 软件与知识服务重塑升级包（`75 模块 · 317 题 · 24 透镜 · 62 事实题`）**：新增 2 套 5 题条件触发透镜 `ai_software_moat_deep`（`AISOFT_01..05`）与 `ai_knowledge_intermediary_deep`（`AIKNOW_01..05`，90 天 TTL，8 项行业子类型声明式触发，无关公司 0 增题/0 开销）；library：`pkg_ccf367e4f99ca4499287a3c00a521e94463b718165ce254defb89202ab52ec1c`；含事实库：`pkg_f80096098a50f06481aa8f8fbca41e68c14f6e99d9d286080af5ec3c13f8f4c7`。
    - **`3.11.0` / `router 2.14.0` 可持续高股东回报升级包（`75 模块 · 319 题 · 24 透镜 · 62 事实题`，2026-12-26）**：无破坏 Minor 升级 `shareholder_yield_asset_deep`（`1.0.0 -> 1.1.0`，保留 `SHYIELD_01..03` 并追加 `SHYIELD_04` 中周期抗竞争侵蚀反融冰块/周期顶假高息 + `SHYIELD_05` 未来 3–5 年 CapEx 可控度与税后实得股东总回报），`lens-triggers.json 1.4.0` 新增 `IQS_14 ≥ 8.0`（含 `HOLDING_04`）声明式触发，并将永久红绿对抗基准扩充至 **138 家**（`cohort.v1.json 5.0.0`，新增 18 家 `shareholder_yield.v1.json`）；library：`pkg_8cf141d9fa110ca5aa4764f20ad42cbf59a5c2625fadad824f5af5484e3b3dba`；routing（`2.14.0`）：`pkg_b0bd59a1b5d4f419dac834f283b7bbae543dceb11d6f0629c5171e068d90ad98`；含事实库：`pkg_92b250736ee731ca841bdf711211b3f2f7c7519a1003df9ac2088c7d32077aca`。
    - **`4.0.0` / `router 2.16.0` 即插即用 SSOT 架构重构、去重原子化与双轨透镜门禁升级包（`80 模块 · 336 题 · 29 透镜 · 64 事实题 · 44 标准指标`，2026-12-26，已在本机提前落地完成）**：通过 `question-module.schema.json` `metadata` + `scripts/sync_and_publish_bank.py` 实现“1 个 JSON 文件 + 1 条同步发布命令、0 行 Python 改动”即插即用扩展任意新投资框架；将历史包发布校验提速 `14x`（`134s -> 9.4s`）；退役冗余 `recovery` 与 `global_expansion_deep`（并入 `cross_border 4.0.0`），`OPERATING_03_V4` 直接替代 `IQS_10` 消除三遍 ROIC，`overlays/*` 与 `stages/*` 全面去重，6 套复合透镜原子化至单题 ≤ 51 字，新增 4 套高频行业子类型原子透镜（连锁零售/餐饮、电力电网/AI 基建、特种配方材料、银行分化），上线 `supersedes_lenses` 互斥抑制、`MAX_TRIGGERED_LENSES=4`、多标签 `business_subtypes`、纯核心分 `core_quality_score` + 动态透镜封顶门禁（排雷 `≤4.5` / 颠覆与冰块 `≤5.0`），并将 `facts.json` 与 `metric-registry.json` 升版 `2.0.0`；library（已激活于 `current.json`）：`pkg_07f48e8b478ff046125197146cf7eb9074b299b3a9525af973296338fc382299`；routing（`2.16.0`）：`pkg_755f69e25cacbad3b17a0b4557c1432df75899d89dc2b72990c6ec9064d3210c`；`2.16.0` 含事实库：`pkg_676768b4c232734ca52ab1f2a250c71607720f89db4d6d6bb25369b8df10b3c7`（历史 `3.0.0`–`3.12.0` 全部包完整保留可读）。注：切至新包仍按方案 1 待回主力机完成 `StockWiki` 跨仓实证核验后再统一修改生产 `dashboard.local.json` 中的 `module_package_id`。
    - **`3.12.0` / `router 2.15.0` 买方二阶段反向情景、催化量化与组合仓位引擎升级包（`76 模块 · 324 题 · 25 透镜 · 62 事实题`，2026-12-26）**：新增人工激活 Stage-2 透镜 `buy_side_inversion_catalyst_deep`（`BSIC_01..05`，30 天 TTL，一阶段快筛 0 增题/0 开销）与纯 stdlib 确定性量化引擎 `scripts/iqs_scan/foundation/buy_side_scenarios.py`（二次方左尾半标准差 $\sigma_{\text{down}}$、风险调整有效回报率 $Y_{\text{eff}}$、Kill-Switch 尾险单票 `≤8%` 硬限仓、1/4 凯利+同簇上限模型组合与相关性压力测试），并完成四大专题 128 家候选池买方复筛与 ¥100 万模型组合（`reports/2026-12-26_buy_side_inversion_v312/`）；library（已激活于 `current.json`）：`pkg_10ba3a6f98bd3043a5e3b50107176423a2b7f8c10581cbf0380d233d02c85ba3`；routing（`2.15.0`）：`pkg_e438fd8ae1f31ed9ca5ae6cffeb0973193c026a047b64bd67c119757cccc32d8`；含事实库：`pkg_cfffe0f561239036f489006cb316750f794a1b37bef223e9fcae121567c256f8`。旧 `3.2.1`–`3.11.0` 包完整保留。注：切至新包仍按方案 1 待回主力机完成第二阶段（Wave B）后再统一修改生产 `dashboard.local.json` 中的 `module_package_id`。
- **零破坏路由与事实过滤**：
  - `industrial`（`3.2.0`）适用范围明确排除半导体专用设备（归属 `semiconductors` + `equipment` 子类型）。
  - 后台 `worker_catalog.py` 对纯金融与控股类型（`bank` / `insurer` / `capital_markets` / `holding`）自动跳过物理制造供应链事实题 `FACT_04..09`，不动 `questions/facts.json` 字节以零触发既有经营公司重答。

### 第二阶段（回主力机接通 `StockWiki` 后实施）

1. **实证诊断与外部 LLM 红绿对抗实盘评测（先看真实数据再改题干）**：
   - 使用新增的 60 家三地历史红绿对抗评测体系（`scripts/red_green_benchmark.py`，详见 `docs/RED_GREEN_BENCHMARK.md`）在主力机用外部 LLM 跑两段式历史 `as_of` 实盘评测（`prepare-live pass1 -> pass2 -> evaluate-live -> compare`），并同步从 `StockWiki` 的 `scan_observations.sqlite` 拉取各题真实分数分布（重点统计 1–4 分与 8–10 分出现频率，通过 `compression_audit` 核验 LLM 是否存在 5–7 分压缩、通过 `hindsight_leakage_audit` 核验时间截止日泄漏率、通过 `per_question_discrimination` 排名定位高/低区分力单题）；若确认压缩，在 `StockWiki` 侧引入横截面分位校准与跨期多季度恶化趋势追踪（`T-2 -> T-1 -> T0`）。
2. **保留杜邦（7 题）+ 波特（5 题）必选，对其余模块实施去重与提纯**（涉及既有题干修订与新 major/minor 题库发布）：
   - `IQS_04`：收窄至行业资本周期、退出壁垒与利润池扩张/萎缩趋势，避免与 `PORTER_01/04/05` 重复。
   - `OPERATING_03`：作为 `types` 模块题目直接 `replaces: ["IQS_10"]`，消除一般经营公司连问三遍资本回报。
   - `CONTROLLED_01` 与 `CONCENTRATED_01`：与 `IQS_13` / `IQS_17` 几乎逐字重复，予以退役（留 tombstone），保留各自模块 02/03 增量视角。
   - `DISTRESSED_01` / `CYCLICAL_02` / `TURNAROUND_02`：与 `IQS_16` 分工，分别聚焦违约豁免/破产触发线、低谷成本曲线现金盈亏平衡点、修复现金跑道与扭亏节点。
   - `MATURE_02` / `CYCLICAL_03` / `ACQUISITIVE_01`：与 `IQS_14` 分工，分别聚焦分红与回购估值纪律、逆周期 Capex 纪律、历史并购后 ROIC 与商誉减值。
   - `IQS_20` vs `IQS_21`：拆清边界——`IQS_20` 专注增长驱动的商业验证与量价转化，`IQS_21` 专注增量资本回报（ROIIC）与再投资跑道。
   - `CYCLICAL_04` / `DECLINING_04`：分别收窄为中周期正常化倍数（防峰值低 PE 陷阱）与 Run-off NAV 清算底线；`IQS_22` 改锚定公开可检索估值倍数（PE/PB/EV-EBITDA 对比 5 年分位与同行）+ 强制核验报价日与股本。
   - `LISTING_STRUCTURE_03`：补充 A+H 折溢价与选股通道视角；`facts.json` 升版 `1.2.0` 将 `FACT_04..09` 正式限定到非金融/非控股类型（`1.1.0` 已在 Wave A 补齐 `FACT_AEROSPACE_DEFENSE`）。
   - 剩余行业子类型深化：半导体（设备/材料/代工/封测）、医疗（创新药/医院与 CXO）、高端白酒与奢侈品、交易所与金融数据 6 套子类型透镜已在 Wave A（`3.6.0`）上线；Wave B 补齐剩余 `materials`（大宗周期原料 vs 专用配方/友好中介零售型建材）与 `bank` 核心股价驱动 KPI，并在生产 `dashboard.local.json` 中为重点公司标注 `routing_profiles[*].business_subtype` 以自动激活上述子类型透镜。

## 回到主力机（`StockWiki` + 外部 LLM 环境）按顺序执行清单（2026-12-27 已于本地 `StockWiki` 检出后顺序完成）

1. **Step 1 — 跨仓联调验证、回归修复与 `investment-dashboard` 同步（✅ 已完成，2026-12-27）**：
   - 补跑并修复所有曾因缺少 `StockWiki` 跳过的跨仓测试：发现并修复 Wave 1 遗留跨仓回归（恢复 `scripts/subject_dispatch_cli.py`、`scripts/route_store_handoff.py` 及 3 份 Wire Schema：`route-store-validation` / `route-store-cli` / `module-refresh`），更新 3 份 `StockWiki` 夹具测试适配 schema-7+ 成员请求与只读遥测日志；`test_vendor_subject_dispatch`（19/19）、`test_dashboard_owner` + `test_dashboard_company_result`（107/107）、`test_dashboard_prepare` 真实三仓准备链、`StockQAbyLLM` `tests/composition/test_ready_checkpoint_freshness.py`（2/2）、`StockWiki` 核心套件（318/318 非 `docx` + `test_data_contract`）及 `company-wiki` CWP 契约套件均已验证通过，确认 `StockWiki` 无对已退役 `shared_company` / `iqs_temporal_vendor` / `workbench_snapshot` / `anti_trick_gate_spec` 的残留调用。
   - 同步 `investment-dashboard` OpenAPI 契约、生成校验器、`synthetic.py` 与前端 React 组件至 `IQS v4.0/v4.1`（新增 `core_quality_score`、`lens_veto_flags`、`lens_veto_capped`、`paradigm_disruption`、`unit` 与「透镜封顶」展示）；注：当前离线环境未装 `node_modules` 与 `fastapi`，有网/主力机环境下执行 `npm ci && npm run build` 与 `vitest` / FastAPI 路由测试即可完成前端构建验证。
2. **Step 2 — 138 家永久红绿对抗评测 + `StockWiki` 真实数据实证审计（✅ 离线代码与数据审计完成；外部 LLM 实盘待配置 API Key）**：
   - 完成 `StockWiki` 全部 15 家真实追踪公司审计（8,709 条证据、3,317 条审稿决策）；确认 `/data/quick_scan/*.sqlite*` 属 `.gitignore` 运行期数据，新克隆仓无现成 `scan_observations.sqlite`（校准 CLI 诚实返回 `observation_store_missing`）。
   - 完成 138 家永久对照池（`cohort.v1.json 5.0.0`）`IQS v4.1.0` 五场景压测：`normal` / `optical_trap_illusion` / `wave_b_stockwiki_normal` 全指标 `AUC = 1.0`，`llm_5_7_compressed` 下 `Q_AUC = 0.9999` / `V360_AUC = 1.0` / `REV_AUC = 1.0`（`5-7 占比 77.44%` 触发 `compression_warning`）；实证定位最低单题区分力 `IQS_22`（`AUC = 0.7886`），直接验证 Wave B 估值重锚必要性。注：待配置外部 LLM API Key 后可随时一键补跑 `prepare-live -> evaluate-live -> compare`。
3. **Step 3 — `StockWiki` 侧去压缩校准、纵向慢失血追踪与子类型路由配置（✅ 已完成，2026-12-27）**：
   - 在 `StockWiki` 新增只读 SQLite 校准模块 `stockwiki/quick_scan_calibration.py` + `stockwiki/quick_scan_calibration_cli.py` + `tests/test_quick_scan_calibration.py`（4/4 PASS + `ruff`/`mypy`/`validate-framework` 全绿），支持横截面 5–7 分压缩检测、分位/Z-score 去压缩与底部分位 `compressed_veto_flags` 恢复（保留原始 `reported_score`）及 `T-2 -> T-1 -> T0` 跨期恶化趋势追踪（`stable` / `watch` / `slow_bleed_warning` / `severe_deterioration`）。
   - 通过 `scripts/stockwiki_bridge.py` 为 `StockWiki` 全部 15 家公司生成并校验通过的 `business_subtype` 路由档案（自动激活半导体设备/代工、周期出清、创新药/AIDD/CXO、AI 知识中介/交易所/软件护城河透镜）。
4. **Step 4 — Wave B 核心构念边界收口、`IQS v4.1.1` 发布、一次性切包模板与入库桥（✅ 已完成，2026-12-27）**：
   - `v4.0.0` 已落地 `types`/`overlays`/`stages`/`facts.json 2.0.0` 与全部子类型透镜；本次在 `questions/scoring-contexts.json` 追加 `global` 规则 #6 明确 `IQS_04` vs 波特、`IQS_20` vs `IQS_21`、`IQS_22` 硬估值倍数/报价日/稀释股本，并发布不可变 **`IQS v4.1.1 / router v2.18.0`** 三套正式包（生产目标 fact-bank：`pkg_abeabcb0897112dc9e99af9eb4a5ba232b1df022c634abc75a20f8f4b6cb1de7`），不破坏既有 `IQS_01..24` ID 与历史跨期序列。
   - 生成一次性锁定 `v4.1.1` fact-bank 的生产配置模板 `config/dashboard.local.template.json` 与可复现入库交付物 `reports/2026-12-26_buy_side_inversion_v312/stockwiki_onboarding_handoff_v411.json`（30 只 ¥100 万模型组合唯一标的：1 家已跟踪 `603259.SH` + 29 家待入库 `stockwiki.dashboard_onboarding/1` 载荷；后续复制模板为本机 `config/dashboard.local.json` 并执行 `scripts/stockwiki_bridge.py submit-handoff` 即可零手工投入生产）。

## 下一阶段投研闭环演进计划（2026-12-27）

### 第一步：四大 ¥100 万组合 `IQS v4.1.1` 全量精准补检与重优化（✅ 已完成，2026-12-27）

- 交付目录：`reports/2026-12-27_v411_ai_societal_stress_test/`（含 `run_v411_stress_test.py`、`v411_profiles.py`、`v411_stress_test_results.json`、`v411_ai_societal_stress_test.md`、`v411_ai_societal_stress_test.html` 及更新后的 `stockwiki_onboarding_handoff_v411_post_stress.json`）。
- 对原四大组合全部 **30 只持仓** + **12 只新晋持仓/战略替补与 Grade-D 硬封顶校准锚（共 42 家，100% 覆盖调仓前后持仓）** 实跑真实 `v4.1.1` 引擎（`worker_catalog.resolve_triggered_lenses` + `dashboard_iqs_insights` 透镜硬门禁 + `buy_side_scenarios` 确定性重优化）：
  - 30 只原持仓中 10 只触发 `ai_societal_deflation_deep` 深挖、**0 只**触发硬封顶（校准锚 `02076.HK BOSS直聘-W` 以 `AISOC_01=3.0` 触发 `lens_veto_capped=True` 封顶 `5.0`，验证门禁生效）；7 只命中 v4.0 新子类型透镜（银行分化/电网AI基建/特种材料）全员高分通过；
  - 实盘财报 + Wave B `IQS_20/22` 纠偏 5 项实质发现：`TLX.AX`（收购 ITM 增发 1.058 亿股约 31% 摊薄）触发 Kill-Switch 调降至 `8.0%`（`EUZ.DE` 升至 `16.0%`、现金升至 `28.0%`）；轨道 4 中 `00855.HK` 中国水务（FY26 直饮水溢利 -49.7%）、`600566.SH` 济川药业（9M-26 营收仍 -7.5%）、`600309.SH` 万华化学（3.08 万国企用工刚性 + 63.4% 负债率 + 307 亿 FY25 CapEx）转入观察待价，确定性引擎自动晋级 **`300037.SZ` 新宙邦（10.0%）**、**`00700.HK` 腾讯控股（9.9%）** 与 **`02378.HK` 保诚（10.5%）**；轨道 1 与轨道 3 全部持仓稳健通过（`00667.HK` 补记 `china_rigid_labor_policy` 因子严控上限）。

### 第一步（续）：`IQS v4.2.0` 跨行业 AI 正负冲击全生态升级、174 家红绿基准与范围 B 全量重扫（✅ 已完成，2026-12-27）

- **题库发版（`IQS v4.2.0 / router v2.19.0`，85 模块 · 357 题 · 33 透镜 · 64 事实题）**：`ai_societal_shock_radar` 升至 `1.1.0`（追加 `AISHOCK_05/06` 双向雷达）、`ai_societal_deflation_deep` 升至 `1.1.0`（追加 `AISOC_05` 5 类人群传导），新增 3 套高泛化原子透镜 `ai_cyber_agentic_security_deep`、`ai_science_eda_simulation_deep`、`ai_media_agentic_commerce_deep`（均含 `scoring_gate: 5.0` 封顶）；生产目标 fact-bank 不可变包已更新至 **`pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe`**，并同步刷新 `config/dashboard.local.template.json`。
- **174 家永久红绿对抗基准（`cohort.v1.json 6.0.0`）**：新增 36 家 `ai_frontier_ecosystem.v1.json`（CN/HK/US 各 6v6，零重复代码），常规/5–7 压缩/表观陷阱三场景全部 **`AUC = 1.0000` / 陷阱召回 `100%` / 误杀 `0%`**，174 家全集压缩场景 `V360_AUC = 1.0000`、`Q_AUC = 0.9999`。
- **范围 B 全量零抄近道重扫（`reports/2026-12-27_v420_ai_frontier_rescan/`）**：完成 1,194 家 A+H 双向雷达与五类人群重扫（🚀瓶颈赢家 147｜🛡️免疫 570｜⚖️中性 101｜⚠️人群暴露 366｜🚨高危震中 10，5 家原高分标的硬封顶 5.0）、既有 128 家买方池双向升级，以及全新 **轨道 5（全球 AI 跨行业生态 ¥100 万组合：10 只标的、年化 E[R] 19.25%、赔率 4.73x、现金 3.0%）** 与 `stockwiki_onboarding_handoff_v420_track5.json`。

### 第二步：将压测精选核心持仓与 85 家外部 LLM 实测队列衔接 `StockWiki` 与 `revenue-forecast`（🟡 进行中 — 2026-12-28 已完成生产切包、85 家实测补漏、Dashboard `/reports` 集成与 Batch 1+2 共 37 家入池）

- **2026-12-28 已落地闭环**：
  1. **生产切包完成**：本机 `config/dashboard.local.json` 已切换至 `IQS v4.2.0` fact-bank 不可变包 `pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe`；
  2. **Dashboard 策略报告库上线（`m11 · /reports`）**：新增只读索引 API（`invest-quick-scan@a25a275`）与沙箱 HTML/Markdown 渲染页（`investment-dashboard@8d31c25`），自动收录 `reports/` 下全部 11 份策略报告；
  3. **85 家最优（48）+ 次优（37）真实外部 LLM 补测与定向深搜补漏完成（`9b4c3c1`）**：累计产出 `3,329 / 3,432` 条已评分观察（覆盖率 **97.0%**、2,729 条真实核验 URL、总实测费用 `~$0.457`），`StockWiki/quick_scan_calibration` 审计 `stdev=1.377 / mid_band=67.4% / compression_warning=false`；识别 11 家次优逆袭黑马（`SPGI`、`ISRG`、`03606.HK` 福耀玻璃包揽全池前三）及 9 家核心否决/透镜封顶排雷标的，报告已自动置顶于 Dashboard `/reports`；
  4. **StockWiki Batch 1（13 家）+ Batch 2（24 家高确信强确认与次优逆袭黑马，交接包 `cf5faea`）共 37 家已幂等提交入池**（`StockWiki/data/dashboard_onboarding/requests.sqlite` 总计 41 条）；
  5. **全部 85 家（最优 48 + 次优 37）`revenue-forecast` 逐家精研主线队列已正式登记至 `revenue-forecast/PLANNING_STATUS.md`**（按 `P0 31家 -> P1 33家 -> P2 12家 -> P3 9家先排雷` 排序，逐家勾选推进）。

> 目标：不盲目重扫上万家大池，而是沿 `revenue-forecast/PLANNING_STATUS.md` 主线 85 家队列，由 `filing-fetch` / `company-wiki` 下载官方一手财报原件，完成 `StockWiki` 发行人绑定并逐家运行 `revenue-forecast` 精研建模。

1. **Batch 1 — 首批高确信基石（13 家，覆盖四条轨道，优先落地）**：
   - 轨道 1（高股东回报）：`09985.HK` 卫龙美味（16%）、`02888.HK` 渣打集团（16%）、`000333.SZ` 美的集团（9.9%）；
   - 轨道 2（全球 AIDD）：`237690.KQ` ST Pharm（16%）、`ALNY` Alnylam（16%）、`EUZ.DE` Eckert & Ziegler（16%）（+ 已在库 `603259.SH` 药明康德 8%）；
   - 轨道 3（AI 铁轨与知识收费站）：`601965.SH` 中国汽研（16%）、`LSEG.L` 伦交所集团（15%）、`MSFT` 微软（10.8%）；
   - 轨道 4（A+H 旗舰）：`002003.SZ` 伟星股份（11.8%）、`00700.HK` 腾讯控股（9.9%）、`01651.HK` 津上机床中国（8.2%）、`300750.SZ` 宁德时代（5.9%）。
2. **Batch 2 — 第二批核心跟进（12 家现持仓 + 2 家转观察标的）**：
   - `002322.SZ` 理工能科、`600690.SH` 海尔智家、`TLX.AX` Telix Pharma、`02268.HK` 药明合联、`CSU.TO` Constellation Software、`ICE`、`ADYEN.AS`、`SNPS`、`600872.SH` 中炬高新、`002901.SZ` 大博医疗、`300037.SZ` 新宙邦、`02378.HK` 保诚（及移出转观察：`00855.HK` 中国水务、`600309.SH` 万华化学）。
3. **Batch 3 — 第三批卫星/周期观察仓（4 家现持仓 + 1 家转观察标的）**：
   - `00667.HK` 中国东方教育、`02111.HK` 超盈国际控股、`WISE.L`、`03339.HK` 中国龙工（及移出转观察：`600566.SH` 济川药业）。
4. **标准落地执行链路**：
   - **生产切包（一次性）**：复制 `config/dashboard.local.template.json` 为本机 `config/dashboard.local.json`，锁定 `v4.2.0` fact-bank 包 `pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe`；
   - **公开 CLI 幂等提交入库**：基于 `reports/2026-12-27_v411_ai_societal_stress_test/stockwiki_onboarding_handoff_v411_post_stress.json` 与 `reports/2026-12-27_v420_ai_frontier_rescan/stockwiki_onboarding_handoff_v420_track5.json` 执行 `python scripts/stockwiki_bridge.py submit-handoff` 按 Batch 1 → Batch 2 → Batch 3 → Track 5 提交至 `StockWiki/dashboard_onboarding_cli.py`；
   - **原件采集与深研闭环**：在 `company-wiki` 下载对应公司财报/公告/电话会，在 `StockWiki` 侧完成审核建档与 `run-company` / `weekly-cycle` 建立证据库与问题时间线；
   - **跨期观测与校准**：配置外部 LLM API Key 后按季度沉淀 `IQS v4.1.1` 观测至 `StockWiki/data/quick_scan/scan_observations.sqlite`，运行 `StockWiki/stockwiki/quick_scan_calibration_cli.py` 自动审计 5–7 分压缩与 `T-2 -> T-1 -> T0` 慢失血；
   - **大池重扫触发条件**：仅在半年报/年报披露季结束后，或新开独立赛道专题（如全球电网/AI 能源基建、银行业分化）时才触发全市场大池重扫。
