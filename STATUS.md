# invest-quick-scan 当前状态（PWF）

> 最后更新：2026-12-25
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
- **双轨引擎升级：周期底部与困境反转高赔率轨 + 防接飞刀三闸门（`3.7.0` / `router 2.10.0` / `71 模块 · 297 题 · 62 事实题`，2026-12-25）**：
  - **新增 2 套条件触发 3 题深挖透镜（共 20 套透镜、60 题；常规稳态白马 0 增题/0 开销）**：
    - `cycle_clearing_deep`（`CYCCLR_01..03`，90 天 TTL，通过 `lens-triggers.json` `module_lenses.cyclical` 自动触发）：直击行业需求是否遭遇永久颠覆、供给端是实质资本周期出清还是僵尸产能长期磨底、以及公司在成本曲线最左端能否熬过 2–3 年寒冬；
    - `turnaround_viability_deep`（`TURNVIA_01..03`，90 天 TTL，通过 `module_lenses.turnaround/declining` 与 `overlay_lenses.distressed` 自动触发）：直击是否属范式颠覆（柯达/诺基亚式融冰块）及第二曲线是否获真金白银验证、经营失血是否真正止住、以及普通股股东是否会在债转股/重整/抽血中被清零。
  - **原生双轨引擎 `reversal_score`（不改动 `quality_score` 与 `attractiveness_score`！）**：估值赔率与催化 40% + 供给/困境出清与颠覆免疫 35% + 寒冬生存底盘 25%（剔除低谷期滞后 ROE/利润率惩罚），并强制执行 **三道防接飞刀硬闸门**：
    1. `structural_disruption`（`blocked`，封顶 `3.5`）：`CYCCLR_01`/`TURNVIA_01`/`RECOVERY_01`/`IQS_18 ≤ 3.0`（叠加 2+ 项 `≤ 4.0` 抗 LLM 5–7 分压缩联防）；
    2. `equity_wipeout_or_veto`（`blocked`，封顶 `3.8`）：触及核心否决 `veto_flags` 或 `TURNVIA_03`/`RECOVERY_04`/`DISTRESSED_02 ≤ 3.0`；
    3. `chronic_trough_or_bleeding`（`premature`，封顶 `4.8`）：`CYCCLR_02`/`CYCCLR_03`/`TURNVIA_02`/`TURNAROUND_01`/`RECOVERY_03`/`EXP_02 ≤ 3.0` 或反转透镜均分 `≤ 4.5`。
  - **已与 `investment-dashboard` 全链路同步**（OpenAPI、生成契约、Adapter、M6 Ops、React 排行榜/筛选器/详情页支持 `reversal_score` 排序与 `reversal_status` / `min_reversal_score` 筛选，Dashboard 侧 18/18 单元测试全绿）。
  - **已发布 `3.7.0` / `router 2.10.0` 不可变包**：library（已激活于 `current.json`）：`pkg_4040c7779f49e09eb3f9e0d5307dd8743b21e6251b85c63f5661ee62f6b6cb92`；routing：`pkg_e23ca5169afd75326d5ad1bf20275145821feece34fa15ead4a4f1719ad828fa`；含事实库：`pkg_5c64dd8ff9dd45230c1cb4fa563f2ed5aa0f1c81fb16937af142faed4d121125`。
- **102 家永久统一红绿对抗评测体系（60 家复利/陷阱 + 24 家周期底部/困境反转飞刀 + 18 家 AIDD 全产业链正反对照，零重复代码）**：
  - `benchmarks/red_green/cohort.v1.json`（`dataset_version: 3.0.0`，**102 家三地均衡池**：A/H/US 各 `17v17`，`51 GREEN vs 51 RED`，`track=compounder` 60 家 + `track=cyclical_turnaround` 24 家 + `track=aidd` 18 家，零重复证券代码，已永久合入 `tests/test_red_green_benchmark.py` 自动化回归）；
  - `benchmarks/red_green/cyclical_turnaround.v1.json`（24 家反转专项子集切片：A/H/US 各 `4v4`，离线压测 **`REV_AUC = 1.00`，12/12 飞刀 100% 拦截、12/12 真反转 100% 放行**）；
  - `benchmarks/red_green/aidd.v1.json`（18 家 AIDD 全产业链专项子集切片：A/H/US 各 `3v3`，9 家真卖水人/临床验证赢家含 Danaher/Thermo Fisher/Veeva/药明合联/森松国际/翰森制药/药明康德/蓝晓科技/百普赛斯 vs 9 家 AI 伪概念/Biobucks/Biofoundry/低端 FTE CRO 陷阱含 Exscientia/Ginkgo/23andMe/维亚生物/方达控股/医渡科技/美迪西/成都先导/博腾股份，常规及 LLM 5–7 分压缩场景压测 **`AUC = 1.00`，0% 误放行**）。
