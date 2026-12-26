# IQS 历史红绿对抗评测体系（Red/Green Adversarial Benchmark）

本评测体系用于在不修改生产状态的前提下，端到端检验 `invest-quick-scan` 题库、声明式触发路由与外部 LLM 模型能否在**历史事前时点（`as_of`）**有效区分：

- **GREEN（69 家：A 股 23 + 港股 23 + 美股 23）**：
  - `track=compounder`（30 家）：涵盖七大复利原型及刻意不含 7 原型的低成本龙头（中海油、中国神华、招商银行、紫金矿业）；
  - `track=cyclical_turnaround`（12 家，v3.7.0 永久合入）：涵盖供给侧/资本周期实质出清 + 成本曲线最左端（万华化学、牧原股份、中国宏桥、中远海控、信义玻璃、Micron）及无范式颠覆的治理/产品周期困境反转（燕京啤酒、杉杉股份、新东方、AMD、Meta、Netflix）；
  - `track=aidd`（9 家，v3.8.0/v3.9.0 永久合入）：涵盖 AIDD 真卖水人/临床验证赢家（Danaher、Thermo Fisher、Veeva、药明合联、森松国际、翰森制药、药明康德、蓝晓科技、百普赛斯）；
  - `track=ai_knowledge`（9 家，v3.10.0 永久合入）：涵盖 AI 时代底层铁轨、零幻觉专有数据、法定签字 TIC 与物理核验中介赢家（CrowdStrike、RELX、FICO、携程、贝壳、BOSS 直聘、柏楚电子、同花顺、华测检测）；
  - `track=shareholder_yield`（9 家，v3.11.0 永久合入）：涵盖特许收费/最低成本资源/零 CapEx 龙头/真注销回购食人族/稳健金融可持续股东回报标杆（宁沪高速、陕西煤业、宇通客车、汇丰控股、中银香港、中国财险、AutoZone、Chubb、Philip Morris）。
- **RED（69 家：A 股 23 + 港股 23 + 美股 23）**：
  - `track=compounder`（30 家）：涵盖 8 类常见买方踩坑模式——财务造假/存贷双高、伪提价权/渠道压货、高杠杆债务墙/周期顶点假低 PE、并购商誉黑洞与大股东掏空、银行/金融信贷黑洞、伪网络效应/补贴烧钱、结构衰退型假股息贵族，以及无造假/无破产的慢失血硬骨头（Intel 2020、IBM 2014、WBA 2019、东阿阿胶 2018、维他奶 2020、思摩尔 2021、PayPal 2021）；
  - `track=cyclical_turnaround`（12 家，v3.7.0 永久合入）：专门狙击三类致命抄底飞刀——**行业结构性颠覆/融冰块**（柯达胶卷、诺基亚功能机、GameStop 实体光盘、永辉超市传统大卖场、广汽集团合资燃油车、百度搜索受 AI 替代）、**长期 L 型僵尸产能磨底与债务墙**（晶科能源、协鑫科技、碧桂园、Peabody Energy）以及**企业活下来但老股东股权被清零/掏空**（重庆钢铁破产重整稀释、中国中冶关联重组剥离优质矿产）；
  - `track=aidd`（9 家，v3.8.0/v3.9.0 永久合入）：专门拦截 AI 制药伪概念/Biobucks 泡沫/Biofoundry 烧钱与低端 FTE CRO 陷阱（Exscientia、Ginkgo、23andMe、维亚生物、方达控股、医渡科技、美迪西、成都先导、博腾股份）；
  - `track=ai_knowledge`（9 家，v3.10.0 永久合入）：专门拦截 AI 软件与知识服务六类致命陷阱——通用问答被大模型穿透（Chegg）、呼叫中心 BPO 席位通缩（Concentrix）、静态目录席位流失（ZoomInfo）、薄壳/单行业周期伪 SaaS（微盟、明源云、广联达）、重人力定制假云（用友网络）、传统简历招聘去中介化（同道猎聘）与脉冲应收 TIC 陷阱（谱尼测试）；
  - `track=shareholder_yield`（9 家，v3.11.0 永久合入）：专门拦截六类致命高表观股息陷阱——燃油合资融冰块（上汽集团、东风集团股份）、单一老化产品融冰（养元饮品）、大卖场渠道颠覆（高鑫零售）、借债/永续债派息与 CapEx 悬崖（晨鸣纸业、新世界发展、AT&T）、并购杠杆与品牌衰退砍息（VF Corp）及诉讼负债黑洞砍息（3M）。

