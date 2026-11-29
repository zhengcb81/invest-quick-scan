# P3-06A · 交付与独立复审 handoff

- 卡片: `C:/Temp/s6a/cwp-pdf/docs/plans/ecosystem-quality-audit-2026-11-27/harness_lanes/p3-06-iqs-offline-temporal.md`
- 工区: `C:/Temp/s6a/iqs36`（worktree，分支 `codex/s6-p3-06-offline-temporal`）
- 开工基线: `origin/master` = `773dd5f0c577603f3ff199d0710d2490f54f0fee`（fetch 后未前进；无 re-anchor）
- 交付提交: `ad7e34306e86293e71b9e9bd7bffeb0b7c433c7b`（7 files, +721/−4）；tree `34985e7f40c3b3c950b9a54974d6fab7bb75cf77`
- 施工者: 本卡施工者；复审: 独立 agent；并线: S6 总控协调快进

## 1. 范围与前提修正

卡片第一句的"仍运行的旧时间规则旁路"在本基线的实物是 **scripts 目录导入旁路**（`sys.path.insert(ROOT/'scripts')` + 顶层垫片），而非 `legacy_oracle.py`——后者与父卡 `docs/plans/s6-p3-06-iqs/` 的跨仓导入移除一起，已在基线 `773dd5f0` 之前消失（无任何引用）。本卡因此把"删除旁路"落成：**规范化安装入口 + 新旧入口对照测试**，使规则经真实已安装入口受检，垫片退出时规则检验不掉地。

另两处卡片前提缺口（已按实际状态执行，报总控）：
- 本仓无 `AGENTS.md`（tracked/untracked 均无）。卡片"本卡和本仓 AGENTS.md 是施工入口"中只有本卡可落实；若 AGENTS.md 属总控后补材料，请总控补挂后再归档。
- 本卡"能安全收拢进 src/iqs_scan 的纯代码"为空集：workbench 生产文件受保护、`test_shared_public_boundaries.py` 位置契约断言 `scripts/iqs_scan/foundation`、单一 `iqs_scan` 包不可跨两个导入根拆分。故采用卡片明示允许的暂存布局，唯一位置与下一步见 §6。

## 2. 实际改动路径（提交 ad7e343）

| 路径 | 变更 |
|---|---|
| `pyproject.toml` | 新建。PEP 621，setuptools backend，`package-dir {""="scripts"}`；packages 仅 `iqs_scan`/`iqs_scan.*`（顶层垫片不打包，无复制包）；package-data：vendor 两 JSON + experiments JSON；console script `iqs-temporal-assess`；version 0.1.0；dependencies 空（foundation 热链全 stdlib） |
| `scripts/iqs_scan/workbench/iqs_temporal_vendor/cli.py` | 新建。正式命令实现：真实 `assess_reuse` + 真实目录资源；exit 0 判定 / 2 具名拒绝 / 1 环境失败（traceback 可查） |
| `tests/test_temporal_install_entry.py` | 新建。28 用例（详见 §3） |
| `tests/test_freshness_and_jobs_contract.py` | 垫片导入 → 规范入口（`iqs_scan.foundation.*`），行为不变 |
| `tests/test_dashboard_temporal.py` | 垫片导入 → 规范入口（`iqs_scan.workbench.*`），行为不变 |
| `tests/suites.json` | fast 组登记新测试文件 |
| `.gitignore` | 补 build/ dist/ *.egg-info/（wheel 构建残留） |

未触碰（保护范围验证）：`scripts/dashboard_*` 入口、workbench 生产文件（`dashboard_owner.py` 等）、五个巨石、145 垫片、`schemas/`、正式扫描/作业/派发/投影/回跳/8766/前端线路。

## 3. 测试与原始结果位置

- `tests/test_temporal_install_entry.py`（fast 组）：
  1. foundation.api 直读：TTL 追加整时、+00:00 归一 Z、严格过期边界、missing_date、事件失效、未来拒绝、非 UTC/naive 拒绝；
  2. 正反例矩阵：fresh、跨月旧信息腿胜出、未来/缺时点拒绝（information_date_in_future）、事件失效 vs 预约、历史快照不续期、information_after_cutoff 拒绝、未来发布拒绝（date 与 datetime 两形态 evidence_published_in_future）、candidate reporting/market/verification/publication、insufficient_evidence、security scope；
  3. 封存 C04 8 案 × 两 family × 新旧入口 CLI **逐字节对照 + 退出码一致**，legacy 与 candidate_comparator 黄金值读回；CLI 默认 stdin 通道同对照；
  原始位置：`runs/test-reports/20261129T123908Z-854c56bc/fast.log`（run_tests 快照，1498 tests, 0 failures/errors/skipped, 439s；网络拒绝、密钥移除、临时根清理生效）。
  另有独立单跑：新文件 28 过；改线三文件 53 过 + 9 subtests；`test_shared_public_boundaries.py` 106 过 + 2 deselected（owner_assets 属原生独立入口，与本卡无关）。
