# P3-06A · IQS 时间规则去邻仓依赖与洁净安装 — 施工计划

- 卡片: `C:/Temp/s6a/cwp-pdf/docs/plans/ecosystem-quality-audit-2026-11-27/harness_lanes/p3-06-iqs-offline-temporal.md`
- 工区: `C:/Temp/s6a/iqs36`（唯一写入工区，worktree，候选分支 `codex/s6-p3-06-offline-temporal`）
- 基线: `origin/master` = `773dd5f0c577603f3ff199d0710d2490f54f0fee`（开工时核对：HEAD 与 origin/master 一致，发布线未前进，无需 re-anchor）
- 父计划: `docs/plans/s6-p3-06-iqs/`（company-wiki 模块蓝图 M08 方向）
- 隔离范围: 仅离线时间规则及打包的第一阶段；正式扫描、作业恢复、派发、投影、Dashboard 回跳、8766、前端全部原线路。

## 已核对的前提修正（相对卡片原文）

1. `legacy_oracle.py` 在本基线不存在（父卡 s6-p3-06-iqs 于 788f8d0 基线已完成跨仓导入移除，commit 773dd5f "use the public foundation interface for temporal rules"）。本卡"删除 legacy_oracle 运行旁路"的剩余实物 = 仍以 `sys.path.insert(ROOT/'scripts')` + scripts 顶层垫片（`import work_contract` / `import dashboard_temporal`）运行的未安装旁路。
2. 本仓无 `AGENTS.md`（tracked/untracked 均无）。本卡为唯一施工入口。
3. `pyproject.toml` 不存在（未被在途改造占用），可由本卡新建。

## Phase 1 · RED 与基线证据（Status: complete）

- [x] worktree 状态核对（分支/HEAD/干净）
- [x] 目标文件与父计划核对
- [x] RED 收据：全新 `-I -S` 进程、无 scripts 路径、阻断 stockwiki，触发实际 `iqs_temporal_vendor/assess.py` 路径 → ModuleNotFoundError
- [x] 收据与 GREEN 成对存放于 `docs/plans/s6-p3-06-offline-temporal/evidence/`

## Phase 2 · PEP 621 单一源码包（Status: complete）

- 新建 `pyproject.toml`（PEP 621；setuptools backend；`package-dir {"" = "scripts"}`，仅含 `iqs_scan` 及其子包，排除 scripts 顶层垫片模块；package-data 含 `iqs_temporal_vendor` 两个 JSON 资源）。
- 布局决定：**暂存源码布局**（代码留在 `scripts/iqs_scan`，零生产文件移动）。理由：workbench 生产文件与五个巨石受保护；`test_shared_public_boundaries.py` 位置契约断言 `scripts/iqs_scan/foundation`；src/iqs_scan 全量迁移属总控 M08 范围。唯一位置= `scripts/iqs_scan`，下一步= 总控主导的 src/iqs_scan 迁移（写入 handoff）。
- 新正式命令（console script `iqs-temporal-assess`，运行真实 `assess_reuse`，真实退出码 0/2/1，离线零外部请求）。

## Phase 3 · 测试（Status: complete）

- 新增 `tests/test_temporal_install_entry.py`（28 用例，已登记 fast 组）：正反例矩阵、C04 黄金双入口逐字节对照、封闭安装 GREEN 探针、真实缺资源同名原因、拒绝 envelope 与退出码。
- 既有三文件的时间相关分组最小改线（垫片 → 规范入口），修订说明写入 handoff。
- [x] 新文件/改线文件单跑通过（28；53+9 subtests；106+2 deselected）
- [ ] `run_tests.py fast` 全组（进行中）+ integration 组相关文件

## Phase 4 · 交付（Status: complete）

- [x] 代码提交 `ad7e343`（pyproject/cli/tests/manifest/gitignore；7 files +721/−4）
- [x] 文档提交 `872830b`（PWF 计划 + evidence + handoff.md）
- [x] handoff.md 汇总：基线/SHA/tree/改动路径/合同变化/复现命令/原始结果位置/副作用/剩余范围
- [x] 用户要求的逐项自查：修复三缺口（future-publication 双形态、stdin 通道、handoff 前提补记）→ `5af2649` + `41c53c0`，31 例全绿
- [x] 独立 agent 复审：**ACCEPT，无 P0–P2**；两条 P3 已记录处置（§8）
- [x] 复审结论记入 handoff §8 并提交 → 交接总控（快进建议携带全部四笔提交）

## Decisions

| 决定 | 理由 |
|---|---|
| 打包采用 package-dir=scripts 的暂存布局 | 受保护生产文件不可移动；单一源码位置；src 迁移留给总控 |
| 新命令放 `iqs_scan/workbench/iqs_temporal_vendor/cli.py` | 写入范围即 vendor 目录；不新建复制包 |
| 复用 `foundation.api`，不复制纯契约 | 卡片红线：禁止增加该入口上层依赖 |

## Next Step

Phase 1：产出 RED 收据（隔离进程 + 缺安装的真实失败）。
