# P3-06A 进度

## Session 2026-11-29

- 开工核对：worktree `C:/Temp/s6a/iqs36` 分支/HEAD/干净状态 = 卡片要求；`origin/master` fetch 后仍为 `773dd5f0`（未前进，无 re-anchor）。
- 前提核对：`legacy_oracle.py` 不存在（父卡 s6-p3-06-iqs 已完成跨仓导入移除）；无 AGENTS.md；无 pyproject.toml。已记入 findings/task_plan。
- 目标实物核对：`iqs_temporal_vendor`（assess/policy/timefields/errors + 2 JSON）、`dashboard_temporal.py`、三套既有测试文件、`tests/suites.json` 登记、`run_tests.py` 全量覆盖规则。
- 创建 PWF 计划文件（本目录）。

## Phase 1 · RED（完成）

- 隔离探针程序 `evidence/red_probe_program.py`：空 cwd、`-I -S -B`、仓库不在 sys.path、邻仓模块拒绝断言、真实 assess 路径 + foundation.api 直读。
- RED：exit 1，`ModuleNotFoundError: No module named 'iqs_scan'`（收据 `evidence/out/red-receipt.json` + red-stdout/stderr）。

## Phase 2 · PEP 621 安装入口（完成）

- 新建 `pyproject.toml`：setuptools backend，`package-dir {""="scripts"}`，仅含 `iqs_scan`/`iqs_scan.*`（顶层垫片不打包），package-data 含 vendor 两个 JSON 与 experiments JSON；console script `iqs-temporal-assess`；暂存布局，唯一源码位置 `scripts/iqs_scan` 不变。
- 新正式命令 `scripts/iqs_scan/workbench/iqs_temporal_vendor/cli.py`：真实 assess_reuse + 真实目录资源；exit 0=判定 / 2=具名拒绝 / 1=环境失败（traceback 可查原因）。
- wheel 内容核验：顶层仅 `iqs_scan`，资源齐备，无复制包/无别名；`pip wheel --no-build-isolation --no-deps` 离线构建。
- 洁净 venv 离线安装 → GREEN：同一探针 exit 0（邻仓拒绝、资源从 site-packages 读取、legacy fresh/reuse_candidate、Dashboard 影子投影逐项断言）。收据红绿对齐。

## Phase 3 · 测试（进行中）

- 新增 `tests/test_temporal_install_entry.py`（28 用例，登记 fast 组）：
  - foundation.api 直读（TTL/有效期/缺项/事件失效/未来/UTC 与偏移形态）；
  - 正反例矩阵（fresh、严格过期边界、跨月旧信息腿、未来/缺时点拒绝、事件失效与预约、历史快照不续期、超 cutoff 拒绝、非 UTC/naive 拒绝、+00:00 接受、candidate reporting/market/verification/publication、insufficient_evidence、security scope）；
  - 封存 C04 8 案 × 两 family 经新旧入口 CLI 逐字节对照 + 退出码一致 + legacy/candidate_comparator 黄金值读回；
  - 封闭安装进程 GREEN 探针（拒绝 stockwiki/stockqa/邻仓，真实资源与影子投影）；
  - 真实缺资源：安装树删 catalog → exit 1 + FileNotFoundError 同名原因；旧入口断树副本同样原因；
  - CLI 拒绝 envelope（timestamp_not_utc / policy_selection_reserved / time_policy_unavailable）与 argparse choices 边界。
- 既有文件改线（垫片 → 规范入口，行为不变）：`test_freshness_and_jobs_contract.py`（cv/wc → `iqs_scan.foundation.*`）、`test_dashboard_temporal.py`（→ `iqs_scan.workbench.*`）；`test_legacy_freshness_owner_port.py` 程序内已是规范导入，不动。
- 单文件结果：新文件 28 过；改线三文件 53 过 + 9 subtests；`test_shared_public_boundaries.py` 106 过 + 2 deselected（owner_assets 属原生独立入口）。
- 全量 fast 组经 `run_tests.py fast --temp-root C:/Temp`：**1498 tests, 0 failures, 0 errors, 0 skipped**，439s，网络拒绝/密钥移除/临时根清理全部生效（log: `runs/test-reports/20261129T123908Z-854c56bc/fast.log`）。
- integration 组环境（owner_assets=True，`run_group`）跑受影响文件 `test_dashboard_temporal.py`：34 tests, 0 failures（收据 `C:/Temp/s6a/iqs36-proof/integration-affected/integration.log`，工区外）。
- 构建残留治理：`.gitignore` 增加 build/ dist/ *.egg-info/；测试夹具 teardown 就地清理。

