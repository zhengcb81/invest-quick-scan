# P3-06A 发现

## 基线事实（2026-11-29 核对）

- 工区 `C:/Temp/s6a/iqs36`：分支 `codex/s6-p3-06-offline-temporal`，HEAD `773dd5f0` = `origin/master`，树干净。发布线未前进，无冲突更新问题。
- `legacy_oracle.py` 及其任何引用在本基线不存在。父卡 `docs/plans/s6-p3-06-iqs/` 记录了跨仓导入移除（原 StockWiki 公共值固定为 `tests/fixtures/legacy_c04_values.json`，source_commit `51816f59`，8 用例）。本卡该条前提已由父卡完成；剩余实物是未安装的 scripts 路径旁路。
- 本仓无 AGENTS.md；卡片为施工入口。
- `pyproject.toml` 不存在，可新建。
- 测试发现由 `tests/suites.json` 全量覆盖管理（run_tests.load_suites：任何 tests/ 或 owner_tests/ 下 test_*.py 必须登记，否则 coverage_mismatch）。时间相关分组：fast = test_freshness_and_jobs_contract / test_shared_public_boundaries / test_legacy_freshness_owner_port；integration = test_dashboard_temporal。
- 既有测试以 `sys.path.insert(ROOT/'scripts')` + scripts 顶层垫片导入（如 `import work_contract`、`import dashboard_temporal`、`from iqs_temporal_vendor import ...`）。`scripts/iqs_temporal_vendor/*` 与 `scripts/dashboard_temporal.py` 为兼容垫片，指向 `iqs_scan.workbench` 实现（属总控 145 垫片退出范围，不在本卡写入范围）。

## 时间规则实物

- `scripts/iqs_scan/workbench/iqs_temporal_vendor/`：纯解释器（assess.py 737 行 / policy.py / timefields.py / errors.py）+ 两个 JSON 资源（`time-policy-catalog.json`、`question-bindings.json`），资源经 `Path(__file__).parent` 就地读取（site-packages 解包安装下同样成立）。
- 依赖面：仅 `iqs_scan.foundation.api`（`WORK_CONTRACT_PROTOCOL`、`freshness_status`、`ttl_valid_until`）——即卡片指的已公开入口；无 stockwiki、无 subprocess、无 sys.path。
- `dashboard_temporal.py`（workbench 内）：只读影子投影，被 `workbench/dashboard_owner.py:398` 实际调用（受保护生产文件，不改）。
- `foundation/work_contract.py`：纯 C04 值规则（freshness_status / ttl_valid_until / parse_utc / API_PROTOCOL）。
- 现有隔离测试 `tests/test_legacy_freshness_owner_port.py` 已用 `-I -S -B` 真实子进程拒绝 stockwiki 并跑通（通过 sys.path 传入 `ROOT/'scripts'`——这就是"旧发布入口"）。

## 环境事实

- Python 3.13.9、pytest 9.1.1、pip 26.2.1；setuptools/build 可用。
- Windows；子进程沿用 `creationflags=CREATE_NO_WINDOW` 的无窗方式（已有测试先例）。
- 测试运行：`python scripts/run_tests.py fast --temp-root C:/Temp`；`--plan` 只列文件。

## 约束红线（卡片）

- 复用 `foundation.api` 已公开入口；分出纯契约时禁止增加该入口上层依赖。
- 禁止新建复制包、sys.modules 别名、额外 sys.path（对新增正式命令）。
- 不建第二套包替代现有发布；正式扫描/作业/派发/投影/回跳/8766/前端全部原线路。
- 每个新正式命令跑真实逻辑与故障退出；单独 --help 不算验收。
- 一切验证外部供应商请求与费用为零。
