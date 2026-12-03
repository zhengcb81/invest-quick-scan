# IQS-G17 离线候选时间提示

源码 ef939da67d4ea549608847eb164ccce7c21f7b62 经独审和双平台 CI 并入 master@2d02909730c1a61223c10d6499dedb507066edaf。[PR](https://github.com/zhengcb81/invest-quick-scan/pull/24) · [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47017587614)

历史收据即使过期，仍可能提供供核对的线索。先向可信校验回调验证来源、语义绑定、签发时序、搜索范围和实际撤回状态。只剩过期时返回 `reuse_with_advisory`，当前确认日期仍为空。旧来源身份版本只在同一主体和完整范围、口径等元数据一致且调用方持有更新版本时附警示。两个提示不会授予执行资格。

口径、币种、实体、字段、来源、期间、as-of、有效撤回、发生失效事件及其他时钟仍各自按既有规则判断。旧 TTL 比对保留原判定，`candidate_only=true`，`production_ready=false`。仅在已登记的候选评估模型下可见新增判定；无启动付费采集或部署服务。

RED 在旧源码复现了 7 项错误分类，并确认 5 项真实负例。独审 1 项额外用例确保外部来源的撤回永远不误记为本主体撤回。Windows 原生 85 项，独立 4 项，正式 CI 6/6；包含离线安装 wheel 的全新进程读取、真实区分撤回和过期以及错误边界排除。临时目录已恢复。

[机器回执](handoff.json)