主数据集位置：[benchmarks/red_green/cohort.v1.json](file:///C:/Projects/invest-quick-scan/benchmarks/red_green/cohort.v1.json)（`iqs-red-green-cohort/1`，`dataset_version: 5.0.0`，**138 家零重复代码**；同时保留独立子集切片 [cyclical_turnaround.v1.json](file:///C:/Projects/invest-quick-scan/benchmarks/red_green/cyclical_turnaround.v1.json)（24 家）、[aidd.v1.json](file:///C:/Projects/invest-quick-scan/benchmarks/red_green/aidd.v1.json)（18 家）、[ai_knowledge.v1.json](file:///C:/Projects/invest-quick-scan/benchmarks/red_green/ai_knowledge.v1.json)（18 家）与 [shareholder_yield.v1.json](file:///C:/Projects/invest-quick-scan/benchmarks/red_green/shareholder_yield.v1.json)（18 家）供专项快测）。

---

## 一、四步标准工作流（离线验证 + 主力机实盘 LLM 端到端对抗）

### 1. 校验 138 家永久对照集与实时 `v3.11.0` 路由完整性

```powershell
python scripts/red_green_benchmark.py validate
```

### 2. 离线结构与压力仿真（零 API 费用，验证题库/触发/预警公式）

同时跑 `normal`、`llm_5_7_compressed`（模拟 LLM 5–7 分压缩压测）、`optical_trap_illusion`（模拟表观高 ROE/低 PE 迷惑压测）及 `wave_b_stockwiki_*` 预估场景，输出 JSON 评分卡与横向对比表：

```powershell
python scripts/red_green_benchmark.py simulate --output-dir tmp/red_green_sim
```

### 3. 主力机外部 LLM 端到端实盘测试（防事后泄漏两段式）

> **防作弊与成本可控原则**：
> - `prepare-live` 导出的所有 `route.json` / `manifest.json` / `questions.json` **严禁包含** `group`（红绿标签）、`category`、`subsequent_outcome` 或 `reference_scores`；
> - 每道题强制绑定各公司历史 `as_of`（如 `2015-06-30`、`2018-06-30`）并追加历史截止日防穿越约束；
> - 建议先用 `--sample-per-group 6`（12 家三地均衡抽样）冒烟验成本与延迟，再跑全量 60 家。

**Pass 1 — 导出基础 + 专业模块实盘任务（含预置 `scan.sqlite` 与 `routing_profiles.json`）：**

```powershell
python scripts/red_green_benchmark.py prepare-live `
  --output-dir tmp/rg_live_gpt `
  --stage pass1 `
  --mode full `
  --sample-per-group 6
```

使用 `StockQAbyLLM` 或任意外部 LLM 执行器按 `tmp/rg_live_gpt/tasks_pass1/<entity_id>/questions.json` 跑完并将观测写入 `tmp/rg_live_gpt/data/quick_scan/scan_observations.sqlite`（也可直接复用主力机 `StockWiki` 的既有 `scan_observations.sqlite`）。

**Pass 2 — 读取 Pass 1 实盘结果，按 `questions/lens-triggers.json` 自动生成触发透镜增量题（零重复问答）：**

```powershell
python scripts/red_green_benchmark.py prepare-live `
  --output-dir tmp/rg_live_gpt `
  --stage pass2 `
  --observations-db tmp/rg_live_gpt/data/quick_scan/scan_observations.sqlite
```

仅对 `tasks_pass2/<entity_id>/pass2_lens_questions.json` 中触发的深挖/排雷透镜（每触发 1 套仅 3 题）执行外部 LLM，并将结果追加写入同一个 `scan_observations.sqlite`。

### 4. 生成红绿对抗评分卡与多模型横向 PK

```powershell
# 单模型实盘评分卡（自动检测 AUC、分型拦截率、5-7压缩警报、事后泄漏率、单题区分力排名）
python scripts/red_green_benchmark.py evaluate-live `
  --observations-db tmp/rg_live_gpt/data/quick_scan/scan_observations.sqlite `
  --scan-db tmp/rg_live_gpt/data/quick_scan/scan.sqlite `
  --model-label "gpt-5.4-live" `
  --output-json tmp/rg_live_gpt/scorecard.json `
  --output-md tmp/rg_live_gpt/scorecard.md

# 多模型横向对比（例如 GPT vs Claude vs Gemini vs GLM vs DeepSeek）
python scripts/red_green_benchmark.py compare `
  tmp/rg_live_gpt/scorecard.json `
  tmp/rg_live_claude/scorecard.json `
  tmp/rg_live_glm/scorecard.json `
  --output-md tmp/rg_model_battle.md
```

---

## 二、核心验收门栏（主力机实盘模型选型与 Wave B 迭代参考）

1. **区分度**：全量 `v360_composite` `ROC-AUC >= 0.90`，双轨 `reversal_score` `ROC-AUC >= 0.90`，A/H/US 三个市场单市场 `AUC >= 0.85`，`Precision@20 >= 0.85`。
2. **风险拦截与零误杀**：`veto_flags` + `lens_alerts` + 伪原型警示对 69 家 RED 陷阱拦截率 `>= 85%`（其中造假、高杠杆违约、柯达/诺基亚式行业颠覆飞刀、Chegg/BPO 式 AI 穿透及融冰块/借债派息陷阱须 `100%` 被拦截），同时对 69 家 GREEN 牛股误报率 `<= 10%`。
3. **反压缩体检**：若某模型 `5–7 分占比 >= 70%` 或标准差 `< 1.35`，`compression_audit.compression_warning` 会自动亮灯，提示该模型需切换 Prompt/模型或在 `StockWiki` 侧开启分位校准。
4. **反事后穿越审计**：`hindsight_leakage_audit` 逐条比对实盘回答中 `evidence[].published_at` 与公司 `as_of`；若越界引用率偏高，需在搜索执行层收紧时间窗口过滤参数（如搜索引擎 `before:YYYY-MM-DD`），避免把“事后看新闻”误判为模型基本面能力。
5. **单题区分力排名（Wave B 实证依据）**：`per_question_discrimination` 按单题/构念输出 `ROC-AUC` 与红绿均差，直接指导 Wave B 去重与题干修订。
