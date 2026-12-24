# IQS 历史红绿对抗评测体系（Red/Green Adversarial Benchmark）

本评测体系用于在不修改生产状态的前提下，端到端检验 `invest-quick-scan` 题库、声明式触发路由与外部 LLM 模型能否在**历史事前时点（`as_of`）**有效区分：

- **GREEN（真长线复利大牛股，30 家：A 股 10 + 港股 10 + 美股 10）**：涵盖七大复利原型（友好中介、低占比关键部件、高值耗材/售后、多边网络效应、规模经济共享、稀缺特许收费站、深度工作流锁定）以及**刻意不含 7 原型的深度价值/低成本龙头**（中海油、中国神华、招商银行、紫金矿业，防止对非原型牛股误杀）。
- **RED（价值陷阱与伪牛股，30 家：A 股 10 + 港股 10 + 美股 10）**：涵盖 8 类常见买方踩坑模式——财务造假/存贷双高、伪提价权/渠道压货、高杠杆债务墙/周期顶点假低 PE、并购商誉黑洞与大股东掏空、银行/金融信贷黑洞、伪网络效应/补贴烧钱、结构衰退型假股息贵族，以及**无造假/无破产的慢失血硬骨头**（Intel 2020、IBM 2014、WBA 2019、东阿阿胶 2018、维他奶 2020、思摩尔 2021、PayPal 2021）。

数据集位置：[benchmarks/red_green/cohort.v1.json](file:///C:/Projects/invest-quick-scan/benchmarks/red_green/cohort.v1.json)（`iqs-red-green-cohort/1`）。

---

## 一、四步标准工作流（离线验证 + 主力机实盘 LLM 端到端对抗）

### 1. 校验 60 家对照集与实时 `v3.6.0` 路由完整性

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

1. **区分度**：全量 `v360_composite` `ROC-AUC >= 0.90`，A/H/US 三个市场单市场 `AUC >= 0.85`，`Precision@20 >= 0.85`。
2. **风险拦截与零误杀**：`veto_flags` + `lens_alerts` + 伪原型警示对 30 家 RED 陷阱拦截率 `>= 85%`（其中造假与高杠杆违约类须 `100%`），同时对 30 家 GREEN 牛股误报率 `<= 10%`。
3. **反压缩体检**：若某模型 `5–7 分占比 >= 70%` 或标准差 `< 1.35`，`compression_audit.compression_warning` 会自动亮灯，提示该模型需切换 Prompt/模型或在 `StockWiki` 侧开启分位校准。
4. **反事后穿越审计**：`hindsight_leakage_audit` 逐条比对实盘回答中 `evidence[].published_at` 与公司 `as_of`；若越界引用率偏高，需在搜索执行层收紧时间窗口过滤参数（如搜索引擎 `before:YYYY-MM-DD`），避免把“事后看新闻”误判为模型基本面能力。
5. **单题区分力排名（Wave B 实证依据）**：`per_question_discrimination` 按单题/构念输出 `ROC-AUC` 与红绿均差，直接指导 Wave B 去重与题干修订。
