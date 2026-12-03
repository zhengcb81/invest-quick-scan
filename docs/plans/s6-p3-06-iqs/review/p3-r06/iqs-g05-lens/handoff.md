# IQS-G05 已注册透镜 ID 验收与发布

此交接关闭 IQS-G05 的 enabled_lenses 子项。通用手动覆盖、G14 风险和题目优先级仍在 P3-06 后续范围。

- 基线 d94ce2da7491e49076b7028d796cc27f5b8067bf 收到合法列表时误调用字典的 items()，公开命令退出 1。由 IQS 路由在产生决定和读取快照时解释显式选择，记录 policy 和 user_requested。重复 ID 只产生一条决定，旧字典和旧决定仍按原记录核验。
- 作者在未提交的工作树交付源码、测试和独立静态审查。源码及测试哈希逐字一致，Git 换行归一后首次候选为 b7dc45b9889a451c6e5c63af0a0d14c3f7880554。本仓只修改路由及对应回归与测试清单，作者的 44 项及 35 子例记录可复用。
- 接收方 Windows 无窗复验 7 项及 6 子例。再从新进程走实际 resolve-route 和 compose-route，裸列表、旧字典和无选择三组均通过。非法类型、非透镜模块和夹带另一模块三组均以各自明确原因退出 2。已生成的决定和题包 56 份文件逐字一致。空工作目录中的离线 wheel 公开 API 通过 resolve、validate 和 compose。
- 首轮 Windows 沙箱临时路径过长，旧夹具复制长哈希文件失败。接收方使用自管短目录按原要求复跑。所有接收方临时测试根都已还原，真实 provider 调用为零。
- 初轮 CI 的两个 Windows 检查同时发现新回归未登记到本仓离线套件。补一条登记后，公开测试计划命令和清单覆盖完整组共 25 项通过。该修复不改已验收的生产源码或透镜回归。
- 最终 2780fae36b6540fea00c5546a7afe0a2e3b767cb 的 Ubuntu、Windows 和覆盖聚合共 6 项通过。已并入 master@37eaaedbc221eb1d55b773a2863494a617cfd233。[PR #20](https://github.com/zhengcb81/invest-quick-scan/pull/20) · [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47000864396)

[机器回执](handoff.json) · [复跑方法](reproducible-method.md)
