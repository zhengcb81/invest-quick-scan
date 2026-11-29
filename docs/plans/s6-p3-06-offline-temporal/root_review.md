# P3-06A 总控复审补记

## 验收状态

以作者文档冻结提交 `64dd3e2e7dd706db684d798c9e693a4aa2ece5b3` 为基线。原包、时间策略及公开协议继续使用作者的规范源树。本次只调整 wheel 测试夹具和既有双平台 CI 的依赖准备。Windows 定向验收通过，最终候选待总控独审及托管双平台验收。整卡 P3-06 的其余架构工作仍按父计划执行。

## 根因与修复

1. 原夹具直接让 setuptools 在被测工作树构建，结束时递归删除固定的 `build`、`dist`、`scripts/iqs_scan.egg-info`。在独立测试副本实际构建和安装，三个预先存在的文件全部被原夹具删除。
2. wheel 构建沿用规范 `pyproject.toml` 和 `scripts/iqs_scan` 的实际源码，复制入本轮独立快照。快照、输出和 venv 都在本轮临时目录内。夹具以独立输入副本模拟三个预存目录，在构建后和清理后均比较全部目录文件及字节。
3. 既有 CI 安装步骤补齐测试构建所需的 `setuptools>=68` 和 `wheel`。离线 wheel 保持 `--no-build-isolation`，构建及安装禁用索引与 pip 版本检查。构建依赖由 CI 准备，与运行包的依赖合同分开。

## 实测收据

- `C:/Temp/s6a/iqs-r3-proof/red.runner.json` 记录真实 wheel 构建、安装和原 teardown 后三个文件缺失，退出 1。夹具副本已清理。
- `C:/Temp/s6a/iqs3-backend-proof/receipt.json` 记录 pip 已装、setuptools 缺失的独立环境。实际失败为 `Cannot import 'setuptools.build_meta'`。
- `C:/Temp/s6a/iqs-r3-proof/green.xml` 记录真实 wheel 离线安装、预存目录保留、旧新 CLI 输出和退出码一致、隔离导入及缺资源同因拒绝。相关时间规则三份文件共 68 通过，74.18 秒。
- `C:/Temp/s6a/iqs-r3-proof/green.runner.json` 记录无窗启动、实际退出 0 和完整计数。其他验证状态见同目录版本收据。

无真实处理任务或付费请求。双平台托管验收应跑在这一确切候选上。
