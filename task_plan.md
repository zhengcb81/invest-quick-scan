# invest-quick-scan 当前实施计划

S6 开发与发布验证入口见[本仓 P3-06 定向回归与发布批次](docs/plans/s6-p3-06-iqs/task_plan.md#2026-12-04-定向回归与发布批次)。

## 2026-11-23 当前交付：已付恢复与新收费职责已收口

IQS源码 `b845b1fca198c71553433fb58a3d98bbdf89da66` 已提交并推送既有origin，远端同SHA核对。StockQA此前的 `ca7900d` 源码与 `a91a164` 模块PWF继续有效；本轮未改F4。

StockQA模块PWF同步已保留另一harness远端已发布的F4提交，并正常整合推送至`e64c3e5f684c3cacce45b4a7c7ebe45af7b50c0b`；没有覆盖、强推或重做其源码，亦不以此代签F4验收。

三类操作已分开：纯查看/附着返回原任务引用，不查新收费权限；已付恢复按原记录和原材料校验，不受未来模型参数/预算文件影响；真正新发送才校验当前参数、权限与额度，并比较本次执行快照。普通preview、resolver、start和resume共用原引用关系，最终原owner状态变化会重新选择操作，不增加协议、审批或持久状态。

此前整文件158通过/17失败的4组问题已同节点修复；原17失败与必要边界共34项通过，同一非作者9项尾验通过并ACCEPT。11-23核对待提交内容与已审内容一致，不机械重跑整套。原公开服务实跑附着正例通过：改变未来模型控制、缺少未来费用文件仍返回同一原run，0新进程，launch次数和任务数不变。

本轮门禁/设计修复已完成，最近失败明细保留在[故障与收口记录](docs/implementation/reviews/PRESEND-SIMPLIFY-20261121/report.md)。产品主线仍有中微16实体题+2挂牌题、新完整快照和UI验收；本次未发新模型请求，不把源码交付算作18题已完成。下一步只沿原任务公开预检与接续，已付10题不重问，冻结资料日不倒改；三家公司及F4继续避开其他harness。

## 2026-11-21 收敛过程与真实失败（后续结项见11-23）

用户最新指定本线程专心修复杂设计与门禁，F4由其他harness负责。此前已核实[实际F4上线范围](C:/Users/郑曾波/Projects/company-wiki/docs/plans/feedback-loop-2026-11-17/f4-rollout.md)和日志缺口，本线程F4候选已安全留档并退出该实施；其他harness随后产生的F4/业务WIP保留，不纳入本组发布。F4不是本组交付前置。最近真实失败的原任务、阶段、时间、费用事实、接续动作与验证细节集中在[故障/收敛记录](docs/implementation/reviews/PRESEND-SIMPLIFY-20261121/report.md)。

|工作|有限完成条件|当前状态|
|---|---|---|
|F4交接|保留已做候选、未修发现及最近真实失败细节，明确不是本线程前置|已交其他harness范围；[本机补丁/测试/开放P2](runs/amec-rescore-20261121/f4-handoff/README.md)，不继续实施|
|重复检查|固定会话绑定不反复启动外部CLI；原子发送意图前仅一次实时权限检查；原生预算和防重复发送保留|完成：实测26→3（2 register+1 permission），非作者终审ACCEPT|
|未发送接续|未发失败释放原任务，已收10题保留；已发未知不误释放/重发|软件完成；后续原paid混合恢复根修已通过针对性测试和独审，待原任务实验|
|统一状态判定|由原store按真实发送/响应决定能否release，不在transport复制一份证明或依赖prepare对象已返回|完成：删除约70行重复证明；causal共用、旧1.3兼容、日常短CI及独审通过|
|普通运行就绪|普通开库和启动不深扫全部历史；当前work/lease/额度/ACK各按原事务检查|完成软件根修；显式审计、旧迁移保留，14新例进入原日常CI，非作者ACCEPT|
|产品恢复入口|纯附着返回原任务；全paid新启/恢复复用既有paid能力；pending实际续发才走新收费边界，公共引用一致|完成；原17失败及必要边界34通过，非作者9项ACCEPT；11-23真实纯附着通过，源码b845b1f已发布|
|真实收口|从原任务完成中微剩余题、原生入库、新结果/UI、零重问恢复；其他三家由并行harness交付|10题已入库且ACK成功，剩余16实体+2挂牌；新完整快照未登记|

StockQA两组根修已正常钩子发布并推送`ca7900d249b8a5f1d9b5fa891b92028c773a9a9d`。干净组合3项和非作者12项通过；临时发布树已删除，同文件另线WIP字节保留。11-21原任务第4次launch显式seal实跑exit0：10原paid/原包全部挂回，API/model/new_attempt/new_generation均0、原10个package绑定未变，实体16 pending；当时security原预览200/can_start=true，0API。此前错误环境下的seal409已实查为sandbox阻止CLI导入写默认日志，不能误判为业务权限拒绝，更不能倒推13:09原故障原因。产品入口后续已由11-23节点结项，完整剩余18题和新快照/UI仍未完成；F4另线不等待。

## 2026-11-21 三家公司完整扫描与中微空分重评

用户授权继续沿原部署、原工作区和预算完成药明、阿里、MongoDB的真实完整快扫，以及中微28个原空分的新判断。保留旧答案/旧快照，暂定分与证据缺口同时展示；不扩产业链等支线，不重复索要权限。

**并行分工（用户随后指定，优先于下表的原调度）：** 另一个 harness 正推进 Dashboard 的 `THREE-MARKET-FORMAL-RESULTS-20261121.md` 与 `CROSS-ID-DASHBOARD-RETURN-20261121.md`，负责药明/阿里/MongoDB 的正式扫描、登记、历史和跨 ID 回跳。本线程避开其代码、服务重启、配置和重复扫描；仅推进中微28题重评、原8题保留及其恢复验证。AMEC 准备使用独立状态目录，模型顺位和共享额度沿用原 owner；准备动作涉及公共固定文件命名空间时必须使用原串行锁，不能复制工作库或绕过并发控制。三家覆盖及回跳在收到该 harness 的实际交付后合并验收，不把分工等同于已完成。

**用户补充的研究深度：** 快扫不以公司文档、母公司单体报表、单位全成本或完整财务尽调为前提。分数与证据强弱分开，缺项只突出可能改变判断的实质未知，可为空。StockQA 已移除 standalone_issuer 的“只有集团数字就强制空分”旧提示，代码 `2f649c8` 已推送、受影响组合203项通过；数字口径真实性保留，旧请求/原回答不倒改。本轮不新增暂停/取消框架或争写另一harness的UI文件。

**未发送故障与简化：** IQS_13/14 于13:09 UTC在真实HTTP之前失败，原错误只保留 `QuickScanWorkPersistenceError` 类型，尚不能认定底层原因。两题没有send intent、预算attempt或响应；已通过原公开store接口原子释放为pending，前10题付费checkpoint哈希不变，0 API。新修复将未发送失败自动归还原任务，并保留安全错误码；针对性65项通过、独立审查中。另核实正常发送前存在多次重复权限/anchor子进程，正在收敛：固定绑定在会话加载时核对，实时权限/额度在实际收费边界核对，已付保存与恢复不重新审批。不新增协议、门禁或调度层。

|阶段|工作|状态|
|---|---|---|
|运行核实|中微原身份、主体、预算/模型、36题定义及28题范围；三家由并行harness负责|中微完成|
|真实问答|三家公司由并行harness扫描；本线程重评中微28题，持续保存与原生交付|中微10题已保存（8有分、2原规则空分）；16实体题及2挂牌题待继续。两道发送前失败题已释放，无重复收费|
|入库与UI|完整快照、分数/置信度与关键未知；旧详细缺项折叠展示、历史与回跳|待验收；页面改动避开并行harness，交接后收口|
|恢复与交付|重开/重复接续零重问、独立审查、PWF提交推送|待验收|

下一步：按顶部收口重复检查和统一未发接续，独立审查后从原任务继续剩余16实体题及2挂牌题；已保存10题已入库且ACK成功，不重问、不等待F4。随后使用实际新观察和原8题登记新快照，核对UI/冷恢复。原规则下两道已付空分只走真实新重评，不改写原答或伪造资料日；三家公司正式扫描和跨ID UI由另一harness推进。新28题的信息截止日为2026-11-21；组合结果保留原8题的资料日。

## 2026-11-21 三市场身份补齐与覆盖盘点（THREE-MARKET-COVERAGE）

回应 Dashboard [施工卡](C:/Users/郑曾波/Projects/investment-dashboard/handoffs/owner-requests/invest-quick-scan/THREE-MARKET-COVERAGE-20261121.md)。**阿里 09988 的 r25 身份已补齐**：经 StockWiki 公开 onboarding facade（submit→stage-import→bind-proof，ONB_f8bd7c06 `completed`）把业务端 verified 发行人与 HKEX FY2025 证据移植进 r25 owner workspace（实体/挂牌与业务端同 ID，universe 215 人未动）；前两次尝试（profile 配置缺、rev3 re-anchor 回执不可移植）按 facade 具名拒绝处理，scan.sqlite 用开工前字节备份恢复后以 rev2 直录回执完成。药明/MongoDB 两端凭据经公开 bridge 前后取证 resolved；三家正式/草稿/历史盘点为 0（唯一旧版 thin-scan 草稿具名不可原生发布），无登记触发；中微 `cas_6cab1b94d8f45d42c750` 同 ID 浏览器往返复跑通过；另以真实 007787a 组合栈（Dashboard main 检出即验收提交，只读）复验四家 quick-scan：阿里 `workspace_listing_unresolved` 消除、公司视图保留原实体/挂牌，药明/MongoDB/中微与验收读数一致。**零代码改动、零模型/付费调用**；数据写入仅 r25 scan.sqlite + identity_receipts.sqlite（六库开工前备份留 `backups/three-market-20261121/`）。交回报告与证据：[report](docs/implementation/reviews/THREE-MARKET-COVERAGE-20261121/report.md)。剩余：三家正式结果需预算内 r25 原生扫描；阿里入筛选需 membership request。

## 2026-11-20 暂定评分与证据强弱分开

按用户最新要求，证据不足本身不应强制评分为空。有判断依据时给1–10暂定分，同时明确低置信度、已知依据、假设及缺失信息，让用户自行判断。事实数字仍须有真实出处，不为分数编造财务数据。复用既有 `scored`、`confidence`、`missing_fields` 和 `coverage`，不新造另一套分数/准入协议。

|阶段|工作|状态|
|---|---|---|
|职责核查|普通/共享提示、保存、汇总及UI中“低置信度即清空分数”的条件|完成|
|实现|新请求明确给暂定判断；保留低置信度分数与证据提示，旧冻结请求和原答案不改写|完成，六域已并线|
|验收交付|针对性正反例、公开链路和独立审查；同步PWF并提交推送|完成，独审ACCEPT；有远端owner已推送|

本轮实现和验证见[暂定评分报告](docs/implementation/reviews/PROVISIONAL-SCORING-2026-11-20/report.md)。原中微28条空分不倒填；原8个有分答案中1个低置信度现在明确标为暂定。下一步回既有F05/W11真实事实闭环，本轮不自动发起历史重评或扩大支线。

## 2026-11-20 拒绝规则的设计收敛

逐域核实实际误拒，并让公共接口按实际数据与操作职责工作。兼容版本由协议族和实际字段解释，已付恢复使用原冻结记录，回答质量与逐题状态可保存、入库和展示。身份、数据绑定、幂等、防重复收费及真实新发送额度由对应 owner 负责。

|阶段|工作|状态|
|---|---|---|
|误拒盘点|追溯版本、标签、尺度、发布资格及恢复条件的实际拒绝证据|完成|
|结果语义|保存/发布来源与回答质量分开，原始缺题与不足证据如实显示|完成|
|兼容接线|公开接口及 V2 schema/metric 小版本兼容；独立 scope 不受已知失败串行阻挡|完成|
|验收与 PWF|受影响正常与冲突场景、独立复审、原36题登记及公开链读回|完成；实现已推送，自建临时工作树已清理|

中微原36题已登记为 `cas_6cab1b94d8f45d42c750`，公开 read/history 返回同一 formal 快照：8 scored、28 insufficient_evidence、总分为空。原部署配置的 StockWiki CLI→IQS HTTP→Dashboard adapter 已读回36题与28缺证据，未重问或修改原答案。formal 仅指原 owner 发布来源可核。回归421项，独立复审 ACCEPT，详见[本轮报告](docs/implementation/reviews/GATE-SIMPLIFY-2026-11-20/report.md)。下文日期段是阶段历史，不覆盖本节；下一产品主线仍按既有 F05/W11、G4 与规模计划，不扩支线。

## 2026-11-16 各模块 PWF 与接口演进（历史）

保留 11-14 固定 I1–I7 的验收证据。对九个现行模块分别核对当前提交、公开边界、调用方、最新业务交接及本仓下一步。总控维护跨仓状态，各 owner 维护各自 PWF。

|阶段|工作|状态|
|---|---|---|
|当前版本与归属|九仓公开入口、当前代码和 owner PWF 按[分仓路线图](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/README.md)对账|已核对|
|StockQA 恢复合同|以已结算原响应和原任务状态处理无可保存答案。完成、截断、过滤及新的终止标签继续使用同一原回执|实现与独立复核通过，`322887f` 已随 `b702ed2` 推送|
|StockWiki → IQS → Dashboard|V2 最新结果与历史显示多个实际尺度，保留原逐题引用和单尺度响应|已验收代码，Dashboard `fd8b3db` 已推|
|Dashboard 公式筛选|表达式版本由其实际服务端验证，解除同全局版本白名单的绑定|已验收|
|分仓 PWF|同步九仓和 StockWiki 两份已交付子计划。原 I1–I7 验收版本另见其报告|已同步|

真实工作按最新证据更新。中微已到 35/36。11-16 IQS_22 owner 预览和确认经实物核验通过，仍待应用决议、真实末题及正式登记。StockWiki 的上一轮研究源码已提交。其新研究交接包含药明可读来源及阿里巴巴、MongoDB 仍缺的来源绑定。Dashboard B-04、E07 和 F05/W11/G4 的真实覆盖沿原计划推进。

## 2026-11-15 PWF 对账与模块边界收敛（历史）

I1–I7 固定来源组合已于 11-14 完成；测试范围、固定 commit、快速套件结果和独立 `final_boundary_review` ACCEPT 见[固定组合报告](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/fixed-combination-2026-11-14.md)。旧路线图 P2/P3/P4 已纠正为完成。真实业务范围 F05/W11/G4、名单/公司覆盖和部署运维仍按主计划单独推进，不拿软件组合验收代替。

### 当前代码状态与测试边界

模块代码状态以本轮只读对账的源代码基线为准；之后落地的 owner PWF 同步提交仅改 Markdown，不代表源代码重新验收。IQS 的 MANIFEST-DELIVERY-01 计划/状态/证据提交也不改模块实现。各 owner 代码基线与 WIP：StockQA master@f6897ac（4 个源码/测试 WIP）；StockWiki master@0450506（10 个源码/配置/测试 tracked WIP）；Dashboard main@3f83bb5（tracked WIP handoffs/owner-requests/filing-fetch/IMPROVEMENTS.md，以及一份尚未跟踪的 company-wiki owner handoff 副本）；Theme master@00e4fbd；Industry main@bb0c3b9；Company Agent master@ba54694；Runtime codex/agent-run-02@369a44b；原工作台 UI master@3ed6391（2 个生成 JSON WIP）。代码基线与固定组合测试 pin 分开记录，PWF-only提交在最新进度记录中逐仓列出。具体路径和测试 pin 见路线图。

模块收口之外仍开放的 owner 计划继续独立有效：StockWiki company-assessment-lineage-v2 等总控跨合同复核；StockWiki dashboard-owner-improvements Phase 4 仍在进行；Dashboard D00 的 B-04 仍为其 PWF 下一步。Dashboard 新出现的 company-wiki CANDIDATES-FIX-01 交接副本称 owner 修复已并入主线；只读核对确认 owner master@09fe9ca 包含其所列 569615ec，该项不替代 Dashboard B-04 验收。固定组合只关闭 I1–I7，不覆盖或清除这些业务计划。

### 架构复核结论

独立复核未发现新的跨域私有实现调用。此前提出的“核心域应支持同一进程多资源根”建议已复查并撤回：项目按单个 IQS checkout 运行，随版本发布的 schema、题库、指标注册表属于代码资源，用该 checkout 的 `REPO_ROOT` 定位是合理的；不需要多 checkout 资源注入框架。运行期状态、workspace、数据库、模型配置和 owner 数据则由部署配置或 owner 公共接口选择。公开 Dashboard 启动器解析 `data_root`/配置后把 `state_root` 和 `workspace_root` 交给服务；现有隔离测试分别覆盖 Dashboard 快照/任务状态根与 StockWiki workspace（`test_view_launcher.py`、`test_dashboard_iqs_public_integration.py`、`test_dashboard_prepare.py`）。本地配置将运行目录显式放在 checkout 内是部署选择，不是隐式路径泄漏。没有证据支持修改生产代码或新增多根支持；P5 以“审查后无需改码”关闭。

模块化收尾按固定范围已完成：能力域公开 API、依赖方向、私域负例、兼容 DTO、真实 owner/HTTP/CLI 与 UI 组合均在固定 pin 下通过。它不宣称 Python 同进程具备反射安全沙箱；新跨域能力仍由 owner 的公开 API/wire 提供并用边界测试守住。后续实质工作回到根计划中的产品主线，不再把抽象路径争议作为新门禁。

## 2026-11-15 OWNERPKG-IQS-MANIFEST-01（中微36题历史执行记录）

回应 Dashboard D00 的 MANIFEST-DELIVERY-01。本轮零 MiMo 预算（重跑按 §2.3 待操作者确认额度，未派发任何付费请求）。完成：①数据缺口证实——manifest §2.2 引用的 run-4205968 实为 **1/36 题 scope run**（`result.json.scope.json`：requested_question_count=1、whole_manifest_answered=false），11-08 完整批次失败（2 scored + 6 insufficient + 25 error + 3 题未跑），**36 题 scored/answered 观测数为 0**，交付必须先重跑；②SW workspace 落点更正——IQS worker_read 传 `--root config["workspace_root"]`，真实交付目标是仓内 `runs/r25-live/owner-workspace`（store_id 哈希逐位吻合 SW-PROJECTION-01 实跑日志），非 StockWiki checkout；③形状离线验证——用真实冻结 manifest（prepare_4283c570，pkg_0151/modrel_9973）构造 V2 请求（6 个 lineage group 完整划分 36 题、12 个 diagnostic_only 题 construct=null 如实承载），SW `_validated_v2_manifest` **PASS**；同题 V1 投影被 SW 拒为 `manifest_invalid`；④§2.1 不可满足三角证明——IQS_06 自初始基线即 rubric 2.0.0（1.0.0 定义从未存在）、题库契约"同 ID 禁改 rubric/构念 + common 必须恰有 IQS_01–24"使 31×1.0.0 与 5×2.0.0 均无法合法归一、diagnostic 题 construct=null 是目录权威设计；⑤可执行 operator 顺序更正为 publish-release→import→record-authority→register（import 入口先 `require_published_release`）。

**已知边界：** V2 混尺度下 SW read 可达 formal（manifest §1 字面目标达成），但 Dashboard 冻结 adapter 要求 `scale_version` 非空字符串（`_map_company_result` lineage_unknown 拒绝），`latest_formal` 仍 null——E07 全链需 Dashboard 契约接受 V2 `scale_versions`（另立包）。重跑前置风险：11-08 级联失败根因在 StockQA `qa_engine.py`（`stopped_reason` 置位后全部 not_dispatched、批次 blocked 无恢复），该仓不在本包授权内，不修则重跑可能再次级联中止。状态与 runbook：[STATUS.md](docs/implementation/parallel-lanes/packages/2026-11-15-iqs-manifest-delivery-01/STATUS.md)（证据含 SHA 清单）。

**2026-11-15 晚·重跑执行实录（操作者授权后；session 花费 $0.33 / 累计 $2.51，cap $25，107 attempts 全 settled）：** owner workspace 双库迁移（scan.sqlite 6→7、work.sqlite 26→27，均仓内自带迁移器 + 字节备份）；11-08 遗留 2 笔 leased 与后续超时/截断项共 **20 笔 owner work-decision 决议**全程留痕（`runs/manifest-delivery-01-decisions/`：intent/evidence/derive/delegation confirm rc1_* /apply recorded，0 伪造、0 手写账）；bank_reuse 逐字节复用冻结 manifest 459f1945；三轮根因修复：pack_size 4→2（租约超时级联）、max_output_tokens 16384→32768（响应截断 length）、search_unverified 靠重试代际突破（DUPONT_06/07 第 4 次成功 executed）。**最终 28/36 覆盖，本轮交付未成**：PORTER_01/02 响应 `response_status=content_filter`——provider 内容过滤状态在三仓代码零映射，决议不受理（仅 completed/length）、retry 依赖先有 resolution、runner 关闭需有效租约（已过期）→ **协议缺口致 2 题卡死**，连带 PORTER_03–05 与 security IQS_22–24 无法派发（批次编排 entity 全过才启 security）。36 题不可全盖 → register 必然 manifest_incomplete → 不交付（禁裁剪）。缺口分析与三选项（StockQA 协议补丁 / 等 provider 行为变化 / 放弃本轮）见 STATUS.md §10，待操作者决策。

**2026-11-16 续跑终态（操作者选 A 后推进；累计花费 $2.7 内、cap $25）：** StockQA 协议补丁已交付（`codex/qa-content-filter-resolution-01` commit `14f1a1c`：中性 known_response_no_accepted_answer 受理集加入 content_filter，specific-fault reasons 仍限 completed；定向测试 4 绿、其余为迁移前基线既有红）。PORTER_01/02 随即决议成功（rc1_37d77cc8/rc1_3342172f）且 gen2 executed。**IQS_22 preview 拒因定位为 security 作用层需对应范围 permission 请求**（entity 请求只含 33 字段；用 11-08 security 请求 rv1_b009d0eb 重建后通过，rc1_7adae578）。**36/36 全部 result_ready、entity+security 双包同批 owner_ready（历史首次）**；owner 交付 33+3 包 0 错误码、36 观测全部 published 入 owner store。SW operator 链完成 publish-release（V2 owner manifest 36 题 sequence 1）→ import（V1 source projection 绑 artifact）→ record-authority（sequence 1），**register 被拒 observation_answer_unusable**：36 题中 scored 8（IQS_01/02/24 + PORTER_01–05）、**insufficient_evidence 28**（IQS_03–23 + DUPONT_01–07）——provider 诚实判定（每答仅 2 条证据、检索片段缺定量输入），非管道故障；裁剪 manifest 被 release_of_record_conflict 阻断、放宽规则属 owner 合同变更，两条捷径均不走。**读面从 company_not_registered 前进到 company_result_not_registered**；形态/覆盖/权威/导入四项已闭环，唯一剩余开口是 28 题转 scored（研究质量：提高检索证据密度 ≈$1 或换截止日 ≈$1.3，或接受无 formal）。交付包 `delivery/`（V2 manifest + V1 投影 + 36 refs 请求 + 36 C06 包 + 拒绝/读面/registry 证据 + 42 文件 SHA256SUMS + HANDOFF.md）。

## 2026-11-14 能力域包迁移与固定提交验收

十个能力域已迁入 `scripts/iqs_scan`，原 CLI 路径仍可运行。域间走显式导出的 API、HTTP 或 owner CLI，有状态的网关与适配器各自维护状态。固定组合核对普通和共享执行、冷恢复、缓存刷新、事实消费、原工作台和 Dashboard。测试与部署边界见[组合验证报告](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/fixed-combination-2026-11-14.md)。

**模块化专项工程验收已完成。** I1–I7 及默认快速套件通过，独立复审接受当前实现。根计划继续 F05/W11/G4 和规模化。正式服务的切换、真实事实与模型回答质量沿主线记录。

原 8766 工作台已按现有配置重新启动，48 个评分模块、222 道评分题、61 道信息题和 215 家名单可读，任务及结果接口通过。Theme 和 Industry 的公开入口已复读并导出真实的宁德时代事实记录。该记录提供 19 条探索候选，严格模式无已验证命中。

## 2026-11-13 并行模块审查状态（历史快照）

八个外仓包已合入各自仓库，IQS 的 C38/C5 已实现。I1–I7 都有定向通过记录。I3 用隔离库验证了原生已付回答恢复、未知请求暂停、未发送分类，以及重复接续、导入与 ACK。固定来源组合复跑与独立总审仍待完成。

**本轮架构裁定：不把每个平铺脚本包装成类。** 类适用于持有状态/资源/生命周期的对象；脚本和纯规则通过能力域包、版本化 facade、DTO/CLI 契约和单向依赖边界组织。当前 136 个脚本仍在 `scripts/`，已按 10 个能力层建立显式清单；这是可执行的迁移护栏，目录本身尚未完成包化。

边界测试从“只检查少数下划线导入”补到完整脚本清单、跨域导出/协议与绑定声明、模块及公开类对象别名/构造后私有成员、常见动态导入、被冻结导入映射。它发现并修正了多项 `PUBLIC_API_EXPORTS` 与真实绑定不一致。最新边界/loader组 **80 passed**；受影响的题库、答案、路由、模块/查询/交换/派发/部署合同组 **158 passed、57 subtests passed**。独立审查者对最新无 `as` 导入、实例构造、条件表达式反例复跑后 **ACCEPT**（80 passed），范围限于常见显式源码路径，不是运行时沙箱；固定来源 I1–I7 复跑仍待进行，所以本专项保持 OPEN。

| 包 | 主线提交 | 合并后复核 |
|---|---|---|
| MC-SW | StockWiki `f2bc73f` | 169 passed / 1 skipped；未做生产迁移 |
| MC-CA | Company Agent `ba54694` | 38 passed；本地 `.codegraph` 保留 |
| MC-IN | Industry Research I5 `bb0c3b9`（`origin/main`已核对） | 全仓历史232 passed /105 subtests；I5客户端95 passed /13 subtests；独立ACCEPT |
| MC-TH | Theme I5 `00e4fbd`（本地提交，无remote） | 全仓历史96 passed；I5集成101 passed /1既有skip；独立ACCEPT |
| MC-QA | StockQA `749f6e1` | 100 passed / 1 skipped；10 个既有未跟踪用户文件保留 |
| MC-RT | Runtime `f58e0c4` | 210 passed / 1 skip；current 25、legacy 7/1 skip、integration 6；LF 字节检查修正后通过 |
| MC-UI | UI `3ed6391` | unittest 298 OK / 6 skipped；static boundary 22 passed / 1 skipped；本地生成快照哈希不变 |
| MC-DASH | Dashboard `3e401cf` | 367 passed；由 MC-IQS 做真实组合接线与剩余相邻向量验收 |

**已经完成的 MC-IQS 工作：** StockWiki C38 `membership_request/1.0.0` 已经接入 IQS 的固定公开 CLI；同键重放、不同负载冲突、owner 版本 pin、HTTP 读写及重启后历史读取在隔离 StockWiki workspace 验证。C5 单一快照、兼容分段投影、IQS 自有启动装配和 `--no-refresh` / `--plan` 行为已落地；UI 静态资源由 `src/app` 提供，IQS 不再读 UI 生成回答文件。相关 C38/C5 组 **120 passed**；包含共享引擎、Dashboard、C5/C38和公共边界的核心组合 **296 passed**；题库/路由组 **148 passed、216 subtests passed**。

**仍未完成：** I1–I7 固定来源组合。I2 标准 Runner 的 31 题冷跑、热恢复已通过（31.55 秒），I3 隔离恢复、封包、导入及重复 ACK 已通过（240.24 秒），I4 新鲜缓存、热复用、过期刷新和只读历史组合已通过（376.88 秒），I6 工作台实际启动、HTTP 查状态和重开不重复启动已通过（2 项）。

本轮 C38/C5 和前置回归均用隔离数据、loopback 及脚本响应；未调用收费 API、未写正式名单/业务数据库。Windows 深层 pytest 临时路径问题通过仓库忽略目录下短路径解决；只在 sandbox 阻止原子 hard-link 的发布测试改用获准的本机测试执行环境后通过，均未修改生产代码来绕过测试环境限制。

## 2026-11-11 九仓未提交/未并线盘点完成

**当前新增进展：改动归属已查清并写回原9张MC卡，已安全清理临时产物并合入一组真实漏合修复；模块化专项仍未完成。** 详见[盘点与处理总表](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/intake-audit/README.md)。

- IQS原28份tracked WIP、QA canonical/1.8候选、Runtime两边独有实现全部保留。CA公开API已在主线；旧G2/F05/E12/报告分支或真祖先或等价补丁，不重复合。Runtime的codex/agent-run-02就是实际主线；CA/Runtime没有remote。
- 真正待并线已经明确：StockWiki C38@4532b0d包含名单request/read/history等尚未入master的功能；IQS C38@b851111提供配套消费者；Dashboard这端已有消费面。顺序和测试写入MC-SW→MC-IQS→MC-DASH，不再停留在“未来找机会合”。
- Dashboard原两个功能漏合及测试已在独立树验证后ff到main@0addea2：语言filter数组、reconcile配置、流式/缓冲读取测试。29项通过、非作者审查通过；5份tracked+1份新测试WIP前后SHA-256一致。其他writer于20:09迁移了一个测试路径，报告已按实时状态修正。20:21另一writer又将这6项与说明提交为2049356，当前Dashboard tracked clean；本轮验收止于0addea2，MC-DASH承接2049356继续验证。
- 删除71个pytest临时目录和6个明确残留文件，共20,734文件、约1.53GB。未删有效源码候选、真实/原工作SQLite库、原答、个人配置、历史验收证据或原有注册worktree；本轮自建测试工作树已正常回收。
- 本轮没有测试所有保留WIP、没有收费调用、没有生产库/名单修改。IQS依赖未齐的本地提交、Dashboard既有19项本地提交没有借本次审计一并发布；正常发布授权仍有效，按原MC发布步骤处理。


## 2026-11-11 架构规划与分域收口（历史快照）

以下保留规划节点的设计结论；本轮实际清理、测试和并线进展以上一节及Next Step为准。

**当前结论：模块化尚未完成，剩余不是继续补几个私有访问反例。** 本轮已对实际运行链做四路架构调查，确认版本分叉、冻结夹具冒名当前集成、历史交付门、宽对象和原UI双向源码加载等问题。现在先完成规划及独立审查，不继续零散实施。

唯一执行分解是[模块化有限收尾路线图](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/README.md)：9仓责任线，IQS总控与8个可独立交harness的owner/consumer包。每仓自己维护本包PWF，外仓不改IQS根计划；Dashboard沿其D00。已成熟模块允许验证后直接交付，不强制重构。

- 设计单位是能力域，既有opaque句柄/公开CLI保留；TDD证明公开替换、数据隔离、方向约束与保存恢复，不继续写静态Python解释器。
- 删除/移出默认功能验收的旧用例数、freeze/review pin、同义schema字节格式门；保留身份、原答完整性、幂等和真实新发送预算。
- 本轮只读调查，没有新产品测试、收费请求或生产写入。规划独审通过，发现的接口歧义已修正；9条源码实施线未在本轮启动。
- 完成定义为公开边界可独立测试、固定提交组合I1–I7通过并独审；然后关闭专项、回原F05/W11/G4及规模主线，不把新金融/扩容要求追加为架构门。

下方各日期段是阶段历史，不能覆盖本节、实际状态表和Next Step。旧ACCEPT只对当时已审范围有效。

## 2026-11-09 F05 与 E12 收尾

1. **2.8 与 F05 查询并线完成。** 原八份文件逐字节冻结，提交 `19b5478` 保留施工内容，合并 `3f085bc` 已推。IQS 接受 2.7/2.8，StockWiki 公开服务按实际声明 2.7。旧 README 不纳入本轮。
2. **F05 原生事实链和真实单题验收通过。** IQS `7446b5f`、StockQA `4c24789`、StockWiki `93b2592`。使用宁德时代真实身份和原有预算，在独立 StockWiki 库从零生成 owner 绑定。MiMo `mimo-v2.6-pro` 执行 `FACT_10`，一笔模型请求、一次原生搜索、一笔正式入库 ACK。公开 2.7 Explore 查到 19 条候选，分页、重开、导出、错筛选和错操作快照均验证。严格视图返回零条，候选事实未获 owner 资格。原工作库五份 SQLite 哈希不变。默认库未部署事实扫描和多公司覆盖。
3. **E12 IQS 任务接线与 Dashboard 浏览器验收通过。** IQS `8ea7c37`、`59c1dd5` 已推主线，Dashboard 已按获批清单发布119个提交/634个路径；后续单独验收的 `0dcf61f` 也已推送，远端 `origin/main` 当前核对为 `0dcf61f`。Dashboard 通过真实中微公司挂牌，提交精确执行包并打开原已付任务，点核对后成功且确认已交付一题。无新进程或模型请求。任务状态的断点查回、未知恢复同键重放、不可读条目隔离及页面重开已复核。首次新付费 E12 演练、Dashboard 公司级完整总评与 G4 单独记录。
4. **Dashboard M6 测试包验收并发布。** `0dcf61f` 相对 `efad14f` 仅新增18个测试/交接文件，无生产代码。后端61项+20子测试、QuickScan前端专项7项、TypeScript检查及合成浏览器E2E 3项通过。前端全量有75项通过、1项在并行未提交的能力缓存测试中失败（旧响应断言与当前并行能力改动不一致），该文件不在本提交内。提交非强推快进至既有 `origin/main`，`git ls-remote` 已核对精确 SHA。Dashboard 工作树其他并行改动未纳入发布。

后续沿用本次公共接口和原预算做正式部署及业务覆盖，优先复用已经验收的记录和入口。下方旧日期段保留历史证据。

## 2026-11-09 公开模块接口与回归测试（历史快照）

> 本节是截至 2026-11-09 的阶段记录，不代表当前状态。后续模块边界审查与动态导入测试已在 2026-11-10 更新；当前结论以本文件首节、最新状态表和 2026-11-10 模块边界审查记录为准。

- 本轮把依赖沿数据所有权拆开。StockWiki 负责身份、名单、查询、公司评估、准备与入库。StockQA 负责模型政策、已付工作、继续执行所需题库、答案保存与交付。IQS 负责业务编排、问题合成、工作台和时间视图。跨进程通过固定命令与版本化 JSON，原生共享引擎在 StockQA 进程内通过公开的输入投影和工作接口协作。
- 查询的公开方言接口已通过 309 项测试及 53 项子测试。StockWiki `c2c65c6` 已含查询、公司评估和原生扫描准备接口。StockQA `7eebaae` 和 IQS 主实现 `25dc299` 已推。独立复审关闭旧正式结果隐藏、错误 pin、交付回复绑定、缓存主体串用和未知任务接口版本回退等反例。原生准备已跑通 36 题双作用域登记、原题库复用和发行人补建作用域。共享引擎原生验收通过，覆盖保存封存、生产入口短证据、现代复用和旧十二题跨进程零重发恢复。
- 验收以正常入口能仅凭公开协议调用为准。工作台和查看器沿固定公开命令操作。StockQA 持有原生预算、租约、响应和保存权；共享任务只拿到已确认版本的操作投影。旧任务工厂保留兼容，主动声明未知版本时明确拒绝。执行拆分层测试，独立 agent 在大节点复查。外仓先合入所有者接口，再合入 IQS 消费者。真实事实行与业务 G4 分开验收。
- 2.8 原件与 F05 公开接口已并入 IQS `3f085bc`。真实单题正例和主线版本见本页首节。独立 Dashboard 消费者修复已在 `codex/iqs-public-reply-boundary-20261109` 推送，按其 D00 范围并线。并行候选和产品主线分别记录。
- IQS 架构测试列入现有 `fast` 分组，覆盖私有导入、直接成员访问、简单别名和实例引用，TIME 从包入口导入。分组清单覆盖现有 131 个测试文件。本轮 13 个边界与产品相关文件的最终隔离合跑 339 项通过，临时目录已清理。原生测试按受影响入口单独运行。
- Theme `master@3352b58` 与 Industry `main@7d49ca3` 已并线。研究消费者调用 StockWiki 公开 `--capture-root`，分页和回放绑定请求的快照，查询和导出各自使用原操作的快照。Theme 定向 76 项通过，Industry 全套 186 项及 5 项子测试通过，独立复审通过。Industry 已推送，Theme 仓无远端。
- 真实 StockWiki 查询现已与 IQS 公开事实接口互通。2.8 保留在 IQS 本地消费者契约，StockWiki 暂未部署对应路由。

## 2026-11-09 并线前核实与收敛决策

本节记录 F05 和 E12 并线前核查。当前状态见首节和实际状态总表。

- **已修复一个遗留的答案信任缺陷。** 旧 query v2 测试曾允许模型在答案内容中自称 `independently_checked`，因为兼容 schema 接受新增字段，而语义校验没有拒绝该信任元数据。现从答案校验入口递归拒绝 `check_level` 和 `check_level_receipt_id`，并新增伪造等级/回执反例。IQS master 提交 `3d2bf44` 已推送；`tests/test_query_contract_v2.py` 与 `tests/test_standard_answers.py` 合跑 **106 passed、8 subtests passed**。独立复核 ACCEPT。
- **F05 候选有实质进展，但产品仍未闭环。** IQS 隔离候选 `codex/f05-query-paged-response-01` 提交 `8b7d80f`、`1df3bdd`、`16c7b1a` 已推送，尚未并入 canonical IQS（根目录有重叠的 2.8 WIP）；跨仓回归已改由 StockWiki 公共 CLI 承担。StockWiki owner 候选已于本轮快进并入 canonical `master@3799b43`；StockWiki 没有配置 remote，不能推送远端。IQS facts/query consumer 定向 **74 passed**；StockWiki 候选较广测试组曾 **92 passed**，合并后在 canonical 主线重跑六个 F05/路由测试文件 **45 passed、2 skipped**，包括最终 manifest 完整性断言；ruff 检查与独立审查通过。真实 owner 查询仍为 `coverage_gap / no_bound_fact_observations`，没有真实事实正例 golden；不能声称 F05 已完成生产接线。
- **TH/IN 状态纠正。** 两个消费者已分别进入 canonical 源仓：Theme `master` `e35ab39`、Industry `main` `169c200`；两仓本次只读状态均为 tracked clean。之前计划中“canonical 源仓整合未完成”的说法已过时。仍缺真实 owner/W11 组合后的技能入口 E2E；这不等于其代码仍只在离线 Lab。
- **当时的解耦结论：尚未全项目完成。** 这是 2026-11-09 的判断；其后新增的全项目模块边界盘点、AST 回归覆盖及独立复核见 2026-11-10 记录。不得把此段落当作当前结论。
- **没有发现需要恢复的重复权限门。** 保留身份/作用域、答案来源、预算原子预留、幂等/未知发送防重、并发锁与 owner ACK 等直接保护数据正确或防止重复付费的规则；不新增逐题许可证、独立审批回执、第二派发权限或每个小改动的审查关卡。当前主要拖点是 owner 没有可用事实行、IQS consumer 候选尚未并线、根工作树存在与 F05 文件重叠的并行 2.8 WIP。

本轮历史任务（2026-11-02）：[D1–D7 解耦整改](docs/implementation/reviews/DECOUPLING-2026-11-02/remediation.md)已通过定向测试和独立对抗审查。公共结果接受合法扩展，慢命令与读取隔离，旧任务选择原发布资源和原请求规则，UI保留未保存草稿，执行和存储投影由各组件负责。此前的实际业务验收范围以原记录为准。

执行状态：StockQA `01f20d6` 已推，GitHub CI 41532137887 已完成且成功，本地默认检查306项通过。上一节点的文档构建和发布通过证据见[CI根修](docs/implementation/reviews/CI-ROOT-CAUSE-2026-11-02/report.md)。

**2026-11-06 主线更新：** G3 合成批次接续工装已独立审查并接受（31 passed）；它只证明测试工装可用，真实200家公司试点/G3仍未完成。F05 IQS 消费端代码现已合入本仓 `master`，提交 `da34654`；新增 facts 查询契约/公开CLI、2.7 wire 能力声明及测试。F05 定向82 passed；加入相邻 exchange/query 回归共97 passed、7子测试通过。测试使用合成内容与冻结 owner 候选代码，不访问生产库或收费API。F05 仍为 partial：当前产品尚未接入实际 StockWiki owner runtime，也未完成真实 owner golden 与当前公开 CLI 互操作。旧全套离线计数仍未解决，不据此声称全套通过。

**2026-11-07 主线消费者施工包验收：** 三包已交付并由总控查收；三份正式回执均通过 IQS `parallel_handoff_cli.py --verify-references`。F05 owner Lab 实现提交 `6449917c`，独立复审通过，定向 82、受影响回归 226、静态检查、日常检查337及公开 CLI 隔离 E2E 9 步通过；交接仍 `partial`，真实 owner golden 和 IQS consumer public CLI 正反互操作未完成。TH-IMPL-02 实现提交 `54773536`，四项复审备注均已根修，默认 Windows CP936 环境54项通过，最终独立增量审查通过；仅为离线消费者实现。IN-IMPL-02 实现提交 `ba54e00f`，161项测试与独立审查通过；`0ab50e9` 仅更新交接元数据。IQS 新包登记与防回归测试13项通过。包级代码交付不等于 canonical 源仓合并、真实 owner 集成、G3 或 G4 产品验收。详细状态、目录清理及剩余事项见[施工包索引](docs/implementation/parallel-lanes/packages/2026-11-06-mainline-consumer-wave/README.md)与[进度记录](progress.md)。

**2026-11-07 OWNERPKG-INVEST-QUICK-SCAN-01 原分支交接（当时未并线）：** Dashboard发件（G-m8-IQS-01…05+COMMON-01/02/03）已交付于独立worktree分支 `codex/iqs-job-facade-01`（基线 `fb0a254`，worktree `../iqs-job-facade-wt01`，未push）。§8-1独立重审两轮：第一轮0 P1+2 P2+4 P3，修复后复测 **6/6 RESOLVED、0 OPEN P1/P2/P3**（记录在分支 `planning/iqs-job-facade-01/review-retest.md`）。定向40项通过；引擎/网关9文件零diff，既有文件仅 `dashboard_service.py` 纯新增路由。真实formal付费演练按红线§3-1未执行（NOT_RUN NR-1，待操作者确认预算边界/E12一并执行）。**按§7本分支不并入主线**，走§8-3-2交接：见下方并线交接任务。Dashboard侧消费候选commit见 `planning/iqs-job-facade-01/handoff.json`（在分支上）。

**E12 并线交接已完成。** 原交付 `23d20b8` 的产品代码经 `d401903`、`9caccb4` 对齐并复审，主线为 `8ea7c37`、`59c1dd5`。Dashboard 实际提交和接续使用原已付任务，首次新付费演练仍单列。

## 当前结论

**已到“小范围可用、规模化与研究联动未完”的阶段。** 原8766工作台能够维护名单、组合题库、真实扫描、入库、查看与比较结果并恢复历史任务；不是还没接通模型或数据库。原工作区明确为`isolated_research`，不是全池正式投产。

截至2026-11-04，B03公司结果读取代码已合入investment-dashboard main和IQS master；只读UI候选也已合入其UI仓master。代码链合入不代表原8766已重载或真实owner扫描已完成。本文件是唯一当前状态与执行顺序；[progress.md](progress.md)只记阶段证据，[findings.md](findings.md)只记结论/风险，[交接](docs/implementation/handoff-for-new-agent.md)只说明如何接手。原数千行记录已[原字节归档](docs/implementation/archive/pwf-through-2026-10-31/README.md)。历史日期报告和施工卡是当时的范围/证据，不能覆盖本表；也不能因本表更新而改签旧验收。

## 2026-11-11 实际版本校正（历史快照）

- IQS调查HEAD为`fbe5b39`，工作树要求QA≥1.7；StockQA canonical HEAD`4c24789`缺facade，磁盘1.5，临时候选1.8。不是仅待推送，而是需归拢两个实现。
- Company Agent`793bfbc`已提交API2.3；Runtime`5839ef4`的API1.4仍在候选。Runtime原36项局部通过/独审不等于当前owner组合通过。
- Runtime当前tests中旧218/219计数和历史pin不一致，现决定将这些历史检查移出默认产品验收，**不再刷新旧回执求绿**。冻结集成保留为legacy，新增真正当前源码组合。
- StockWiki已到`12c441e`；Dashboard调查时到`b707473`，本轮小修复已快进`0addea2`，另一writer后续提交`2049356`为当前HEAD；原8766仓是`iqs-question-bank-ui-lab@47d5354`；Theme`3352b58`有WIP，Industry`7d49ca3`。本轮没有验证远端或部署。
- 完整来源、确认问题与限度见[实际架构调查](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/architecture-audit.md)。

## 目标和不可变边界

为用户认可的公司池建立持续更新的评分与事实画像、可解释筛选、历史/模型比较、产业链检索和两个深研技能联动，并最终完成配套部署。约2000家是原长期目标容量，尚未完成，不能自主生成名单或假报覆盖。当前认可池215个实体不是2000家，也不是216个挂牌候选。

- 快扫只存结构化问答、时间/模型/版本/来源与必要执行记录；不下载保存公司财报、公告或网页全文。
- IQS管题库/路由/薄接线；StockQA管模型搜索、任务、费用与恢复；StockWiki管身份/名单/观察/ACK/查询。复用company-wiki能力，不另造客户端或数据库权威。
- 用户已有必要跨仓修复、独审、正常提交推送授权；不再逐文件重复问。每仓同一时间只允许一个writer，不覆盖其他进程内容。
- 准确性优先；未知不补分，低分不触发择高重问。软件通过、真实ACK、金融内容可信、缓存fresh及规模资格分别判断。

## 实际状态总表

|链条|当前状态|证据/限制|
|---|---|---|
|题库与组合|已实现并接UI|48评分模块/222题；另61信息题。所有公司基础36题=核心24+杜邦7+五力5，数量派生，非硬编码24上限|
|身份/名单/比较/UI|原UI已接|215实体；手动增删/恢复、TXT/CSV审阅、模型/时间对比已接。并非全池有答案|
|Dashboard 公司结果与任务|跨仓代码在各自主线|Dashboard `b03e14b` 已发布至 `origin/main`。固定 Chromium/HTTP 验证公司结果、提交响应丢失后查回原命令以及一次提交|
|原部署|已启动并实测|`http://127.0.0.1:8766/` 的题库、名单、历史结果与任务可读，doctor 检查通过。原部署仍为 `isolated_research`|
|远端持续集成|按仓记录固定提交和远端|本轮以实际隔离联测为证据。远端运行状态与 Git ref 核对各自记录|
|模块解耦|I1–I7 固定来源组合、TDD 边界与独立审查已完成；双资源根提议经复核撤回|固定来源与运行证据见[组合验证报告](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/fixed-combination-2026-11-14.md)；路径归属裁定见本节及[契约](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/contracts-and-tdd.md)|
|共享引擎实际入口|已接原UI，真实单题恢复/入库/复用已验|gen6已付恢复/ACK及普通cached1保留；本轮gen7另已零API保存/ACK，新旧观察并存；默认配置保持。未证明共享全公司36题/规模/金融全对；显式1.6顺位/原已付窗口隔离E2E已验；普通配置仍原1.1|
|三市场真实工程闭环|已验收|微软/宁德时代/腾讯各36有效槽，共108；105原成功+3真实替代，原失败保留|
|入库与历史恢复|已验收|原ACK、同配置冷重启108槽元数据一致、0新增HTTP；不等于TTL命中|
|真实过期刷新|已验收|A/B两次单题刷新均原ACK；信息日旧，按原24h规则仍不fresh|
|有效期内真实模型最近扫描复用|本机单题正例已完成|CATL DUPONT_02原UI再次准备命中同一观察；无执行包、0新HTTP/费用，原扫描时间与资料日保持；不授予事实最新或金融正确资格|
|TIME/RESULT|已接原服务只读视图|10/30验收样本为112条clock-only/1旧release未绑定；只读时点解释保留，不再建设独立核查凭证签发/续期链|
|ANSWER-AUDIT-30|审计范围签收|51源全尝试，35可读/16不可读；63外部命题22支持/25部分/16不可评，不宣称评分金融全对|
|IMPORT-PERF-30|研究范围签收，未启用|68不同测试、24合成测量；36包候选更慢，不作为基线发布阻塞|
|评分校准/G2|受限范围已签|G2 r2 `verified_for_local_gate_scope`；原60家+20重复配方未全完成，实际为获准6家缩样，不能称60家校准完毕|
|200家可靠性/L03/G3|未完成|G3合成批次接续工装已验收（31 passed/0 failed/0 skipped），仅属软件支撑；不替代200家真实试点、真实 owner ACK 或正式G3|
|事实数据/关系查询/F05|真实单题的原生 ACK、查询与导出通过|宁德时代 `FACT_10` 的 19 条为待核候选。严格模式无已验证命中。仍需验证不同主题及扩大真实覆盖|
|定向补扫/W11|公开 owner 准备与原 StockQA 单题登记隔离复验|选择题只登记一条，保留完整 36 题；越界和范围回归 4 项通过。还需当前实际研究场景的多主体定向证据|
|主题/行业消费者|两套公开入口已读取真实单题|Theme 恢复分页并导出 19 条候选，Industry 读完 4 页、导出并生成报告。两主题的严格正反例及 G4 留待补足|
|全池与完整配套/G4—G6|未完成|2000覆盖、事实/两消费、配套安装/升级回退不能由本机启动成功代签|

证据总入口：[本次对账](docs/implementation/reviews/PWF-RECONCILIATION-2026-10-31/report.md)、[三市场恢复](docs/implementation/reviews/UI-INTEGRATION-30-2026-10-30/native-three-market-recovery/cold-independent-final-review.json)、[真实TTL](docs/implementation/reviews/UI-INTEGRATION-30-2026-10-30/native-ttl-and-coverage/README.md)、[四包收口](docs/implementation/reviews/SUPPORT-CLOSE-2026-10-31/report.md)、[原TIME/RESULT接线](docs/implementation/reviews/TIME-RESULT-WIRING-2026-10-31/report.md)。

## Next Step

**下一主线节点是 F05/W11/G4 的真实覆盖。** 使用已有公开查询、导出及两个研究入口，补足两个主题的严格正反例、来源验证和多主体定向补扫。中微 E07 由原交付方应用已确认的 IQS_22 决议，完成末题后经 StockWiki 正式登记，再做 Dashboard 真实读取。批量可靠性沿已认可的池与现行预算推进。

## 2026-11-14 Dashboard owner 改进项接入 PWF 与分仓实施

### 输入与口径

- IQS 输入：[investment-dashboard/handoffs/owner-requests/invest-quick-scan/IMPROVEMENTS.md](C:/Users/郑曾波/Projects/investment-dashboard/handoffs/owner-requests/invest-quick-scan/IMPROVEMENTS.md)。
- StockWiki 输入：[investment-dashboard/handoffs/owner-requests/stockwiki/IMPROVEMENTS.md](C:/Users/郑曾波/Projects/investment-dashboard/handoffs/owner-requests/stockwiki/IMPROVEMENTS.md)。两份文件日期为 2026-11-09，基于当时快照；本计划以本轮源码、测试和最新进展复核结果为准，不照搬旧阻塞标签。
- IQS 与 StockWiki 各自保留实现、测试和仓内 PWF；本文件由 IQS 总控维护跨仓状态。并行线按 owner/目录拆开，禁止多 agent 改同一文件。保留所有现有用户改动、历史资料、生产数据与名单。

### 当前复核状态

| 来源项 | 当前判定 | 实施边界 |
|---|---|---|
| SW-1 / IQS-1：36 题 owner manifest / company result | **V2 生产、发布及消费代码通过跨仓验证。** 真实中微 35/36，IQS_22 owner 预览和确认已有。完整观察和正式注册仍待原交付方。 | 各尺度和角色保留原 package、release 和 question hash。Dashboard `0.1.3-d` 透传尺度列表、逐题引用与空总分，既有 V1 读取兼容。运行历史见 [STATUS.md](docs/implementation/parallel-lanes/packages/2026-11-15-iqs-manifest-delivery-01/STATUS.md)。 |
| SW-2：旧 universe 写路径越过 schema-7 membership request authority | **代码根修与独立复审已关闭**。Store直写绕行、schema6→7迁移竞态和自动准入未来版本边界已修；第三轮复审 ACCEPT。 | Store/Universe/Candidates/Maintenance/Backup **75 passed**、static通过；新增六例 **6 passed**。手工schema7写必须有request receipt；自动准入是独立 authority，schema6/7均保留原子策略路径，schema5/future8拒绝且零写；版本检查与写入同在`BEGIN IMMEDIATE`。提权隔离跑唯一2000实体UI分页E2E后 **1 passed/27.73s**、17条loopback请求；普通沙箱启动Playwright driver会卡住，提权正常运行。 |
| SW-3：药明、阿里、MDB 的 research 数据 | **StockWiki 已交付研究记录。** 药明 5 条 formal 中 3 条具 CWP 来源引用，阿里巴巴 1 条、MongoDB 2 条仍缺可用绑定。 | 以 StockWiki `docs/handoff/SW-RESEARCH-PRODUCTION-01/summary.md` 为准。Dashboard 使用有效 CWP owner 根后复验药明，阿里和 MongoDB 的发行人/原文引用由对应 owner 接续。 |
| SW-4：StockWiki owner 读面 checkout 可移植性 | **未复现代码缺陷**：当前 query CLI 显式接收 `--root`，测试夹具使用 `tmp_path`；旧报告中的固定路径符号不存在。 | `query-v2`测试因C06运行时环境条件跳过；本轮以源码/夹具检查为证，不记该测试通过。 |
| SW-5：名单幂等请求 reason | 旧清单已报告完成。 | 只核现行测试/实现是否仍满足，不重复实现。 |
| IQS-2：药明、阿里、MDB bundle 准备与登记 | **软件流程已存在；具体主体实际登记状态仍未证实**。当前本机有 62 个 bundle，但从可见文本查不到目标公司只表示 ID 不透明，不足以证明未登记。 | 查 identity owner 的只读主体映射/登记状态；真实准备与登记另按原流程执行，不把目标公司硬编码到产品；隔离软件测试不改用户配置、名单或正式 bundle。 |
| IQS-3：多 bundle 显式选择 | **IQS侧显式选择已验证**：`explicit_scope.bundle_id` 进入 owner job facade，registration 与实际 start 沿同一bundle绑定，缺省多包仍返回`bundle_selection_required`。曾列出的Dashboard恢复缺陷已由Dashboard `b03e14bb` 修复：当前服务先走公开 `CommandLookupPort` 精确查命令，只有 `command_unknown` 才回退 owner job 查询。新增服务层重叠ID回归已通过。 | 不增加bundle字段或新门。保留现有不得重提交、原command链接与命令优先查找语义。 |
| IQS-4：真实付费 formal 成本样本 | **仍属真实运行验收**，不能由离线测试代替。 | 代码代理不得派发模型请求；待确认原配置已有授权额度/预算余额后再由总控沿现有 UI/runner 验收，不另建许可系统。 |
| IQS-5：历史基线测试失败归属 | **已收口为测试可移植性修复**：显式 UTF-8 读取固定 JSON 后，相关 Dashboard execution/recovery 组合169 passed、1 skipped；无产品代码改变。 | 保留测试修复与组合结果；M8 ID 查找是另一项历史问题，现由Dashboard公开命令查询路径修复，服务层回归已通过。 |

### Dashboard M8 command/job ID 恢复复核

- 旧记录依据 Dashboard `3e401cf`，现已被当前主线覆盖。当前 Dashboard `main@50602dee7c6fbecaa744004a4184bdc6bc7b2765` 包含 `63f6820` 与 `b03e14bb`：真实 `getJob` 服务路径先通过公开 `CommandLookupPort.get_command_status()` 查精确命令，仅在 `command_unknown` 后才按 owner job ID 回退。command ID 即使外形类似 `run-<32hex>`，也不误走 owner-job 查询；公开合同仍保留 opaque string，不添加前缀门禁。
- 在 Dashboard `tests/unit/m8-jobs/test_m8_jobs_ops.py` 添加服务层回归：真实 `create_service().execute("getJob")` 通过带调用记录的 public fake，验证重叠形状 command id 精确返回且没有 owner-job 探测，并验证 command unknown 时 owner-job fallback 仍工作。独立审查 ACCEPT。
- 当前目标组合 **34 passed**：M8 ops unit、IQS M8 adapter integration、原命令丢答后的真实 Dashboard browser recovery；只出现既有 websockets 弃用提示。测试使用隔离系统 TEMP 根并在结束后清理；无 API、数据库或名单写入。该增量是 service-level 边界回归补强，不改 Dashboard 生产逻辑。测试提交 `50602dee7c6fbecaa744004a4184bdc6bc7b2765` 已推至 Dashboard 既有 `origin/main`，远端同SHA核对通过。

### SW-2 第二轮 store-boundary 根修范围

- 独立复审发现的 `save_member()` 绕行及迁移竞态已修：schema读取与member/history写入在同一 `BEGIN IMMEDIATE`；schema7无正式request receipt不能写入。
- 单独的自动纳入权由 `quick_scan_maintenance.apply_auto()` 执行：按已保存策略、已核实主体和资格规则判定，在一笔事务中写member/history与`scan_intent`。它是独立、可审计的自动authority，不是手工request；事务守卫支持历史schema6与当前schema7，schema5/future8拒绝且不写，schema6/7意图失败回滚。
- store 守卫会影响 6 个既有 C06/owner 测试文件的 9 个直接 `save_member` fixtures。总控已把这些仅测试侧调用点纳入最小范围：schema 7 fixtures 改用现有 request authority；专门验证 schema 6 旧 API 的用例使用真实 schema 6 数据库。自动审批曾因旧范围说明拒绝第一轮尝试；总控已明确扩展并要求若再次被拒则停止，不换工具绕过。

### Company assessment v2 公开 wire 对齐

- **提交状态：** IQS本轮producer/PWF提交`a8df5b99a600cc698a100d4d8bbe7ae15178615d`已推送并核对`origin/master`同SHA；StockWiki 23个精确文件已提交本地`0450506fc94adbfecd33001c244221a42ba0a00d`，该仓当前未配置任何remote，未创建新remote或擅自换目标。StockWiki剩余untracked仅是用户研究DB、Dashboard onboarding/research-binding、logs和runs/c16b，均保留未暂存。
- IQS V2 producer、StockWiki company-result owner及SW-2 membership均已通过独立复审。当前新package/pointer为`pkg_07dc0d62fd89a008c474ffae0cb9be5ad7411f67333e81f1a12751cb4693a703` / metric contract `1.1.0`；旧`1.0.0` package与release lock未改变。新producer测试13 passed；与`test_question_manifest.py`合跑16 passed、2 subtests；`test_question_sets.py`正常权限隔离复跑70 passed、174 subtests。StockWiki company-result owner文件107 passed；以IQS active package实际生成53题并在临时owner workspace publish/readback通过。`comparison_role`递归断言只允许其出现在`lineage_provenance.question_mappings`。SW-2目标组合75 passed、static通过、最终独立ACCEPT。尚未闭合的真实数据/运行项为SW-3覆盖复核、IQS-2实际bundle登记证明及IQS-4付费成本样本；Dashboard M8重叠ID恢复已由后续Dashboard提交修复，并通过服务层回归，见本节后续记录。
- V2 manifest（owner 请求的 `request.manifest`）：`{protocol:"stockwiki.company_assessment/2", schema_version:"2.0.0", entity_id, source_release, source_release_sha256, lineage_provenance, lineage_provenance_sha256, lineage_groups}`。观察 refs 按 owner 请求的 observations 字段单独绑定。现有 v1 保持原 schema、行为和记录不变。
- `source_release` 是原 frozen manifest 完整对象及可复算哈希，保留真实 `module_package_id/module_release_id`、catalog、所有问题定义与哈希。SHA 使用 StockWiki `canonical_sha256`：UTF-8、`ensure_ascii=False`、排序键、分隔符 `(',', ':')`、`allow_nan=False`。
- 重要：IQS 原 projection 的 score `source_release.questions` 不含 `comparison_role`；不能因 V2 需要角色校验而把该字段回写/强制要求于原 release。role 只存在于 provenance，StockWiki 必须依据冻结 metric contract/schema 版本和 role 语义校验；只把 question ID、release 中实际存在的 rubric/construct/response/hash 字段与 provenance 逐题比对。跨仓 golden 必须由 IQS 真实 producer projection 形状生成，不用手工补 role 的合成 source。
- 角色映射不写回/增补 `source_release`。V2 `lineage_provenance` 绑定 source module/release IDs、metric contract version/schema hash、`source_release_sha256`，并按 qid 排序逐题携带冻结的 `metric_contract`、`comparison_role/construct_id/rubric_version/response_kind` 和 definition/semantic hashes；另对 provenance 本身计算 canonical hash。StockWiki 核实字段映射、问题覆盖及原 release/hash 一致；它不声称独自重跑 IQS archive composer。producer不得改写任何历史 frozen release；旧产物缺可信映射依据时不能推断新 role。
- lineage 分组键是 `(rubric_version, aggregation_role)`。每组 `lineage_group_id` 固定为 `lg_` + `canonical_sha256({source_release_sha256,rubric_version,aggregation_role,question_ids:sorted(ids)})[:20]`。分组必须无遗漏、无重复覆盖 source questions；组内 rubric 与 aggregation role 各自一致。
- 每条 observation ref 至少含 `observation_id,payload_sha256,question_id,source_release_sha256,lineage_group_id,question_definition_sha256,question_semantic_sha256`，owner 核实精确绑定。`construct_id=null` 仅允许 `diagnostic_only`、`information_only`、`context_only`；三者均不得进入任何评分聚合，其他评分角色必须有非空构念。metric contract 1.0.0 的正式 role 为 quality/growth/valuation core 与 diagnostic_only；1.1.0 只新增 context_only。`information_only` 不是 metric schema role，只能从 fact 且 source metric_contract/comparison_role/construct_id 均为空（原题定义可省略这些键）的事实题派生；provenance 中显式记录 null，不改写 source_release。1.0.0 历史 `context + quality_core + null` 包仍按旧规则读取，但不得在 V2 声称为新语义；未知未来版本也不自动获得新能力。任何组间/公司总分不计算，`aggregate_score=null`。
- `comparison_role` 仅存在于 provenance，合法值为 `core|context|diagnostic`（fact为null）；score metric dimensions按冻结版本校验：1.0.0为 `quality|growth|valuation|recovery_watch|dupont|porter|fact`，1.1.0新增 `diagnostic`。core只允许 quality→quality_core、growth→growth_core、valuation→valuation_core，且构念非空；context只允许 quality/growth/valuation维度，且仅1.1.0映射为context_only；diagnostic只允许相应版本 schema 定义的 recovery_watch/dupont/porter/fact/diagnostic 诊断维度，映射diagnostic_only且critical_risk=false。fact response本身无metric_contract和dimension，按定义派生information_only。owner必须验证这些映射关系，而不只检查role枚举合法。
- 同一 historical mixed run 不能只改导出包 ID/版本；生产者必须用原 immutable source release 和实际 observation refs。producer可以诚实表示部分观察，但 StockWiki 注册的正式 company assessment 仍须覆盖完整 release 题目集；不完整 observations 明确拒绝为 `manifest_incomplete`，不伪装成完整结果。完整结构不代表每题都有有效分数：Dashboard来源报告的owner workspace是1/36条观察（IQS_12待审），另一个历史扫描artifact有2个scored；二者均是数据缺口，代码不补造。

### 并行实施包与完成标准

1. **StockWiki membership owner**：SW-2 根因与回归；复核 SW-4/SW-5；为 SW-1/SW-3 留下状态。独占 StockWiki universe/store代码和相关测试，不触碰任何业务库/名单。
2. **StockWiki result owner**：增加兼容的 `company_assessment/2` lineage groups；v1只读/写契约保持，组间不可聚合。独占 company assessment owner files/tests，与 membership owner 写入文件完全分离。
3. **IQS question/result owner**：按StockWiki v2公开合同实现 IQS-1 producer 输出和专属测试；修复新冻结题库中 `comparison_role=context` 被错误映射到核心角色的根因，新增版本化 `context_only` metric role，并验证source release/答案绑定。旧冻结 package/release 保持原样，不回写历史。
4. **IQS execution owner**：核实 IQS-2/IQS-3 的通用 bundle 准备、选择和公开接线；复核 IQS-4/IQS-5 但不触发付费扫描。与 question/result owner 使用分离模块目录和测试文件。

各 agent 先对照本计划与当前 HEAD/工作树，目标文件若已有并行修改则只读报告冲突、不得覆盖。四条实现线已分别启动：StockWiki membership owner、StockWiki result owner、IQS question/result owner、IQS execution owner。每条线以针对性隔离测试证明 RED→GREEN，报告精确改动文件和命令；总控最后复核跨仓合同、状态证据与 PWF，再进行一次独立整体验收。没有证据的范围保持 OPEN。完成本轮后恢复主线 F05/W11/G4，不扩出新任务线。

### 模块化与松耦合的完成定义（由本轮域级TDD路线收敛）

1. 对每个参与正常产品运行的组件写明唯一 owner、公开入口/DTO/schema 版本、允许依赖方向，以及测试/实验工具的边界；不把普通 helper 文件伪装成独立产品模块，也不将运行数据目录当代码层。
2. 产品消费者不从另一个组件的私有实现路径导入类/函数，不窥探其文件布局或数据库；需要已有 owner 行为时，通过其公开 facade/CLI/JSON protocol 执行。Owner 可在自己的边界内调用私有实现。
3. 关键边界有一组常用、快速的反例测试：跨 owner 私有导入/访问、动态导入绕行、owner 数据文件直读必须被拒；正常公开调用和旧协议兼容必须通过。将测试注册到现有 fast/默认分组，不新增人工审批或逐 helper 检查。
4. 只重构已核实的产品路径；每个受影响仓先确认 HEAD/写树，保持并行 writer 和数据库/实验材料不动。运行相关单元/合同测试，再跑一次隔离集成链。
5. 由不同 agent 对照最终 diff、模块清单、违规扫描和测试结果独立审查；所有 P1/P2 与相邻路径遗漏修完并复测后才把该工作标为完成。未审到或因外部 writer/缺索引无法核实的仓，必须明确列出，不能改称“全项目通过”。

### 2026-11-10/11 局部验证历史（不是本轮整体完成状态）

|完成项|证据|结论|
|---|---|---|
|Owner、公开接口、版本与允许依赖方向|[模块边界与接口表](docs/architecture/module-boundaries.md)|边界设计已覆盖活跃产品组件；IQS 候选已本地提交 `bb20529`；Company Agent facade 在本地 owner HEAD `793bfbc`；StockQA/Runtime facade 尚未进入可引用 owner HEAD|
|私有导入、私有成员、动态导入绕行与 owner 数据直读负例|IQS/StockQA/StockWiki/Runtime/Dashboard/Theme/Industry 边界测试；TDD 先红后绿|登记范围内扫描器通过；Runtime 最新 namespace 反例整改 36 passed，独立审查 ACCEPT；canonical 跨仓集成仍待固定 owner commit 后复核|
|干净检出和跨仓公开 API 集成|待 owner facade 进入 canonical HEAD 后执行|IQS 扩大离线回归 454 passed + 244 subtests；三 owner 候选另有 StockQA 61、Company Agent 11、Runtime 38 项通过及版本/API 导入 smoke，但都读取未提交工作树，不能作为已发布接线证据|
|最终测试入口与独立审查|IQS/StockQA 候选实现、跨仓候选和 Runtime 最新边界整改均有 ACCEPT；最终 clean-checkout 集成尚未审|IQS 候选本地提交为 `bb20529`；不得标记整体完成，直到 StockQA/Runtime facade 有可引用提交、Company Agent 发布状态确认、固定版本的干净隔离集成通过且最终独立审查无未解 P1/P2|

**2026-11-10 独立复审跟进：** owner API 下限已提高到当前候选 facade 版本 StockQA 1.5.0 / Company Agent 2.3.0 / Agent Runtime 1.4.0；低一个 minor 的拒绝和高版本兼容均进入回归。StockQA 配置入口已移除对 `task.py`、`port.py` 私有文件名的依赖；证据、扫描、checkpoint loader 统一经版本化 Company Agent facade，缺失/错误版本/缺失操作/错误来源均有稳定反例。IQS 共享引擎/语义/finalizer/scan guard/边界组 177 passed；新增 owner-task facade 合成正反例 2 passed 并登记至 integration suite。额外回归：semantic replay 6 passed、标准答案 41 passed/8 subtests、题目提示 8 passed/8 subtests、test suite manifest 14 passed；StockQA 配置/恢复 37 passed、模块边界24 passed（合计61），模块/路由/题库组合组214 passed+236 subtests。独立审查对候选代码和补充合同测试 ACCEPT；本段之后的 owner facade 候选测试与跨仓 smoke 见 `progress.md` 最新记录。clean checkout 跨仓集成仍 OPEN。

**2026-11-10 owner facade 候选联测：** IQS 模块化候选已本地提交 `bb20529`（尚未推送，因 owner 端尚无固定提交）。重新读取到 StockQA `master@4c24789`、Company Agent `master@d0280f5`、Runtime `codex/agent-run-02@5839ef4` 的公开 facade 候选；三仓工作树仍有并行改动，facade 未入 HEAD。隔离临时目录测试通过：StockQA 61、Company Agent 11、Runtime 38；跨仓只读 smoke 解析版本 `1.5.0/2.3.0/1.4.0` 并解析所需公开操作。它证明当前候选组合可以互相导入，不证明 canonical 提交、部署环境或生产数据链已闭环。独立跨仓 reviewer 已完成复核，候选接口与测试可接受、无 P1/P2；整体仍待固定 owner commit 和 clean checkout 合同集成，之后才考虑推送可用组合。

**IQS 扩大离线回归：** 共享引擎/模块边界/答案语义/模块路由与题库 19 个测试文件在全新临时工作目录合跑 **454 passed、244 subtests passed**。单项隔离 StockQA 合同测试曾暴露临时 cwd 下缺 `logs/` 目录；测试夹具现于临时目录预建日志目录，单项重跑通过并由该整组再次覆盖。临时文件随测试清理；未访问网络/模型/API 或生产数据库。

### 跨仓协作与测试设计

跨仓并行保持单仓单写入者。各仓 PWF 管理本地实现与测试，根 IQS PWF 管理依赖版本和集成状态。F05 和 E12 的重叠修改已对齐并合入 IQS，后续按公开接口划分。

解耦按测试金字塔落地：仓内单元测试验证实现；公共 schema/capability 合同测试验证兼容与失败语义；跨仓集成只运行公开 CLI/协议和隔离临时目录；原 UI/真实 owner E2E 只在关键里程碑做少量正反例。新增架构测试应先明确每个仓的公开 facade 与私有目录，然后静态检查越界 import、`module._private()`、动态属性访问和直接跨仓 DB/import；不把“所有私有函数都在运行时抛错”做成产品机制，也不把全仓 AST 全禁用当新增门禁。

- **11/02 gen7新增终态：** 原`run-5a03133643e34e60b69d6b9b311b46c0`/work`WORK_ef7cfb7bd41740ab95e2d31af6c78548`已保存CP并delivered；ACK `ack_fd86eacd8b792b505a582f13`，原score8/MiMo Pro/11月1日响应时间不变。最后一次原UI恢复exit0、交付job completed，非重新提问；原响应及普通配置hash相同，账本无新增费用。
- 原UI任务`run-73ab08b815574449a6337c806a9bb2cc`的同一generation6已恢复并入库；原attempt、响应hash、时间、正文及score7保持。交付job`deliveryjob_275e156668c52d138ea84887f11626c8`在08:28:19Z取得原ACK，1/1 scope，不能重问这笔请求。
- 普通policy11/1.1、successful_scan/24h及prepare原字节设置已恢复；pack2、thinking=true、max32768，shared配置和comparison refs撤回。保留全部60个登记包及所有旧答（59为旧快照）。08:35:49Z原UI同实体/合并主体/截止日/模型再预览IQS_11，cached1、执行包0、0API、原owner未变化；复用同一`obs_37dc46500bdffc1cb28152df715fe576290af3cb8c6ca84db10f9036deed3188`，资料日10/29与原成功搜索时间07:33:28.670089Z不变。
- **短证据验证的准确边界：** 原软件E2E的新unknown-published短证据确实进入SDK实际HTTP载荷并通过intent/CP/封包/复用，仅vendor wire脚本化、0收费。gen6当时两条原数被过滤，旧板仍empty、provided_context_sources仍空，不能追认；后来的真实gen7已实送短证据且完成保存/ACK，两代不能混称。本节点不声明金融内容全部正确。
- 相关验证：IQS语义/引擎50P；QA入口15P；Lab四模块41P；seal11P；原252P/1F中的旧held_preview失败已修并定向通过（结果有重叠，不相加）。唯一完整owner/SDK短证据E2E最终1P/701.62秒，先前498.94秒失败和修复保留。自有临时环境已清理，未跑小时全套或新增凭证。
- 集中非作者审查已亲读原账本、CP、响应、ACK与旧/新证据板并通过工程范围；不授金融准确性。之前未定位的旧AppContainer临时目录没有擅删，本轮重新运行的隔离Lab/QA/E2E根均确认已清理。

本节点细节与历史已知金融错误见[原报告](docs/implementation/reviews/CASHFLOW-CORRECTION-2026-11-01/report.md)及[progress](progress.md)。不再按下方历史暂停、旧generation5或尚未真实启动的说法重新派发。

## 本轮继续减负

- 删除已不参与授权的ExecutionGateway预览票据及内存注册表；兼容返回preview_id=null。只读任务检查不再要求新扫描才用的题包、模型或授权文件，仍核原查询实体/账本；真正派发和恢复保护不放宽。
- 取消未上线的Q15和逐POST跨仓permit→consume→dispatch_commit、组件资格审批/CAS、必须active全局ReleaseSet等重复门。原StockQA的主体/题义/权限、租约/attempt/send_intent、预算原子预留和未知请求防重足够承担派发职责，不另造第二授权系统。
- V16保留版本/兼容声明；V17只读分析影响；W16只沿原owner幂等应用字段缺口/投影，保留必要字段CAS；升级采用停止新派发后切换/回退，不承诺当前不需要的无停机跨仓热切线性化。G3、事实/消费者和安装/回退等真实产品目标仍保留。
- TIME凭证签发/续期体系取消；逐题人工/独立审核文件不是日常前置。重要数值和冲突仍定向查证；未核实不标金融通过。分类和真实短证据能复用就复用，不机械重问分类或逐题搜索。

第二轮实查并删除：自动交付同一操作重复调用import_preview；新交付指纹只保七个实际owner/接收路径字段，原UI等待交付时可改后续模型/题包设置，接收目标和原包不变即可接续。旧1.0/1.1按原算法兼容，无法证明的旧配置不自动迁移。TIME统一只展示原日期，不再构造captured-context复用判定或verification_missing门；真实复用仍由原owner决定。测试沿自有短TEMP和finally清理，不再要求全仓快照、逐文件hash/owner清单或单独清理证明；历史夹具及记录保留兼容。

现行规格1.10.19为107任务、359行为场景、52约束；删除的Q15/9项许可证专属场景是范围取消，不是验收通过，历史原件不改签。只做相关测试和同节点独审，不生成新的审查回执。当前真实金融复核、规模、事实与消费者等未完范围仍如上；本轮共享顺位软件已另行完成，不因减负代签金融或全产品资格。

## 剩余实施顺序与退出条件

不是新增任务或新门；把现行任务目录与后续交付收敛到下列产品节点，原全目标不缩减。

1. **完成小池使用闭环与质量修复。** 基础恢复与 fresh 复用已有工程和真实单题证据。继续处理 ANSWER 已发现的期间、主体与复合命题支持缺口，按字段定向查证并保留原历史。质量状态供筛选与复核使用。
2. **批量可靠性与G3。** 复用已绿的软件和已认可池，核L03原前置/预算，分批累计原200家真实试点、中断恢复/导入幂等/额度切换/成本与时效证据；合并一次正式审查。三家真实流程不重做成新成果。200家是规模验收目标，不再作为事实、消费者和小样本配套功能开发的前置。
3. **事实与 F05。** 已跑通实际单题从发布、搜索、保存到原生观察和公开读取。按业务覆盖计划启用事实包并验收下一批真实公司，不再重复构造离线正例。
4. **TH/IN 正式消费与 G4。** TH `master@00e4fbd`、IN `main@bb0c3b9` 已通过固定 StockWiki CLI 联测。下一步分别运行实际技能入口，检查真实事实覆盖、快照分页、画像、元数据、补扫和来源，保留池外发现与各自研究方法。真实 200 家 G3 与 G4 分别记录。
5. **扩容、运维和配套G5/G6。** 用户认可名单逐步扩至目标容量，完成覆盖/费用/维护与配套安装、加载、升级回退、统一操作入口的实际验收。当前本机一键开UI不等于全部安装发布已验。

**2026-11-04 主线支撑包（2026-11-05 已验收交付）：** [F05-FACT-QUERY-01](docs/implementation/parallel-lanes/packages/2026-11-04-mainline-support/F05-FACT-QUERY-01.md) 在 StockWiki 隔离克隆交付 owner 侧事实/关系查询候选，`status=partial`；[G3-BATCH-RESUME-HARNESS-01](docs/implementation/parallel-lanes/packages/2026-11-04-mainline-support/G3-BATCH-RESUME-HARNESS-01.md) 合成200主体批次接续工装已交付，工装包完成但生产 G3 `not_closed`。handoff 分别位于 `C:\Users\郑曾波\Projects\iqs-stockwiki-f05-query-lab\docs\handoff\F05-FACT-QUERY-01\handoff.json` 与 `C:\Users\郑曾波\Projects\iqs-g3-batch-resume-harness-lab\docs\handoff\G3-BATCH-RESUME-HARNESS-01\handoff.json`。两包均不改 canonical StockWiki/IQS 产品代码、不调用收费 API；详情见[施工包索引](docs/implementation/parallel-lanes/packages/2026-11-04-mainline-support/README.md)及[进度记录](progress.md)。

**2026-11-05 F05 IQS 消费端施工包：** [F05-IQS-CONSUMER-01](docs/implementation/parallel-lanes/packages/2026-11-05-f05-iqs-consumer/F05-IQS-CONSUMER-01.md) 使用冻结输入 IQS `aca0f4be5adcb96f0c7d8f58e0c4a205e6c17981`、F05 owner `63a6ffcf23f8d16f47acf44bdbcf3e567a85458e`，在独立 IQS Lab 完成事实查询合约、四个 owner wrapper CLI、消费端公开导出验证入口与 2.7.0 能力兼容。总控修复了导出自哈希与原查询/owner profile 解绑、跨日 snapshot cutoff 误拒，并纠正了 query/export 共用查询哈希的施工卡语义；能力1.2 wire 现在按版本排序。最终 Lab HEAD `08e5b4d660bd09cfbb6fe9cba0d7ec7aad31d388`，定向82 passed、相邻/部署30 passed+7子测试；旧兼容组仍有1个冻结基线失败，不冒称全套绿。独立复审未发现实现阻断。该交付只关闭隔离代码包，不改变 F05 partial：正式产品接线、受支持的真实 owner 只读入口、真实 golden 与公开 CLI 互操作仍待完成。包索引见[施工包目录](docs/implementation/parallel-lanes/packages/2026-11-05-f05-iqs-consumer/README.md)，交接报告在隔离Lab `docs/handoff/F05-IQS-CONSUMER-01/`。

**2026-11-06 F05 消费端并入主线：** 隔离 payload `08e5b4d6` 已整合进 IQS `master`，主线提交 `da34654`。新增5个文件并修改6个现有文件：facts 2.7 schema/本地消费契约、CLI operation 路由、能力声明及兼容测试；冻结 owner schema SHA-256 保持 `cd3e03417289a99f5194263603ead6d954fd601b875cd3d5c08a74505ba8cbad`。本仓事实/能力/owner wrapper CLI 测试82 passed；加相邻 exchange/query 回归97 passed、7子测试。旧 query v2 的 `model_self_qualification` 仍有1个已知基线失败，未由本包引入。上述 owner wrapper 测试读取冻结候选提交并用自动清理的临时目录；没有访问正式 StockWiki 数据、收费API或生产 UI。F05 仍 partial，待实际 owner runtime 接线、真实 golden 和当前公开 CLI 正反互操作。

PERF再优化、更多参考公司、更多agent/打包实验是支撑研究；现有结论可用，不再让每批支撑交付重开已完成主线。TIME独立核查凭证体系已取消；真正需要的字段时效改进沿原缓存策略实施，保持旧版本和真实日期。

## 实施和审查节奏

只在上述产品大节点集中测试/独审；小修复仅重跑受影响项。不重复小时级全套、不生成逐assertion回执、不反复审交接格式代替真实功能。不因无关文档/HEAD变化重签已验功能，旧交接原件只作历史，不要求补新格式。已有准备job按原ID/token只读关联不重验新配置；恢复、补封、归档在明确点击时核实原状态，不强制先人工inspect；纯缓存预览直接显示原结果，无需确认或登记job。真正写入/派发仍检查主体、题义、预算、幂等和未知请求。本次文档对账不跑产品回归或收费API。

原任务范围/依赖以[任务目录](docs/implementation/tasks.json)为规格，当前版本1.10.19共107卡、359场景；它没有运行status，不能算完成率。此前解除25项人工排程依赖及QUERY-11对应前置；本轮进一步取消101处逐卡独审/额外凭证要求，统一为相关测试和产品大节点集中验收。不削减产品行为，G0—G6只标验收范围，不是正常开发或使用的人工许可。小样本端到端/安装维护不再等200或2000规模完成；规模目标仍保留，未完成项目不自动转绿。

11/01进一步精简已落地：内容未变的预览不再因本地一小时作废（原owner身份/权限及其真实有效期仍核）；保存完全相同的已持久化设置直接返回，实际变更只核一次运行状态；已封存答案可先导出，未完成/未建工作的题保持not_exportable/partial，不等整scope完成。141项相关测试、72子测试通过，独审反例已修复，唯一短TEMP已清理。04:01:44Z原8766已重载，doctor ready、无阻塞，账本仍85HTTP/US$1.999868且0在途/未结。本轮没有新的收费调用，下一主线动作仍按上方Next Step，不另开支线或新凭证。

保留其他writer的`docs/implementation/parallel-lanes/packages/2026-10-10/README.md`，不清理历史未跟踪文件。

同节点尾修也已完成：查看旧任务状态不再重复运行独立派发许可检查或创建preview凭证，明确标记未检查启动权限；真正派发/恢复仍原检查。原执行模块147P、短TEMP清理、独审通过。04:06:54Z原8766已重载，费用无新增；不因本次精简追加小节点验收材料。

## 2026-11-03 B03 Dashboard公司结果服务接入

服务端精确结果pin与主体范围路由已在B03合入IQS master：显式请求pin与owner返回ID必须一致；/link拒绝空pin、重复参数及别名冲突；精确结果链接携带结果ID和owner snapshot的listing/subject范围。只读映射不写生产库。独立Dashboard/UI组合复审已关闭；原8766服务未重载，未运行真实owner扫描。

### B03交付引用

服务代码ec86605及收尾提交fb262e0已合入IQS master（master从5211f00快进）；Dashboard合并f501f32，合同0.1.2-d；UI lab master合入47d5354。IQS原8766服务仍未重载，真实owner扫描未运行。

## 2026-11-04 B03跨仓主线合并状态

- Dashboard：investment-dashboard main已合入f501f32，合同0.1.2-d。
- IQS服务：master从5211f00快进至fb262e0，包含精确公司结果pin、链接范围和查询投影；目前原8766未重载。
- 只读UI：iqs-question-bank-ui-lab master快进至47d5354；该仓没有配置远端。
- 合并后验证：IQS公司结果核心37项通过；公司结果、owner、HTTP及实体视图相邻组103项通过；UI公司结果/返回链接/深链/pin/运行时组29项通过。Dashboard适配与身份回归、OpenAPI生成检查、27项synthetic smoke、TypeScript与生产构建通过。分组有重叠，不将计数相加。
- 真实owner调用、真实公司扫描、数据库新增写入均未发生。剩余主线是原8766实际入口接线与真实三市场扫描、入库、恢复验收。

## 2026-11-07 主题/行业源仓接线包准备

新增 [TH-SOURCE-INTEGRATION-01](docs/implementation/parallel-lanes/packages/2026-11-07-source-integration-wave/TH-SOURCE-INTEGRATION-01.md) 与 [IN-SOURCE-INTEGRATION-01](docs/implementation/parallel-lanes/packages/2026-11-07-source-integration-wave/IN-SOURCE-INTEGRATION-01.md)，总索引见[施工包 README](docs/implementation/parallel-lanes/packages/2026-11-07-source-integration-wave/README.md)。两包分别移植已验收的 TH/IN 离线 consumer 到独立冻结源仓副本，唯一写入 Lab 不重叠；共享输入仅为 IQS 已提交 2.7 facts contract。独立只读审查确认了拆分边界。当前 IQS 2.8 改动仍未提交，不纳入两包；交付只代表隔离源仓候选，不代表 canonical 合并、真实 owner互操作或 G4 完成。

卡片使用2026-11-06已记录的源仓 commit 与消费者 payload commit，不复制当前 source 工作树。此次只读核查中，两个 skill 仓的 `git status` 均返回“must be run in a work tree”，无法确认其当前未提交状态；所以施工卡严格要求新建冻结 commit 的隔离 Lab，若目标 Lab 已存在或锁定 Git 对象缺失则不覆盖/不漂移，交回阻塞。**编卡当时（2026-11-07）的状态为已备妥、尚未分派；后续交付验收见下方2026-11-08条目。**

## 2026-11-08 TH/IN 源仓接线施工包验收

- **TH-SOURCE-INTEGRATION-01：隔离候选包接受。** 最终实现/测试 commit `dde51cdd1431a106af2a3f03467bd3423511256b`；独立审查发现 `operations` 合法 JSON 混合类型列表会使 `set(ops)` 抛出异常。总控在隔离 Lab 从根因增加字符串列表校验与两条回归，坏条目明确降级且不遮挡后续有效 2.7 条目；最终定向套件 **59 passed / 0 failed / 0 skipped**。独立非作者 reviewer 对代码和最终交接元数据均 ACCEPT。报告与handoff元数据本地提交 `8e2ebfeb363b8b117a36a25f6c4965160832c798`（隔离 Lab，无 remote）。最终回执报告 SHA-256 `49bb418d84361069dab56baadb2e3d592ac4217244be92312057ed9a02525f97`，handoff SHA-256 `8ab02d75bbe86c238743e29de8319b3d2f83669d351ddeb9cb8b0e91c8765b46`。
- **IN-SOURCE-INTEGRATION-01：隔离候选包接受。** 代码结果 commit `ce7434bd46a9c74b2c1156e61ca56fc670d62c9a`，交接文档元数据本地提交 `e017e47fd3b24a861b8367d310cdb16629befb28`，缓存清理报告提交 `169c200f530ac2415b5adfb531807c7be41601af`（隔离 Lab，无 remote）。原交付测试记录为整个 tests 目录 **176 passed / 0 failed / 0 skipped**（pytest 与 stdlib runner 均通过），被沙箱拒绝的单个 CWD 回归后以授权权限复跑为 **1 passed**。总控验收发现 handoff 把三个产生文件的内容合并成一个无法映射到交付文件的哈希；已拆为 `SKILL.md`、`modules/company-evaluation.md`、`modules/report-generation.md` 三个 result-commit-bound SHA-256。IQS 公共 verifier 与 schema 均通过；独立 reviewer 对最终回执、哈希及边界复核 ACCEPT。最终报告 SHA-256 `4e94d7352a21a81e9c0d18013e691fd40c3cfa7bb9310b8c602467bc2c0c867b`，handoff SHA-256 `66f7106e6f1f0a14696d816f94a30cad7f6b2c1cef825572935708c2cd5bc490`。
- **公共交接验证：** `scripts/parallel_handoff_cli.py --input <handoff.json> --package-id <id> --verify-references` 对两包均返回 `status=valid, errors=[]`。TH/IN 源仓候选代码只在各自 Labs；canonical skill 仓未修改。无真实公司扫描、生产 owner/DB 写入、网络或付费调用。
- **主线状态：** 两个隔离候选包关闭；canonical 源仓合并、稳定 F05/W11 服务后的真实 owner 接线，以及技能入口的实服务 E2E 仍是主线后续工作。本次交付不能标记 F05、W11、G3 或 G4 产品验收完成。


## 2026-11-17 模块自反馈接入

[FB-IQS 逐题运行、评分尺度与快扫反馈](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/feedback-20261117.md) 进入规划，由 ROOT 负责调度和组合复验，本仓 owner 负责公开接口、定向回归及本地问题处置。

## 2026-11-19 F2-IQS-FEEDBACK 逐题覆盖与混尺度反馈

[施工卡](C:/Users/郑曾波/Projects/company-wiki/docs/plans/feedback-loop-2026-11-17/owner-cards/F2-IQS-FEEDBACK.md) 在本仓现有 harness 分支 `codex/iqs-manifest-delivery-01` 接续完成（base `3dde7fa`、实现 `11d2bd9`、独审修复 `4685608`），[交接与证据](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/F2-IQS-FEEDBACK-handoff.md)。

- **两处「部分完成被误报为完整」已修**：`scripts/iqs_scan/tools/scan_result_check.py` 原先按答案条数判 `usable`，24/38 的真实运行被判完整可用、退出码 0；公司 result/history 读投影原先只转发 owner 快照，35 条引用配 `observed_count=36` 与真正完整无法区分。现在前者按冻结题库题量判 `partial`（`usable=false`、退出码 1），后者发布逐题覆盖 `coverage` 并保留每组原尺度。
- **逐题四态**：`completed` / `settled_unsaved` / `provider_filtered` / `provider_truncated` / `not_run`，证据不足一律 `unknown`；回执只由离线回放提供，对不上题号即 `ValueError`，不静默丢弃。
- **观察可选**：`RESEARCH_FEEDBACK_OUT` 未设时不写文件，写失败只上 stderr；真实入口一次读 = 1 个 owner 子进程、0 模型调用、0 注册/发布/导入，样本在 `evidence/f2-iqs-feedback/`。
- **独审**：未参与实现的独立 agent 大节点审查 **ACCEPT_WITH_FIXES**（受审 `11d2bd9`；3×P1、5×P2、5×P3 全部复现并修复），修复版 `4685608` 复核 **ACCEPT**（124 passed，两次运行；夹具离树逐字节重建）。复核后 4 个 P3 只改测试与文档，`scripts/` 与 `4685608` 逐字节相同。
- **测试**：四文件 **126 passed**；施工卡指定三份 **89 passed**；边界/链接/套件 45 passed；HTTP 33 passed。既有红（owner 名单 2 例、Dashboard 浏览器 1 例）与本卡无关。
- **余项**：真实已登记结果下的复验、Dashboard 消费入口复验、回执四态的真实样本；「同 rubric 下单个组连同题目消失」在公开快照上不可判定，需消费方用 `source_release_sha256` 对冻结释放复核，已写入交接 §8。

## 2026-11-20 F4 IQS 快扫检查回执闭环

- [x] 本仓原生快扫入口发布可选观察；按同一运行原件生成覆盖回执，复验后回告。工作树基于发布分支 c1dd6a4，候选源码 9a33d65985737435c0b9b9aee4d4c7a46916017d。
- [x] 在真实本机宿主接通原作业查询、修复与回告恢复。用原 24/38 和两份历史阴性对照验证。记录中断、去重、老费用未知与零新调用。
- [x] 原F4支持范围已由company-wiki ROOT组合接收；本机IQS host实际检出`.worktrees/f4-runtime@4a895d3`，当前IQS HEAD包含该提交。既有283项与强退回读证据只覆盖结果检查回执，不覆盖普通模型发送错误。11-21核实[上线表](C:/Users/郑曾波/Projects/company-wiki/docs/plans/feedback-loop-2026-11-17/f4-rollout.md)后纠正此过时待办；新增真实执行日志缺口见本页顶部，不重开已签收F4。[原运行与交接](docs/implementation/parallel-lanes/packages/2026-11-11-modularity-closeout/F4-IQS-native-runtime.md)