- integration 组环境（`run_group`，owner_assets=True）跑受影响文件 test_dashboard_temporal.py：34 tests, 0 failures；收据 `C:/Temp/s6a/iqs36-proof/integration-affected/`（工区外保留）。
- RED/GREEN 收据：`docs/plans/s6-p3-06-offline-temporal/evidence/`（red_probe_program.py + out/red-receipt.json + 红/绿 stdout/stderr）。
  - RED：空 cwd、`python -I -S -B`、仓库不在 sys.path → `ModuleNotFoundError: No module named 'iqs_scan'`（exit 1）。
  - GREEN：同一程序经洁净 venv（wheel `--no-index --no-deps` 离线安装）`-I -B` → exit 0，邻仓模块拒绝、资源从 site-packages 读取、legacy fresh/reuse_candidate、Dashboard 影子投影逐项断言。

## 4. 公开合同变化

- **新增**（不替换、不改变现有发布入口）：分发 `iqs-scan` 0.1.0（PEP 621 元数据）+ console script `iqs-temporal-assess`。旧入口（scripts 路径导入与垫片）原样保留，owner-port 测试继续守旧入口语义。
- 无删除/无签名变化：`foundation.api`、`work_contract`、`iqs_temporal_vendor`、`dashboard_temporal` 公开面零改动（纯新增 cli.py）。
- 卡片红线核验：未新建复制包（wheel 顶层仅 `iqs_scan`）、无 `sys.modules` 别名、新命令无额外 `sys.path`；`foundation.api` 未增加上层依赖（热链全 stdlib，dependencies=[]）。

## 5. 失败复现命令（审查入口）

```bash
cd C:/Temp/s6a/iqs36
# 全 fast 组（含新 28 用例与改线文件）
python scripts/run_tests.py fast --temp-root C:/Temp
# 受影响 integration 文件（integration 环境）
PYTHONPATH=scripts python -c "from iqs_scan.tools.run_tests import run_group; \
  run_group('.', 'integration', ['test_dashboard_temporal.py'], '<fresh-dir>', temp_root='C:/Temp', owner_assets=True)"
# RED（基线行为）与 GREEN（本卡交付）收据复跑
python -I -S -B docs/plans/s6-p3-06-offline-temporal/evidence/red_probe_program.py            # RED: exit 1
python -m pip wheel --no-deps --no-build-isolation --wheel-dir <dir> . && <venv> -I -B <probe> # GREEN: exit 0
```

## 6. 隔离恢复与副作用计数

- 正式扫描、作业恢复、派发、历史名单投影、Dashboard 回跳、8766、前端：零改动、零副作用（写范围未含任何生产文件）。
- 副作用计数：**生产文件 0；新增正式命令 1；新增测试文件 1；改线测试导入 2 文件；manifest 登记 1 行；.gitignore 6 行**。
- 布局决定（暂存）：唯一源码位置仍为 `scripts/iqs_scan`；下一步 = 总控主导的 M08 `src/iqs_scan` 迁移（受保护 workbench 文件与位置契约测试不在本卡写范围）。`pyproject.toml` 若后续归在途改造，时间规则已可独立交付，规范 wheel 的阻塞仅剩布局迁移本身。
- 工区保留给验收；测试状态残留清理：run_tests 临时根已自清；`C:/Temp/s6a/iqs36-proof/`（venv/dist/integration 收据）与 `dist2` 为工区外可弃物。

## 7. 仍属 Phase 3 的其他范围

- src/iqs_scan 全量源码布局迁移（含五个巨石、145 垫片退出）——总控 M08。
- `scripts/iqs_temporal_vendor/*` 与 `scripts/dashboard_temporal.py` 垫片退出——总控垫片编排。
- candidate 政策的 owner 裁决（verification 回执格式/期限、reporting_period 披露日历映射）——非本卡。
- CI Linux/3.12 真跑本新测试文件（本地为 Windows/3.13.9；测试为平台自适应，console 脚本名、venv 布局、CREATE_NO_WINDOW 均按 os.name 分支）。

## 8. 独立复审请求清单

1. 真实调用图：`iqs-temporal-assess` → `cli.main` → `assess_reuse` → `foundation.api`（无邻仓、无网络、无墙钟）。
2. 存储/传输所有权：wheel 内容核对（顶层仅 iqs_scan；两个 vendor JSON 为 package-data；垫片不在包内）。
3. 旧公开入口兼容：owner-port 测试（旧入口）与本卡对照测试（新旧逐字节一致）双读。
4. 冷读：工区外新进程至少一正例（installed GREEN probe / CLI positive）一反例（CLI refusal exit 2 / missing-resource exit 1）。
5. 测试修订解释：改线文件的原规则经规范入口继续检验（同一模块对象，行为不变，53+9 过）。
