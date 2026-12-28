# invest-quick-scan — Schema（维护规范）

> 本文件与 `STATUS.md`、`docs/ACTIVE_PLAN.md` 共同构成最小三文件 PWF；不再维护 `docs/implementation/`、`docs/plans/` 或追加式历史日记。

## 初心与职责边界（最高优先级）

`invest-quick-scan`（IQS）是轻量级上市公司快速扫描与事实画像模块：

- **核心职责**：维护评分题库（`IQS v4.2.0 / router v2.19.0`：85 模块 / 357 题 / 33 透镜，基础必做 36 题 = 24 核心 + 7 杜邦 + 5 五力）与 64 道结构化事实题（`questions/facts.json` `2.0.0`）、公司路由拼装、标准答案结构校验（`answer_validation.py` / `standard_answers.py`）、面向 `investment-dashboard` 的 `--api-only` HTTP 产品服务（`/api/product/*` + `owner_job_cli.py`）以及有限单 tick 后台补扫器（`background_worker.py`）。
- **保持轻资产**：只存结构化问答、分数、置信度、简短依据、来源 URL 与必要运行状态，不下载或保存公司财报、公告、网页全文。
- **跨仓边界**：
  - `investment-dashboard` 是唯一保留的前端消费面，仅通过 `/api/product/*` HTTP 路由与 `scripts/owner_job_cli.py`（`iqs-job/1`）调用 IQS；已退役独立旧 UI（`iqs-question-bank-ui-lab`）与在线实验性 `shared_company_engine`（`company_agent_lab`/`runtime_lab`）。注：`scripts/iqs_scan/answers/answer_validation.py` 仅保留对只读归档仓 `iqs-company-agent-lab`（`iqs_company_agent_lab.api`）的惰性可选导入以兼容历史已保存出版物回读，不参与实盘扫描。
  - `StockQAbyLLM` 承担联网 LLM 执行、预算账本（`work.sqlite`）与模型降级，通过 `scripts/answer_validation.py`（`iqs.answer-validation-api/1.1.0`）读取 IQS 答案校验契约。
  - `StockWiki` 承担公司身份、名单与不可变观察库（`observations.sqlite` / `scan.sqlite`），主流程保持兼容。

## 四条硬底线（不可妥协）

1. **成本硬顶**：每日美元预算硬顶（默认 `$2.00/day` PAYG，`$0` 订阅模型不触发误阻断），严禁死循环派发或重复重发未知在途付费请求。
2. **身份与归属严格**：按 `entity_id` / `security_id` 精确绑定，禁止按名称猜合并或跨公司/跨证券张冠李戴。
3. **零凭据泄漏**：API Key 仅放环境变量，不写入配置文件、JSON 产物、日志或提交；脱敏契约测试保持常绿。
4. **评分与事实诚实**：保留暂定分与 `confidence=low` / `missing_fields`，不编造财务数字或默认填 5 分；事实题不评分（`score=null`）。

## 反过度门禁原则

- 不建立逐任务/逐文件审批回执、静态 anti-trick 门禁脚本、多代历史协议白名单或为了改题库错别字而设置的阻断式发布锁。
- 诊断、日志、展示快照与可选元数据失败不得阻断核心扫描、保存或读取流程。
- 生产配置 `config/dashboard.local.json` 为本机忽略文件，测试必须使用临时目录夹具。

## CI 卫生与推送前预检

- `.github/workflows/*.yml` 中的 lint/typecheck/测试工具须锁定版本（`requirements-ci.txt`），禁止无版本 `pip install`。
- 删除或重命名模块、脚本、schema 或测试文件时，必须在同一提交同步清理 `tests/` 与 `.github/workflows/*.yml` 引用。
- `git push` 前须通过 `python scripts/ci_preflight.py`（已由本地 `.git/hooks/pre-push` 自动执行，可用 `--install-hook` 安装）。