- **AIDD 全产业链扩展升级（`3.8.0` / `router 2.11.0` / `73 模块 · 303 题 · 22 透镜 · 62 事实题`，2026-12-25）**：
  - **新增 2 套条件触发 3 题深挖透镜（共 22 套透镜、66 题；非 AIDD 公司 0 增题/0 开销）**：
    - `aidd_discovery_platform_deep`（`AIDDDISC_01..03`，90 天 TTL，由 `healthcare.aidd_biotech` / `software.bio_ai_platform` 声明式触发）：深度鉴别干湿闭环专有数据飞轮 vs 开源套壳、人体临床 II/III 期硬数据与 MNC 不可退还真首付（反 Biobucks 幻觉）、以及商业化价值捕获与烧钱跑道纪律；
    - `aidd_enablers_manufacturing_deep`（`AIDDENAB_01..03`，90 天 TTL，由 `medtech.life_science_tools` / `materials.bio_consumables_excipients` / `industrial.pharma_automation` / `healthcare.aidd_cdmo_cro` 声明式触发）：深度鉴别 AI 需求乘数效应 vs 低端人工 FTE 通缩替代、湿实验自动化/递送辅材填料/cGMP 法规咽喉卡位、以及装机耗材年金粘性与地缘/Biotech 寒冬周期韧性。
  - **已发布 `3.8.0` / `router 2.11.0` 不可变包**：library（已激活于 `current.json`）：`pkg_116631746813e6f8ce4f6ff11e9d14e6f4fafb2e86a2832ae18f6b92bc47098d`；routing：`pkg_b714dfc86305583d4f18750281b4217700bb76534e084f8473596fb674520233`；含事实库：`pkg_2d427f5755ecae362889bd50868fada09d68579e8f430cd61a2ff82bca062c86`。
  - **全球 120 家 AIDD 全产业链零抄近道深度筛选总榜（`reports/2026-12-25_aidd_v380/`）**：覆盖美股 53 + A 股 42 + 港股 15 + 欧/瑞/英/日/韩 10 共 120/120 家全深度 2026-12 实时检索与真实 `v3.8.0` 引擎评分（零跳过），分层产出 **35 家 T1 核心咽喉/复利标杆 + 15 家 T2 潜力优质跟踪 + 22 家过三闸门真反转高赔率标的 + 22 家 AI 伪概念/烧钱/FTE 通缩/核心红旗排雷拦截名单**，提供交互式 `v380_aidd_shortlist.html` 与 `v380_aidd_shortlist.md`。
- **全七大核心池 1,194 家终极双轨快筛与反转总榜（`reports/2026-12-24_four_index_v360/`）**：八轮零抄近道 100% 闭环（沪深 300 + 中证 500 + 中证 1000 [中证 1800 全覆盖] + 科创 50 + 创业板指 + 官方深交所实时核验全量沪/深港通 709/709：`1,194` 家全量 `v3.7.0` 深评 + `1,121` 家 `v3.7.0` 双轨留痕 + `171` 只 A+H 双代码合并 + `41` 只 ETF = `2,527 / 2,527` 唯一代码，遗漏 `0`）；R7 反转重捞净增 46 家 + R8 中证 1000 全量 975 家净增双轨审计并深评 216 家，累计产出 **258 家过三闸门真反转候选池（180 家零红旗干净池，61 家 Tier 1 `REV≥7.0` + 119 家 Tier 2）** 及中证 1000 顶级隐形冠军复利池，并隔离 166 家周期高点、185 家磨底观察与 164 家禁接飞刀，提供专属 `v370_reversal_shortlist.html` 与全量 `v360_full_universe_shortlist.html`。

### 离线验收摘要

- `compileall -q scripts`：PASS；Tarjan 循环依赖：`0`。
- 8 项 CLI 冒烟（`open_dashboard --plan`、`owner_job_cli`、`question_sets validate`、`iqs_background_worker`、`thin_scan`、`query_contract_cli`、`refresh_contract_cli`、`standard_answers`）：**8/8 PASS**。
- 核心离线测试（背景 worker、insights、overgating、owner、job facade、job CLI、delivery、prepare、execution、facts contract、redaction、rollover、question sets、standard answers、clean-wheel 安装冷恢复）：**609 passed, 17 skipped (缺本地 StockWiki), 0 failed**。