## Phase 4 · 交付（进行中）

- 代码提交（pyproject/cli/tests/manifest/gitignore）→ handoff.md（含源码 SHA/tree）→ 计划文档提交 → 独立复审。

## 卡片逐项自查（用户要求，2026-11-29）

对照卡片原文逐项核查，修复三处缺口后全绿：

- **发现 1（已修）**：`evidence_published_in_future` 分支（assess.py 两处）全仓零测试覆盖——卡片"未来/缺时点"维度。新增双形态 specimen（date `2026-11-03`、datetime `2026-11-02T23:00:00Z`，存储 cutoff 2026-11-05 位于评估钟之后以保证只触发 future 不触发 after_cutoff），2 例过。
- **发现 2（已修）**：正式命令默认 stdin 通道（`--input -`）未测。新增新旧入口 stdin 逐字节对照例，1 例过（顺带修 subprocess `stdin`+`input` 互斥用法）。
- **发现 3（已修）**：handoff §1 漏记两处卡片前提缺口——本仓无 AGENTS.md；src/iqs_scan 可安全收拢集合为空的理由。已补记。
- 其余卡片条目逐项核对通过：开工入口核对/独立工区/无窗子进程/零外部请求；写入范围零越界（生产文件 0 改动）；foundation.api 复用且无上层依赖；RED/GREEN 成对收据；C04 golden 四态+理由全对照；禁止复制包/别名/sys.path；洁净 wheel 空目录读真实资源；正式命令真实逻辑+故障退出；三套既有分组+新用例全跑（fast 1498、integration 受影响 34）；handoff 八要素齐备；候选分支正常提交；现有回归与 CI 发现规则保持（manifest 校验通过）。
- 修复后回归：`tests/test_temporal_install_entry.py` 31 用例全过（2:07）。

## 下一步

修复提交 → 通知复审 agent 新 HEAD → 复审结论 → 交接总控。

## 独立复审结论（2026-11-29）

- **ACCEPT，无 P0–P2。** 六项全 PASS：调用图（无邻仓/网络/墙钟，diff 恰 7 文件）、wheel 所有权（顶层仅 iqs_scan、资源逐字节一致、entry_points 正确）、旧入口兼容（owner-port 零改动、断言零改动）、冷读（正例 exit 0 / naive exit 2 / 缺资源 exit 1 同名原因、双跑逐字节一致）、测试真实性（无 mock/skip、快照复跑 80+9 过）、受影响回归。
- P3×2 已记录处置于 handoff §8：夹具假定工作区独占（记录假设）；复审窗口与自查修复重叠（建议总控快进携带全部四笔：ad7e343 + 872830b + 5af2649 + 41c53c0）。
- 交接状态：候选分支 `codex/s6-p3-06-offline-temporal` 共四笔提交，工区干净，`C:/Temp/s6a/iqs36-review/` 与 `iqs36-proof/` 为工区外复审/收据留存。


## 2026-11-29 总控验收与并线

P3-06A 的最终运行版本为 `18773f08f8cf6e7ce67a508443db2cc1f6936c28`。本机精确候选实跑 68 项，保留候选 CLI 历史输出、实际缺资源和查询拒绝路径。临时镜像复现旧测试构建会删除调用者已有的三个构建资料，也复现洁净环境无法离线导入构建后端。改为在独立源码快照构建，并在现有 CI 安装步骤明确声明测试用构建依赖。预存资料的名字和内容在 wheel 构建后保持，正式运行模块的源码相对作者冻结候选未变。

[Windows、Linux 和覆盖汇总](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46269157959)均通过。[PR #5](https://github.com/zhengcb81/invest-quick-scan/pull/5)已随快进合并，远端 master 已读回同一运行版本。复验使用隔离工作目录，正式 8766 的程序、作业和安装未参与。本轮交付范围为离线安装和时间规则，整卡的工作台分层及既定依赖检查继续按 M08 进行。