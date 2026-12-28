# invest-quick-scan 当前状态（PWF）

> 最后更新：2026-12-28
> 归档基线 Tag：`archive/pre-simplification-2026-12-23`（commit `7fcc9b16`）
> 本文件与 `AGENTS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF。

## 回归初心瘦身与去过度门禁（路线 1）— 已完成

| 指标 | 基线（`7fcc9b16`） | 收口后（Wave 0–2） | 当前（2026-12-28, `v4.2.0` + 12 策略报告） |
|---|---:|---:|---:|
| 全仓追踪文件 | `17,154` | `495` | `787`（含 `v3.6–v4.2` 题库包、174 家红绿基准与 12 份策略报告） |
| 全仓追踪体积 | `315.47 MB` | `7.12 MB` | 轻资产无财报全文 |
| 生产代码（`scripts/`） | `300` 文件 / `54,879` LOC | `139` 文件 / `37,680` LOC | `-53.7%` 文件 / `-31.3%` LOC |
| 外部治理工具（`tools/anti_trick_gate_spec/`） | `11` 文件 / `5,241` LOC | `0`（已移除） | `0` |
| JSON Schema | `48` | `38` | 稳定 |
| Tarjan 循环依赖 | `1` 组（5 文件环） | **`0`** | **`0`** |
| 离线测试收集 | — | `1,954` collected, `0` errors | 全部可收集 |

### 提交记录（已同步推送至 `origin/master`）

- Wave 0 (`1f90b144`)：归档基线 Tag `archive/pre-simplification-2026-12-23`，清理 `docs/implementation/`（301.94 MB）、`docs/plans/`、`runs/` 快照、`tools/anti_trick_gate_spec/` 与旧 PWF，迁移 3 个纯 stdlib 测试辅助至 `tests/support/` 与有效夹具至 `tests/fixtures/`。
- Wave 1 (`5f4844ff`)：删除零调用死子包（`experiments/`、`tools/`、`acceptance/`），退役 `shared_company_*` 与旧独立 UI（`workbench_snapshot*`、`view_quick_scan`），`open_dashboard.py` 默认以 API-only 模式服务 `investment-dashboard`，删除 71 个死顶层 shim、9 个无用 Schema、`owner_tests/` 与 67 个过时测试；顺带修复 `owner_job_cli.py` 异常消息脱敏与 `dashboard_configuration.py` 路径 `resolve()` 重复系统调用瓶颈。
- Wave 2 (`8a63af5e`)：删除 `iqs_temporal_vendor/` 与 `dashboard_temporal.py`（`-1,283` LOC），提取只读叶模块 `worker_catalog.py` 彻底打破 `workbench/` 5 文件循环依赖至 **0 环**，清除 `shared_company_config` 残留布线，收敛 `pyproject.toml` 为 3 个在用控制台入口（`iqs-query`、`iqs-thin-scan`、`iqs-workbench`）。

### 保留与兼容边界（路线 1）

- **`investment-dashboard`**：全部 17 个 `/api/product/*` HTTP 路由 + `scripts/owner_job_cli.py`（`iqs-job/1`）+ `dashboard_return_bridge.py` 100% 保持兼容（Dashboard 侧 219 项离线 IQS/QuickScan/Universe/M8-Job 测试全绿）。
- **`StockQAbyLLM`**：`scripts/answer_validation.py`（`iqs.answer-validation-api/1.1.0`）与 `main_with_llm.py` / 6 个 `quick_scan_*_cli` 协作边界保持兼容（详见 `../StockQAbyLLM/STATUS.md`）。
- **64 道结构化事实题**：`questions/facts.json`（`2.0.0`，64 题，含 `FACT_AEROSPACE_DEFENSE`、`FACT_25`、`FACT_26` 及金融/控股 `exclude_types`）、`background_worker` `facts` stage 与 `query_facts_contract.py` 完整保留。
- **`StockWiki`（已接入本地 `../StockWiki` 并完成跨仓实测）**：恢复 Wave 1 误删的 `scripts/subject_dispatch_cli.py`、`scripts/route_store_handoff.py` 及 3 份 Wire Schema（`route-store-validation` / `route-store-cli` / `module-refresh`），完整打通 `IQS ↔ StockWiki ↔ StockQAbyLLM ↔ investment-dashboard` 四仓协议链；`test_vendor_subject_dispatch`（19/19）、`test_dashboard_owner` + `test_dashboard_company_result`（107/107）与 `test_dashboard_prepare` 真实三仓准备链均已转绿。
- **`iqs-company-agent-lab`（冻结只读归档）**：在线执行已退役，仅 `scripts/iqs_scan/answers/answer_validation.py` 保留惰性可选导入以兼容历史保存出版物回读。

### 2026-12-28 实盘运行、策略报告与 P0/P3 闭环（`a25a275..84557a3`）

- **`a25a275` / `84557a3`**：上线只读策略报告索引/Markdown 详情/HTML 原件 API（对接 `investment-dashboard` `/reports`），收录 `reports/` 下全部 **12 份**策略报告，并在真实仓库目录测试中允许纯 Markdown 专项报告。
- **`9b4c3c1` / `cf5faea` / `50ba932`**：完成 85 家最优（48）+ 次优（37）`IQS v4.2.0` 外部 LLM 真实补测与定向深搜补漏（`3,329 / 3,432` 覆盖率 97.0%、2,729 条核验 URL、总费用 `~$0.457`、`StockWiki` 压缩告警 `false`）；交付 Batch 2 24 家 `StockWiki` 交接包并连同 Batch 1 13 家共 37 家幂等入池；登记全部 85 家 `revenue-forecast` 精研队列至 `../revenue-forecast/PLANNING_STATUS.md`，同步完成 Step 2.1 首批 11 家 P0 核心龙头官方年报建档（`StockWiki` `requests.sqlite` 去重后 41 条唯一记录：`15 completed` + `26 needs_input`）。
- **`ec0777d`**：完成 P3 6 家原“最优”排雷/封顶标的（`TLX.AX`、`01698.HK`、`00700.HK`、`RDDT`、`NEM.DE`、`237690.KQ`）一手官方财报核验与投委会裁决书（`reports/2026-12-28_v420_top85_live_retest/p3_veto_primary_adjudication.md`）。
- **2026-12-28 后台扫描器 SQLite 并发根治**：将生产运行期 7 个 SQLite 数据库（`runs/u25-flash-v1/{work,quick_scan_health}.sqlite` 及 `runs/r25-live/owner-workspace/data/quick_scan/*.sqlite`）统一切换为 `WAL` 日志模式，配合 `StockQAbyLLM` 30s 只读 `busy_timeout` 与 `StockWiki` `quick_scan_route_ledger.py` `busy_timeout=30000`，彻底消除 `SQLITE_BUSY` 锁队列与超时回退；生产 4 档旗舰路由链为 `MiniMax-M4 -> glm-5.4 -> mimo-v2.6-pro -> deepseek-flash` + DeepSeek Search（`$2/day` PAYG 硬顶）。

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
- **174 家永久统一红绿对抗评测体系（60 家复利/陷阱 + 24 家周期底部/困境反转飞刀 + 18 家 AIDD + 18 家 AI 软件与知识服务 + 18 家可持续高股东回报 + 36 家 AI 跨行业正负冲击全生态对照，零重复代码）**：
  - `benchmarks/red_green/cohort.v1.json`（`dataset_version: 6.0.0`，**174 家三地均衡池**：A/H/US 各 `29v29`，`87 GREEN vs 87 RED`，`track=compounder` 60 家 + `track=cyclical_turnaround` 24 家 + `track=aidd` 18 家 + `track=ai_knowledge` 18 家 + `track=shareholder_yield` 18 家 + `track=ai_frontier_ecosystem` 36 家，零重复证券代码，已永久合入 `tests/test_red_green_benchmark.py` 自动化回归）；
  - `benchmarks/red_green/ai_frontier_ecosystem.v1.json`（36 家 AI 跨行业正负冲击全生态专项切片：A/H/US 各 `6v6`，覆盖网络安全/NHI、电力电网/核电/液冷、EDA/CPO-ATE 先进封装测试、3D CAD/新材料/精准农业/地下油服、版权 IP/稀缺线下体验、智能体商业/支付履约、手术机器人 vs 广告代理/商用图库/人天 IT 外包/商办 REIT/比价保险经纪/烧钱配股模型壳；常规、5–7 分压缩与表观陷阱三场景全部 **`Q_AUC = 1.0000`、`V360_AUC = 1.0000`、`trap_recall = 100% (18/18)`、`green_fp = 0% (0/18)`**；174 家全集压缩场景 `V360_AUC = 1.0000`、`Q_AUC = 0.9999`、`green_fp = 0%`）；
  - `benchmarks/red_green/shareholder_yield.v1.json`（18 家可持续高股东回报专项子集切片：A/H/US 各 `3v3`，9 家真可持续高股息/注销式回购复利赢家含宁沪高速/陕西煤业/宇通客车/汇丰控股/中银香港/中国财险/AutoZone/Chubb/Philip Morris vs 9 家高表观股息陷阱/融冰块/借债与 CapEx 悬崖含上汽集团/养元饮品/晨鸣纸业/新世界发展/高鑫零售/东风集团股份/AT&T/VF Corp/3M，常规及 LLM 5–7 分压缩场景压测 **`AUC = 1.00`，0% 误放行**）；
  - `benchmarks/red_green/cyclical_turnaround.v1.json`（24 家反转专项子集切片：A/H/US 各 `4v4`，离线压测 **`REV_AUC = 1.00`，12/12 飞刀 100% 拦截、12/12 真反转 100% 放行**）；
  - `benchmarks/red_green/aidd.v1.json`（18 家 AIDD 全产业链专项子集切片：A/H/US 各 `3v3`，常规及 LLM 5–7 分压缩场景压测 **`AUC = 1.00`，0% 误放行**）；
  - `benchmarks/red_green/ai_knowledge.v1.json`（18 家 AI 软件与知识服务专项子集切片：A/H/US 各 `3v3`，9 家 AI 时代铁轨/零幻觉专有数据/法定 TIC/物理核验中介赢家含 CrowdStrike/RELX/FICO/携程/贝壳/BOSS直聘/柏楚电子/同花顺/华测检测 vs 9 家 AI 问答穿透/BPO席位通缩/静态目录/薄壳与定制假SaaS/传统招聘/脉冲TIC陷阱含 Chegg/Concentrix/ZoomInfo/微盟/明源云/同道猎聘/用友网络/广联达/谱尼测试，常规及 LLM 5–7 分压缩场景压测 **`AUC = 1.00`，0% 误放行**）。
- **`IQS v4.2.0`（`router v2.19.0` / `85 模块 · 357 题 · 33 透镜 · 64 事实题`）跨行业 AI 正负冲击全生态升级与范围 B 全量重扫（2026-12-27）**：
  - **双向 6 题雷达 + 5 类人群传导 + 3 套高泛化原子透镜（零过度细碎，全部新题 ≤ 51 字，兼容保留历史 `AISHOCK_01..04` / `AISOC_01..04` 字节）**：
    - `ai_societal_shock_radar`（`1.0.0 -> 1.1.0`）：追加 `AISHOCK_05`（正向 Jevons/攻击面/物理验证/稀缺乘数）与 `AISHOCK_06`（智能体商业穿透 + 22–48 岁白领阶梯消失与 K 型传导）；
    - `ai_societal_deflation_deep`（`1.0.0 -> 1.1.0`）：追加 `AISOC_05`（五类人群精准传导机制：初级白领/城市中产/K 型上翼/蓝领与零工/老龄与国家财政），并新增 `AISHOCK_06 ≤ 5.0` 触发；
    - 新增 3 套即插即用原子透镜（各自内置 `scoring_gate` `max_quality_cap: 5.0`）：`ai_cyber_agentic_security_deep`（`AICYB_01..03`，网络安全/NHI/代理运行时安全，互斥抑制 `workflow_lockin_deep`）、`ai_science_eda_simulation_deep`（`AISCI_01..03`，覆盖 EDA/IP/CPO-ATE 测试、3D CAD/CAE/BIM、AI 新材料、手术机器人、精准农业与地下勘探物理真值闭环）、`ai_media_agentic_commerce_deep`（`AIMAC_01..04`，覆盖版权 IP/线下稀缺体验 vs 4A 代理/图库、智能体商业/支付履约、标准化保险经纪及商办 REIT，并支持 `AISHOCK_05 ≤ 4.0` 反向触发）；
  - **已发布 `4.2.0` / `router 2.19.0` 不可变包并刷新 `config/dashboard.local.template.json`**：library（已激活于 `current.json`）：`pkg_ab9f7c36aca47cab1d5b6b844f80182dad20e1e7ef3e1d9a919fce2f29a8c915`；routing（`2.19.0`）：`pkg_41017b6c56268fc8c73f9ba348b431801df694de318558f847154d577a6187f6`；**最新生产目标 fact-bank（`2.19.0`）**：`pkg_8e0da4b1337144c0fbbfed25383ff4b4c555c0d5a6d3e1323b2e57d6fd30ecbe`（`investment-dashboard` 现有 OpenAPI 契约原生兼容 `paradigm_disruption`/`subtype` 零破坏改动）。
  - **范围 B 零抄近道全量重扫与全新轨道 5 ¥100 万组合（`reports/2026-12-27_v420_ai_frontier_rescan/`）**：
    - **Layer 1**：A+H 七大指数全量 **1,194 家**完成 `AISHOCK_01..06`、5 类人群标签与真实 `v4.2.0` 门禁实跑（🚀AI正向瓶颈赢家 `147` 家｜🛡️物理与刚需免疫 `570` 家｜⚖️中性分化 `101` 家｜⚠️显性人群暴露 `366` 家｜🚨AI零成本平替/震中 `10` 家，其中 `5` 家原 6.3–7.2 分高表观标的触发 `5.0` 硬封顶）；
    - **Layer 2**：既有四大轨道全部 **128 家**二阶段买方候选补齐 `AISHOCK_05/06` 与 5 类人群双向透视；
    - **Layer 3**：全新 **轨道 5（全球 AI 跨行业正负冲击全生态 ¥100 万组合）** 实跑 `buy_side_scenarios` 确定性 1/4 凯利引擎：入选 **10 只**（`V` 15.0%、`UMG.AS` 14.2%、`01698.HK` 11.8%、`DSY.PA` 10.6%、`SLB` 9.4%、`002028.SZ` 8.2%、`AMZN` 7.6%、`VST` 7.2%、`00522.HK` 7.0%、`300037.SZ` 6.0%，现金 `3.0%`），年化 $E[R] = 19.25\%$、赔率 `4.73x`，另含 `CHKP`/`2360.TW` 候补池、9 家高估值观察待价龙头及 7 家 `5.0` 硬封顶反面对照，同步导出 `stockwiki_onboarding_handoff_v420_track5.json`。
- **`IQS v4.1.0 / v4.1.1`（`router v2.18.0` / `82 模块 · 344 题 · 30 透镜 · 64 事实题`）与 `StockWiki` 跨仓集成闭环（2026-12-27）**：
  - **AI 社会通缩与政策冲击体系（`v4.1.0`）**：新增自动扩展雷达 `ai_societal_shock_radar`（4 题）与条件深挖透镜 `ai_societal_deflation_deep`（4 题），同步更新 `dashboard_iqs_insights.py` 与 `investment-dashboard` OpenAPI/生成契约/合成适配器/React 前端（新增 `core_quality_score`、`lens_veto_flags`、`lens_veto_capped`、`paradigm_disruption` 类别、`unit` 指标字段及「透镜封顶」徽章）。
  - **Wave B 核心构念边界锚定与 `v4.1.1` / `router v2.18.0` 正式发版**：在 `questions/scoring-contexts.json` 追加非破坏 `global` 规则 #6（界定 `IQS_04` vs 波特、`IQS_20` vs `IQS_21`、`IQS_22` 硬估值倍数/报价日/完全稀释股本），完整保留 `IQS_01..24` ID 与 `StockWiki` 跨期序列连续性；三套不可变包：library（已激活于 `current.json`）：`pkg_ef1fe5946fc3db4d5c5a2769115df8388980402128c3cb93d8aa63bc8d18742e`；routing（`2.18.0`）：`pkg_fbae433448f1a80015f191ce74695ac9e6d6952e9f0d3ad8bdc298d1e6e36751`；**生产目标 fact-bank（`2.18.0`）**：`pkg_abeabcb0897112dc9e99af9eb4a5ba232b1df022c634abc75a20f8f4b6cb1de7`。
  - **138 家红绿对抗实证基准 + `StockWiki` 侧去压缩/纵向追踪**：138 家三地均衡对照池（`cohort.v1.json 5.0.0`）`v4.1.0` 压测全场景 `V360_AUC = 1.0` / `REV_AUC = 1.0` / 压缩场景 `Q_AUC = 0.9999`，实证定位单题最低区分力 `IQS_22`（`AUC = 0.7886`）直接印证 Wave B 估值重锚；并在 `StockWiki` 侧新增只读 SQLite 校准引擎 `stockwiki/quick_scan_calibration.py` + CLI（横截面 5–7 分压缩审计、分位去压缩/底部分位否决恢复、`T-2 -> T-1 -> T0` 慢失血跨期恶化追踪）。
  - **可复现 `StockWiki` 桥接与生产切包模板**：新增 `scripts/stockwiki_bridge.py`（+ `scripts/iqs_scan/workbench/stockwiki_bridge.py` + `tests/test_stockwiki_bridge.py`），生成已一次性锁定 `v4.1.1` fact-bank 包的 `config/dashboard.local.template.json`（含 `StockWiki` 全部 15 家已跟踪公司校验通过的 `business_subtype` 路由档案），并导出 `reports/2026-12-26_buy_side_inversion_v312/stockwiki_onboarding_handoff_v411.json`（30 只 ¥100 万组合唯一持仓：1 家已跟踪 `603259.SH` + 29 家无本机路径 `stockwiki.dashboard_onboarding/1` 待入库载荷，实测对真实 `StockWiki/dashboard_onboarding_cli.py submit` 幂等提交通过）。
  - **四大 ¥100 万组合 `v4.1.1` 全量精准补检与重优化（`reports/2026-12-27_v411_ai_societal_stress_test/`）**：对调仓前后全部 42 家标的（30 只原持仓 + 12 只新晋/替补/Grade-D 校准锚）实跑真实 `v4.1.1` 触发器、`dashboard_iqs_insights` 透镜硬门禁与 `buy_side_scenarios` 引擎（原持仓 10 只触发 AI 深挖、0 只硬封顶，7 只高分通过 v4.0 新子类型透镜，Wave B 硬口径纠偏 5 只：`TLX.AX` 因收购 ITM 31% 增发摊薄降至 8% 尾险硬顶，`00855.HK` / `600566.SH` / `600309.SH` 转观察待价，自动晋级 `300037.SZ` 新宙邦、`00700.HK` 腾讯控股、`02378.HK` 保诚），输出更新版 `stockwiki_onboarding_handoff_v411_post_stress.json` 并将 Step 2 分三批入库 `StockWiki` 计划（Batch 1 首批 13 家核心基石）登记至 `docs/ACTIVE_PLAN.md`。
- **IQS `v4.0.0` / `router v2.16.0` 即插即用 SSOT 架构重构、题库原子化去重与双轨透镜门禁升级（`80 模块 · 336 题 · 29 透镜 · 64 事实题 · 44 标准指标`，2026-12-26）**：
  - **单文件即插即用 SSOT 架构（未来新增任意投资框架 = 1 个 JSON + 1 条命令，0 行 Python 修改）**：
    - `schemas/quick_scan/question-module.schema.json` 新增向后兼容 `metadata` 声明块（`ttl_hours`、`alert_label`、`alert_category`、`scoring_gate`、`supersedes_lenses`、`replaced_by_modules`、`scoring_context`、`subtype_contexts`、`triggers`）；
    - 新增一键同步与发布 CLI `scripts/sync_and_publish_bank.py`：自动扫描 `questions/**/*.json`，自动同步 `catalog.json`、`scoring-contexts.json`（含 `subtypes`）、`routing-policy.v2.json`（自动迁移被取代的 `mandatory_question_ids`）、`lens-triggers.json`（剔除已退役透镜）、`routing.py` `ROUTER_VERSION` 与兼容导出 `main_questions.json`，并一次性发布三套不可变包；
    - 性能优化：`module_contract.py` 静态预编译 `Draft202012Validator` + SHA-256 防篡改缓存、`module_registry.py` 共享历史包读取缓存，全量校验 43 个历史发布包从 `134s` 提速至 **`9.4s`（14x 提速）**，完整三包发布仅需 **13 秒**。
  - **双轨质量分与动态透镜硬门禁（保留纯核心分，同时封顶高危/颠覆/融冰陷阱）**：
    - `dashboard_iqs_insights.py` 保留纯 24 核心构念加权分 `core_quality_score`（不受透镜污染），同时动态读取模块 `metadata.scoring_gate` 计算 `lens_veto_flags` / `lens_veto_capped` 并约束排行榜 `quality_score`：3 套排雷透镜确认高危（单题 `≤3.0` 或均分 `≤4.0`）封顶 **`4.5`**；AI 颠覆 / 高息融冰块 / 买方严重左尾透镜关键题 `≤3.0` 封顶 **`5.0`**。
  - **深度去重、互斥抑制与 6 套复合透镜全面原子化（压减单公司题量与提示词长度）**：
    - `types/operating.json`（`4.0.0`）：`OPERATING_01_V4`（扣维护 CapEx 与真实 SBC 替代 `IQS_11`）与 `OPERATING_03_V4`（**`replaces: ["IQS_10"]`**，彻底消除一般经营公司连问 3 遍 ROIC）；
    - 优雅退役 2 套冗余模块（保留历史 `v3.x` 100% 可读）：`diagnostics/recovery.json`（`3.1.0`，`deprecated_in: "4.0.0"`，由 `cycle_clearing_deep` + `turnaround_viability_deep` 替代）与 `lenses/global_expansion_deep.json`（`1.1.0`，`deprecated_in: "4.0.0"`，合并入 `overlays/cross_border.json` `4.0.0`）；
    - `overlays/*`（6 套）与 `stages/*`（`cyclical`/`mature`/`declining`/`turnaround` 4 套）升版 `4.0.0` 消除与 `IQS_13/14/16/17` 重复并锚定硬估值/成本曲线/红利税口径；
    - 6 套复合透镜（`ai_software_moat_deep` / `ai_knowledge_intermediary_deep` / `aidd_discovery_platform_deep` / `aidd_enablers_manufacturing_deep` / `shareholder_yield_asset_deep` / `buy_side_inversion_catalyst_deep`）全面升版 `2.0.0` 并原子化：复合透镜平均题干由 `206.5` 字（最长 `267` 字）压缩至 **`54.5` 字（-73.6%，全部 `_V4` 单题 ≤ 51 字）**；
    - `worker_catalog.py` 实施 `metadata.supersedes_lenses` 互斥抑制（如 `ai_software_moat_deep` 自动抑制 `workflow_lockin_deep`、`aidd_discovery_platform_deep` 抑制 `pharma_biotech_deep`、`aidd_enablers_manufacturing_deep` 抑制 `razor_blade_deep`、`premium_baijiu_luxury_deep`/`exchange_data_infra_deep` 抑制 `toll_pricing_deep`）并将上限收紧至 `MAX_TRIGGERED_LENSES = 4`（按红旗排雷 > 行业子类型/反转 > Alpha > 原型优先排序），支持多标签 `business_subtypes: list[str]`。
  - **补齐 4 套高频缺口行业子类型原子透镜（各 3 题 ≤ 51 字，仅命中的子类型触发，无关公司 0 增题）**：
    - `chain_retail_fnb_deep`（`CHAINRET_01..03`，90d TTL：`retail.chain_fnb` / `consumer.chain_retail_fnb`）
    - `power_grid_ai_infra_deep`（`PWRGRID_01..03`，90d TTL：`industrial.power_grid_ai_infra` / `energy_transition.power_grid_ai_infra`）
    - `specialty_materials_deep`（`SPECMAT_01..03`，180d TTL：`materials.specialty_formulation` / `materials.bulk_commodity`）
    - `bank_differentiation_deep`（`BANKDIFF_01..03`，90d TTL：`bank.retail_wealth` / `bank.regional_corporate`）
  - **事实库与指标注册表 `v2.0.0`**：`questions/facts.json`（`2.0.0`，`64` 题）声明式为 `FACT_04..09` 增加 `exclude_types` 跳过金融/控股，新增 `FACT_25`（股东回报政策）与 `FACT_26`（核心宏观与政策风险因子）；`questions/metric-registry.json`（`2.0.0`）扩至 `44` 项标准买方指标（估值倍数、税后股息/净回购率、30d 流动性与买方风险指标）；`question_prompts.py` 新增 `render_compact_fact_context` 辅助；`scoring-contexts.json` 升版 `2.0.0`。
  - **已发布 `4.0.0` / `router 2.16.0` 不可变包**：library（已激活于 `current.json`）：`pkg_07f48e8b478ff046125197146cf7eb9074b299b3a9525af973296338fc382299`；routing（`2.16.0`）：`pkg_755f69e25cacbad3b17a0b4557c1432df75899d89dc2b72990c6ec9064d3210c`；`2.16.0` 含事实库：`pkg_676768b4c232734ca52ab1f2a250c71607720f89db4d6d6bb25369b8df10b3c7`（历史 `3.0.0`–`3.12.0` 全部 43 套不可变包 100% 保持可读）。
  - **本机验证结果**：138 家红绿对抗压测 `normal` 场景 `quality_score` / `v360` / `reversal_score` 全部 **`AUC = 1.0000`**（69/69 绿组零误杀、`Precision@20 = 100%`），极端 `llm_5_7_compressed` 与 `optical_trap_illusion` 下 `v360` / `reversal` 保持 `AUC = 1.0000`、`quality_score` 达 `0.9998`；新增 `tests/test_iqs_v400_architecture.py`（5/5 全绿，含沙箱零 Python 代码新增透镜实测）；`ci_preflight.py` 全五项门禁 PASS。
- **买方二阶段反向情景、催化量化与 ¥100 万组合引擎升级（`3.12.0` / `router 2.15.0` / `76 模块 · 324 题 · 25 透镜 · 62 事实题`，2026-12-26）**：
  - **新增 Stage-2 人工激活买方透镜 `buy_side_inversion_catalyst_deep`（`1.0.0`，5 题 `BSIC_01..05`，30 天易变 TTL，`activation.mode=manual`，一阶段普通快筛 0 增题/0 开销）**：
    - `BSIC_01`：政治/地缘/法律合规/监管左尾情景（强制给概率 × 股价冲击 × 股息削减，直击出口管制、SEC/反垄断调查、生物安全法案等非线性断崖）；
    - `BSIC_02`：核心研发与管理人才流失、IP 外泄及技术绕开（如 ASIC/竞品替代）风险；
    - `BSIC_03`：股东回报与 FCF 压力测试（计算概率加权削息后的风险调整有效回报率 $Y_{\text{eff}}$，破解低息白马挤占红利核心榜的“茅台悖论”）；
    - `BSIC_04`：24 个月硬催化事件矩阵（概率 × 涨幅弹性，防范廉价死钱税）；
    - `BSIC_05`：量化赔率、二次方左尾半标准差 $\sigma_{\text{down}}$、Kill-Switch 尾险单票硬限仓与风险簇角色定位。
  - **新增纯 stdlib 确定性量化组合引擎 `scripts/iqs_scan/foundation/buy_side_scenarios.py`**：实现 24M 期望年化回报 $E[R]_{\text{ann}}$、二次方下行半标准差 $\sigma_{\text{down}} = \sqrt{\sum p_i L_i^2}$、风险调整有效回报率 $Y_{\text{eff}}$、不对称赔率比、下行 Sortino、1/4 凯利风险预算、Kill-Switch 重度尾险自动砍半单票上限（`16% -> ≤8%`）、同风险簇相关性上限（`≤25%–28%`）、自然现金储备留存及多因子相关性极端压力测试；配套 `tests/test_iqs_v312_buy_side_inversion.py` 4/4 全绿。
  - **已发布 `3.12.0` / `router 2.15.0` 不可变包**：library（已激活于 `current.json`）：`pkg_10ba3a6f98bd3043a5e3b50107176423a2b7f8c10581cbf0380d233d02c85ba3`；routing（`2.15.0`）：`pkg_e438fd8ae1f31ed9ca5ae6cffeb0973193c026a047b64bd67c119757cccc32d8`；`2.15.0` 含事实库：`pkg_cfffe0f561239036f489006cb316750f794a1b37bef223e9fcae121567c256f8`（旧 `3.2.1`–`3.11.0` 包完整保留）。
  - **四大既有专题候选池全量买方二阶段复筛与 ¥100 万实盘模型组合（`reports/2026-12-26_buy_side_inversion_v312/`）**：对全部 128 家高优候选股按统一 ≥3 条公司专属芒格反向情景 + 去重估值漂移口径实跑量化收紧：
    1. **高股东回报（50 → 10 通过 → 8 只 ¥100 万组合）**：贵州茅台与低息白马及高削息陷阱全部淘汰，4 只 6%+ 次选现金牛（中国东方教育、卫龙美味、渣打集团、理工能科）晋级，组合年化 $E[R] = 12.85\%$、有效回报率 $Y_{\text{eff}} = 5.95\%$、赔率 `3.13x`；
    2. **全球 AIDD 瓶颈（24 → 6 通过 → 6 只 + 24% 现金储备）**：英伟达因 SEC/出口/人才 IP/CapEx 综合左尾（$\sigma_{\text{down}}=35.8\%$、Sortino `0.57`）被量化淘汰，药明康德与药明合联触发 Kill-Switch 锁死 `8%`（各 ¥8 万），组合年化 $E[R] = 15.19\%$、主动留存 ¥24 万现金；
    3. **AI 铁轨与知识收费站（26 → 14 通过 → 8 只 ¥100 万组合）**：6 只高估值泡沫全数淘汰，伦交所/中国汽研/CSU/微软/ICE/Nemetschek/Adyen/SNPS 构筑年化 $E[R] = 15.36\%$、赔率 `3.69x` 组合；
    4. **A+H 七大池旗舰白马+反转（28 → 16 通过 → 9 只 ¥100 万组合）**：中炬高新/伟星股份/保诚/中国水务/济川药业/中国龙工/大博医疗/津上机床/焦点科技，年化 $E[R] = 17.76\%$、赔率 `4.14x`。
- **可持续高股东回报引擎升级（`3.11.0` / `router 2.14.0` / `75 模块 · 319 题 · 24 透镜 · 62 事实题`，2026-12-26）**：
  - **无破坏 Minor 升级 `shareholder_yield_asset_deep`（`1.0.0 -> 1.1.0`，保留 `SHYIELD_01..03` 原字节，追加 `SHYIELD_04` 与 `SHYIELD_05`）**：
    - `SHYIELD_04`：核心盈利底座抗竞争侵蚀与中周期正常化分红可持续性（专打“融冰块业务”与“周期顶点暴利假高息”）；
    - `SHYIELD_05`：未来 3–5 年 CapEx 可控度、刚性/政策资本消耗风险与税后实得股东总回报（穿透维护性 CapEx/OCF、港股通 20%–28% 红利税 vs 0% 税真注销回购、及 A/H 折价实得套利）。
  - **声明式触发升级（`lens-triggers.json 1.4.0`）**：在保留 `IQS_22 ≥ 7.0` 触发基础上新增 `IQS_14 ≥ 8.0`（含控股型 `HOLDING_04`）触发规则，让估值公允但资本配置/股东回报纪律优异的现金牛同样自动接受 5 题可持续高回报核验（其余无关公司 0 增题/0 开销）。
  - **已发布 `3.11.0` / `router 2.14.0` 不可变包**：library（已激活于 `current.json`）：`pkg_8cf141d9fa110ca5aa4764f20ad42cbf59a5c2625fadad824f5af5484e3b3dba`；routing（`2.14.0`）：`pkg_b0bd59a1b5d4f419dac834f283b7bbae543dceb11d6f0629c5171e068d90ad98`；`2.14.0` 含事实库：`pkg_92b250736ee731ca841bdf711211b3f2f7c7519a1003df9ac2088c7d32077aca`。
  - **全体 A 股 + 全体港股无上限可持续高股东回报全景快筛榜（`reports/2026-12-26_shareholder_yield_v311/`）**：无指数限制、无数量上限、100% 普查全市场 **8,280 家**独立活跃上市公司（A 股 5,388 + 港股 3,104，去重 212 对 A+H 双地主体、剔除 40 只 B 股及 647 只港股人民币/临时柜台）→ 对全部 **1,231 家**高股息/高回购达标池零抄近道实跑 `v3.11.0` 评分 → 对全部 **119 家**冒头头部入围标的完成 2nd-Pass 实时网页法证审计（穿透 2026-12 真实 CapEx 峰值、一次性特别息、港股通税后实得与美/英跨市场真注销回购）；最终分层：**31 家 🏆 核心可持续高股东回报精锐榜（全数 31/31 通过二次法证）｜9 家 🔄 强注销回购成长复利池（京东、渣打、快手、网易云音乐、亚宝药业等）｜246 家 🛡️ 优质稳健现金牛/观察击球池（长江电力、港交所、福耀玻璃、中国移动、格力电器、中国财险、腾讯控股等）｜127 家 ⛏️ 优质周期/资源现金牛（须防高点：中国宏桥、中国海油、宇通客车、潍柴动力、天山铝业等）｜818 家 🚫 融冰块/周期顶假高息/CapEx黑洞排雷池**，交付交互式 `v311_shareholder_yield_shortlist.html` 与 `v311_shareholder_yield_shortlist.md`。
- **AI 软件与知识服务业重塑升级（`3.10.0` / `router 2.13.0` / `75 模块 · 317 题 · 24 透镜 · 62 事实题`，2026-12-25）**：
  - **新增 2 套条件触发 5 题专项深挖透镜（共 24 套透镜、80 题；非软件/非知识服务公司 0 增题/0 开销）**：
    - `ai_software_moat_deep`（`AISOFT_01..05`，90 天 TTL，由 `software.enterprise_saas` / `software.cyber_data_rails` / `software.vertical_ai_app` 声明式触发）：系统覆盖底层铁轨/System of Record 执行权威反 AI Agent 与 Vibe Coding 绕开（01）、去席位化按用量/工作单元计费跃迁（02）、专有数据与刚性安全/治理税防云巨头捆绑（03）、AI 独立 ARR 兑现与推理毛利检验（04）、以及 5 年高增速+扣 SBC 真 FCF+PEG/PSG 估值匹配（05）；
    - `ai_knowledge_intermediary_deep`（`AIKNOW_01..05`，90 天 TTL，由 `professional_services.legal_reg_data` / `professional_services.tic_certification` / `professional_services.consulting_bpo_staffing` / `internet.intermediary_marketplace` / `capital_markets.ratings_index_broker` 声明式触发）：系统覆盖法定签字责任/物理核验/零幻觉独家真值反人力工时与问答模板（01）、AI 提效提价扩容 vs 工时/人头/佣金通缩（02）、Coasean Singularity 智能体时代反去中介化（03）、抗科技巨头入口与 AI 原生垂类挑战者壁垒（04）、以及 5 年成长性+真 FCF+增速匹配估值（05）。
  - **已发布 `3.10.0` / `router 2.13.0` 不可变包**：library（已激活于 `current.json`）：`pkg_ccf367e4f99ca4499287a3c00a521e94463b718165ce254defb89202ab52ec1c`；routing（`2.13.0`）：`pkg_68892e5138aa8394cd2ed9c30c1751e511ffa415254898ff015583c00c76ad93`；`2.13.0` 含事实库：`pkg_f80096098a50f06481aa8f8fbca41e68c14f6e99d9d286080af5ec3c13f8f4c7`。
  - **全球 1,287 家无上限（口径 B）AI 软件与知识服务全景快筛榜（`reports/2026-12-25_ai_software_knowledge_v310/`）**：取消数量上限，跨全球 16 个市场实盘拉通 1,287 家去重活跃上市公司（美股 560 + 全 A 非 ST 含北交所小微盘 397 + 港股非 A+H 243 + 欧英瑞北欧日澳加印新 87），100% 零抄近道经真实 `v3.10.0` 引擎评分，并对冒头 77 家核心候选加跑二轮强制联网法证打假核查（自动隔离 25 家已收购/退市/私有化标的）；严格五维硬门分层结果：**0 家 5/5 完美全过关（印证 2026 年底极端哑铃分化）｜7 家 ⏳ 顶级卡脖子·等估值击球区（Palantir、Shopify、Cloudflare、华大九天、CrowdStrike、JFrog、Palo Alto）｜34 家 ⚡ 高成长/错杀准精锐观察池（微软、Cadence、Adyen、Workiva、Wise、PayPay、谷歌、Meta、Toast、AppFolio、ServiceNow、柏楚电子、达梦数据、Guidewire 等）｜159 家 🛡️ 强抗 AI 颠覆稳态收费站（标普全球、穆迪、港交所、腾讯、新思科技、伦交所、Constellation Software、中国汽研、西高院、北矿检测、华测检测、WSP、豪迈、中航信、携程等）｜1,087 家 🚫 AI 颠覆/席位通缩/工时通缩/去中介/排雷池**，交付交互式 `v310_ai_software_knowledge_shortlist.html` 与 `v310_ai_software_knowledge_shortlist.md`。
- **AIDD 全产业链与五维卡脖子狙击升级（`3.9.0` / `router 2.12.0` / `73 模块 · 307 题 · 22 透镜 · 62 事实题`，2026-12-25）**：
  - **2 套条件触发 5 题 AIDD 深挖透镜（`1.1.0`，共 22 套透镜、70 题；非 AIDD 公司 0 增题/0 开销）**：
    - `aidd_discovery_platform_deep`（`AIDDDISC_01..05`，90 天 TTL，由 `healthcare.aidd_biotech` / `software.bio_ai_platform` 声明式触发）：覆盖干湿闭环数据壁垒 vs 开源套壳（01）、临床 II/III 期硬数据与 MNC 真首付（02）、商业化捕获与现金跑道（03）、技术路线反绕开与巨头/竞品胜出壁垒（04）、以及未来 5 年高营收增速、底层造血力与 PEG/PSG 估值匹配（05）；
    - `aidd_enablers_manufacturing_deep`（`AIDDENAB_01..05`，90 天 TTL，由 `medtech.life_science_tools` / `materials.bio_consumables_excipients` / `industrial.pharma_automation` / `healthcare.aidd_cdmo_cro` 声明式触发）：覆盖 AI 需求乘数 vs 低端 FTE 通缩（01）、物理与法规咽喉卡位（02）、耗材粘性与地缘/融资周期韧性（03）、跨模态路线无关反绕开与竞品进入胜出壁垒（04）、以及 TSMC/HBM 级供给紧缺 5 年高增速、底层造血力与 PEG/PSG 估值匹配（05）。
  - **已发布 `3.9.0` / `router 2.12.0` 不可变包**：library（已激活于 `current.json`）：`pkg_3e23507aafab777494529010c27a932ad27cd426b854c4ae7611868a60b65398`；routing（`2.12.0`）：`pkg_7d23936990efd4d2a45375eeb1ed16a743a3ddaa80eea21ab9100146aa004541`；`2.12.0` 含事实库：`pkg_3a696621d9169f0164715129768c10c27f22c2950d6eb57f698f1a2f43a67c24`。
  - **全球 123 家 AIDD 卡脖子五维硬门精锐榜（`reports/2026-12-25_aidd_v390_sniper/`）** 与 **全球 17 市场 1,009 家无上限 AIDD 全产业链全景重扫榜（`reports/2026-12-25_aidd_uncapped_v310/`）**：取消 123 家数量上限，在全球 17 个市场去重实盘拉通并逐家零抄近道评分 **1,009 家** 活跃 AIDD/生命科学上市公司（美股 481 + 全 A 非 ST 含小微盘 316 + 港股非 A+H 含 18A 新股 133 + 欧/瑞/英/北欧/日/韩/澳/印 79），对冒头 **56 家** 高优候选加跑二轮强制联网法证打假核查（自动隔离 7 家 2026 年现金并购/退市标的：三星生物要约收购 PolyPeptide、CVC 收购 Recordati、赛诺菲收购 Insmed、阿斯利康收购 Rhythm、Curium 收购 Lantheus、Silence/Lifecore）；严格五道非妥协硬门分层结果：**2 家 🎯 5/5 全过关核心卡脖子精锐（药明康德、英伟达）｜1 家 ⏳ 顶级卡脖子·等待估值击球区（三星生物，法证核查发现 2026-08 配股收购 PolyPeptide 致估值偏贵至 30–35x Fwd PE）｜19 家 ⚡ 高成长卡脖子单维观察池（含新挖出的澳洲核药 Telix、韩国寡核苷酸 CDMO ST Pharm、国产高端色谱填料赛分科技、百奥赛图、印度 Divi's Labs，及药明合联、药明生物、百普赛斯、纳微、蓝晓、皓元、金斯瑞、Repligen、Natera、Twist 等）｜30 家 🛡️ 优质抗颠覆稳态龙头（含新挖出的德国核药同位素 Eckert & Ziegler、肖特医药、滨松光子、Royalty Pharma、中国同辐、Siegfried、Sotera、STERIS 及丹纳赫、赛多利斯、龙沙、西氏医药、Veeva 等）｜957 家 🚫 易绕开/弱防线/伪概念/排雷池**，交付交互式 `v310_aidd_uncapped_shortlist.html` 与 `v310_aidd_uncapped_shortlist.md`。
- **全七大核心池 1,194 家终极双轨快筛与反转总榜（`reports/2026-12-24_four_index_v360/`）**：八轮零抄近道 100% 闭环（沪深 300 + 中证 500 + 中证 1000 [中证 1800 全覆盖] + 科创 50 + 创业板指 + 官方深交所实时核验全量沪/深港通 709/709：`1,194` 家全量 `v3.7.0` 深评 + `1,121` 家 `v3.7.0` 双轨留痕 + `171` 只 A+H 双代码合并 + `41` 只 ETF = `2,527 / 2,527` 唯一代码，遗漏 `0`）；R7 反转重捞净增 46 家 + R8 中证 1000 全量 975 家净增双轨审计并深评 216 家，累计产出 **258 家过三闸门真反转候选池（180 家零红旗干净池，61 家 Tier 1 `REV≥7.0` + 119 家 Tier 2）** 及中证 1000 顶级隐形冠军复利池，并隔离 166 家周期高点、185 家磨底观察与 164 家禁接飞刀，提供专属 `v370_reversal_shortlist.html` 与全量 `v360_full_universe_shortlist.html`。

### 验收摘要（2026-12-28）

- `python scripts/ci_preflight.py`（Workflow 路径、内部导入、Ruff、Mypy `--platform linux`、Pytest 离线收集）：**全部 PASS**；Tarjan 循环依赖：**`0`**。
- 8 项 CLI 冒烟（`open_dashboard --plan`、`owner_job_cli`、`question_sets validate`、`iqs_background_worker`、`thin_scan`、`query_contract_cli`、`refresh_contract_cli`、`standard_answers`）：**8/8 PASS**。
- 跨仓四仓实测（含本地 `StockWiki`）：`test_vendor_subject_dispatch`（19/19）、`test_dashboard_owner` + `test_dashboard_company_result`（107/107）、`test_dashboard_prepare` 及 `test_strategy_reports_api` 全部 PASS，0 failed。
