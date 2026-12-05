# S6 P3-06 IQS 进度

## GR-01 研究作业切换候选

基线 `ecd82fe4`。隔离候选从原生公开入口登记选中的题目，启动、续跑、封存与交付传递同一批确切的工作引用。历史作业经既有定位读回，不走原审批子进程。移除准备中的代理配置、委托期限、支付授权文件和工作台自身的账单判定。工作进程实际是否执行新费用仍由 StockQA 的本仓账本决定。

离线本机受影响组已通过 400 项，包含新登记、启动后原作业附着、封存、完整交付、排序路由、批次和 CLI。24 项靠外部数据的历史用例未运行。旧权限断言替换为有实际意义的原工作验证和真实进程恢复，原失败包的四项历史恢复在限定范围重新验证通过。生产切换和远端批次由总控在 StockQA 正式发布后验收。

定向真实子进程复验使用隔离的 StockWiki 缓存和 StockQA 候选公开端口。保留 36 题的原题库，登记精确选中的一题，新 IQS 读取原生工作 ID，旧委托、确认、预演文件为零，公开查询前后账本字节一致。独立会员夹具使用 StockWiki 当前公开登记接口。定向结果见 C:/Temp/s6a/gr01-iqs-targeted.xml、C:/Temp/s6a/gr01-iqs-targeted-tail.xml 和 C:/Temp/s6a/gr01-iqs-real-subset.xml。

独审发现 1.1 和 1.2 能力目录仍宣称交互确认，原交付在同实体重配置后也会误取新工作。两版能力及一次真实范围映射复现均为红灯。改为公开原生选择、无派发恢复能力和已冻结的原交付上下文。相关组 78 项、公开接口边界 34 项通过。定向收据为 C:/Temp/s6a/gr01-iqs-review-red.xml、C:/Temp/s6a/gr01-iqs-review-green.xml 和 C:/Temp/s6a/gr01-iqs-review-boundaries.xml。

真实已付组合用例从原账本取两条工作，通过 IQS 公开原作业引用附着两次，启动次数为零。随后从既有停止引用调用 StockQA 封存，零 API 请求，102 笔物理尝试明细逐项相同。仅使用一次性账本和原文输入副本，未读取生产密钥。通过收据 C:/Temp/s6a/gr01-iqs-paid-composition.xml。复现入口是 `tests/test_dashboard_paid_recovery_composition.py`，显式传入历史材料目录 `IQS_SAVED_PUBLICATION_ROOT` 与对应发布源码目录 `IQS_DASHBOARD_TEST_STOCKQA_ROOT`。

## G07 完整设置回环、重启和并发验收

以 436399b833117f608b6ba71b55c3a8680437cd87 为基线，原始探针的 2,185,812 字节、2,200 条完整设置经直接 owner 返回 200 并写出 2,353,692 字节，旧回环返回 413 且没有写入，原小请求返回 200。四个新增公开回归在旧版均失败。[旧版收据](C:/Temp/s6a/iq-g07-setup-red.xml)

源码 a72bc2b6e850d2dd4ca80d98aefc7d39bb87946b 对同一请求返回 200，实际文件 2,353,691 字节，全部注册项和实际文件 SHA 均匹配。另起正式启动进程在独立临时目录打开旧 2,353,692 字节原件，经随机本机端口读回全部 2,200 条，以 2,186,465 字节请求更新标签并验证新版本，另起快照 CLI 导出成功，零模型或供应商调用。[同输入探针](C:/Temp/s6a/iq-g07loop-green.py) [跨进程重启复验](C:/Temp/s6a/iq-g07loop-restart.py)

并发编辑只提交一个同版请求，另一请求返回 stale_setup。已验证恰等于显式文件预算的原字节加 revision 可写回，预算不足、未授权、过期、5,001 条和超时输入均在正确边界拒绝。新增无效原生 JSON 回归先在候选发现替换已发生，再验证错误保留原文件和版本。[原子性反例](C:/Temp/s6a/iq-g07-setup-atomic-red.xml)

Windows 私有无窗相关组 107 通过，4 项外部 UI/VIEW 资源条件用例跳过。初轮四个恢复测试的子进程使用 CP936，统一 PYTHONUTF8、PYTHONIOENCODING 后整组通过。此记录只覆盖同版和临时工作区；正式 CI 与独立验收由总控续记。[最终相关组](C:/Temp/s6a/iq-g07-setup-related-final.xml)

独立检查发现两项首候选问题。现存零字节文件和缺失文件的字节摘要相同，服务冷启动、热重载和替换锁必须同时识别存在状态。原连接只在无进展时超时，持续收到数据超过十秒仍可完成。两个反例在修改前均已复现。修复后经真实端口、虚拟时钟及实际空闲连接核对，5 项定向通过。显式总时限返回 408 与 setup_upload_timeout。原有并发和大文件读取一并复验。[空原件 RED](C:/Temp/s6a/iq-g07-setup-empty-red.xml) [慢传 RED](C:/Temp/s6a/iq-g07-setup-clock-red.xml) [定向 GREEN](C:/Temp/s6a/iq-g07-setup-review-target.xml)

独审在 88df0de6 上另用 1,320,172 字节设置、两个服务同时提交、两个正式启动入口和 16.5 秒持续传输复核，原件、空文件和显式时限的反例均通过。正式 Windows 第三个分片及 Ubuntu 的唯一失败均为启动器新增的两个函数内导入触发 AT-06。原静态检查在本机复现后，这两个无条件依赖已移到模块导入，原检查和基线保留。静态检查、HTTP 和启动器的 65 项独立运行通过。[独审](C:/Temp/s6a/iqmrpf38nz38/independent-iqs.json) [正式失败](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47185610836) [本机 RED](C:/Temp/s6a/iq-g07-setup-imports-red.xml) [本机 GREEN](C:/Temp/s6a/iq-g07-setup-imports-green.xml)

另立工作台跨仓只读夹具切片。旧 IQS 基线 436399b8 搭配 StockWiki 4a1a3bc2 也因新增的运行反馈 JSONL 和锁失败，临时业务库读取前后 SHA 相同。精确业务读取和实际写入反例由独立测试分支复验。[历史反例](C:/Temp/s6a/iq-g07-external-baseline.xml) [定向复验](C:/Temp/s6a/iq-sa-read-out.xml)

#32 已于 2026-12-03 合入 master，合并提交 9aa3de054c3a030f1fdfd2755d06673d3f7cfc5a。最终源码 aa9f3d8e35c1bd2d02fbefa839d269bedf6337d4 的四个 Windows 分片、Ubuntu 全量和 coverage 共六项通过。独立验收另测默认 1,320,172 字节、原大配置读改、并发版本、空原件、显式预算与 16.5 秒持续传输，后续启动器仅调整两项静态导入。[合并 PR](https://github.com/zhengcb81/invest-quick-scan/pull/32) [正式 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47188508650) [独立收据](C:/Temp/s6a/iqmrpf38nz38/independent-iqs.json)

## G07 筛选池页面在实际容量内完整返回

候选 675d7753ff75631d3aff2b7cfe0cacad23f58060 的 177 项本机、清单修正后针对性复验 3 项、1 项独审及正式 CI 6/6 通过，合入 master@4163d24ea0d1c31baef14295546fec1c955cc278。真实 StockWiki 公开调用与同份合成捕获返回 100、1 条，完整复现原 11.9 MB 大页超限和新续页。18,180 条原引用与不具金融资格语义保留。[回执](review/p3-r06/native-pool-page/handoff.json)

## G07 研究线索全量回放发布

候选 a2184c1f3c87386c4633354688681e026510aba4 的 176 项本机、11 项同版独审及正式 CI 6/6 通过，合入 master@21098a8e8e55f14a6c48b37fb51cba2f738ad059。公开研究命令保留分属两个已验证范围的 1,501 条完整线索及原件。回放未增加任何正式证据、供应商请求或数据库写入。[回执](review/p3-r06/full-research-leads/handoff.json)

## G07 完整作业目录发布

75b46f630c24c44c6ae2255ed50d63dd9d3800fe 的 392 项扩展本机测试、63 项精准最终测试、12 项同版独审及正式 CI 6/6 通过，合入 master@232fdf6c76f0df0ecc65758e1c7b2036b04ae89a。公开 CLI 由旧的精确 200 条恢复到 203 条原始工作，复验万条之后的运行、旧游标、插入及真实坏记录。[回执](review/p3-r06/full-owner-job-catalog/handoff.json)

## G16 临时主体原始归属发布

候选 12e129efb504f542d169736592beee23d4432b06 通过本机 143 项和 131 子测、修正导入后 128 项和 61 子测、独审 9 项与正式 CI 6/6，合入 master@5c40fbcec38c1530f435f454c42de3ea9c59d5a5。已见真实合同夹具下旧版 4 条误拒和 2 条正确拒绝。复验两种绑定号、临时身份不变、明确零项历史事实和发布边界。[回执](review/p3-r06/provisional-owner-observation/handoff.json)

## G16 只读历史回答回放发布

005ef755c62196719c0762895718af67f116f67a 的 183 项和 61 子测、独审 10 项以及正式 CI 6/6 通过，合入 master@9e77ef1ee308046c7fe06e796e371c05cdc7f220。已有历史包与零项事实的验证可在不出网时复跑。[回执](review/p3-r06/historical-answer-replay/handoff.json)

## G07 原始观察完整读取发布

候选 27de277be5f416c17cddafaf9f47809bddc0fbba 的 201 项本机、10 项独审、及正式 6/6 CI 通过，合入 master@04b9330a5e1e47c3448b2eb665c9ec6b15909057。三条读命令原样返回 622,132 字节的观察，七条无效控制仍拒绝。[回执](review/p3-r06/full-original-observation/handoff.json)

## G16 零项观察发布

候选 1b786a41c7e0984763c0bfcce21c431b9722e72e 的 130 项和 8 子测、7 项独审及正式 6/6 CI 通过，合入 master@b3a7b2cd21115713341b8134186bdb9d728f1f32。回放公共命令确认有明确覆盖的零项与未披露仍不同。[回执](review/p3-r06/zero-row-fact/handoff.json)

## G17 离线候选时间评估发布

ef939da67d4ea549608847eb164ccce7c21f7b62 的本机 85 项、独立 4 项和正式 6/6 CI 通过，合入 master@2d02909730c1a61223c10d6499dedb507066edaf，仅能给候选提供诊断。旧 TTL 和正式任务无改动。[回执](review/p3-r06/temporal-candidate-advisory/handoff.json)

## G10 只读接收发布

候选 5ebd490186dd6cfd6062672153b8d37cd1922fe2 的 188 项本机、15 项独立和正式 6/6 CI 通过，合入 master@a63f2fbd38e7abf25d8d0c80df3c7d5194991a03。旧版六条兼容信息误拒可重放，完整输入和有效原始引用继续验真。[回执](review/p3-r06/query-reader-extension/handoff.json)

## G08 搜索分页

候选 e41f1b831472aa496ac35bdeb6e02e91901034d1 由精确同版独审和 CI 6/6 验收，合入 master@b286519df6b68341dc9fe3d02d2eebd1ebd28605。实际同条件令牌续页、缓存过期、无令牌、查询切换和配置隔离均通过，真实 StockWiki 公开读取零调用外部供应商。[验收记录](review/p3-r06/result-snapshot-refresh/handoff.md)

## 只读刷新预览验收

候选 e031c51ea854d49675f28fd5fccc42c7be433888 本机 79 项通过，并经独立审查和同版 CI 6/6，合入 master@76710c7efcea8469695ed19ff78cd4f60f729324。14,500 行的原样归档、原 ID、三种历史协议方言及真实不合法输入均复验，零 provider 调用。[验收记录](review/p3-r06/refresh-preview-read/handoff.md)

## 2026-12-03 IQS-G05 已注册透镜

候选 2780fae36b6540fea00c5546a7afe0a2e3b767cb 通过 7 项与 6 子例接收回归、离线 CLI 六组和 wheel 三个公开操作。测试清单登记后的本地验证 25 项通过，正式 CI 6/6，合入 master@37eaaedbc221eb1d55b773a2863494a617cfd233。[回执](review/p3-r06/iqs-g05-lens/handoff.json)

- 固定隔离工作区 C:/Temp/s6a/i36，收据放于 C:/Temp/s6a/i36-proof。已核对 8766 与在途内容恢复分支不属于本卡写范围。
- 已复现两个原生 -I -S 的 ModuleNotFoundError，收据 standalone-red.xml。已改到 IQS 自有时间合同并删除两条死模块路径。
- 固定矩阵记录真实 StockWiki 公共函数的原发布号 51816f59、纯值规则与源文件 LF 哈希。两个政策各用八项结果在无 StockWiki 的真实新进程重现，包括起始钟更早、精确过期、失效优先、保留未知、跨月和秒截断。
- Windows 定向 53 项及 9 项 subtests 全过，按原 CI policy 排除的唯一 owner_assets 用例未在本卡运行。Linux 无依赖同 16 个样本通过。完整 S6 静态扫描与精选迹线均正常，全量发现配置和测试文件清单未改。详细文件见 C:/Temp/s6a/i36-proof，待 ROOT 独审和发布。

托管原架构检查发现 workbench 直接访问 foundation 的内部工作合同。改走现有 versioned capability API，公开同一常量和纯函数，不触发可选 schema 初始化，不改原扫描器。独审通过；真实 Windows standalone 的公开边界、原参考值和静态检查共 109 项通过，另两项 owner-assets 由原独立入口负责。

## P3-06B 工作台请求上下文（进行中）

- 工区为 C:/Temp/s6a/iqs-r3，发布基线 9b956d83739d8ace43777e4c97e3922fa0a6c040，开工时干净。原生产与外包工区单独运行。
- 顶层控制器浅拷贝整个服务，仍共享锁及筛选快照字典。慢读可跨合法配置切换，异常外包和响应断流却按实时配置选取日志目录。先用真实本机 HTTP 断流、事件控制并发和两套临时目录复现后，拆出请求上下文和路由，保留公开线协议和持久作业所有权。

- 真收据 C:/Temp/s6a/iqs-r3-proof/request-red2.xml。已存在同路由的三项通过，合法切换工作区的新增 case 明确因新目录出现旧请求诊断而失败。
- 初次集成发现实体投影移动时的错误导入，已修正。pythonw.exe 父进程导致测试套件的普通 subprocess 初始 stdin 句柄复制报 WinError 50。改用已验证同一隐藏私有控制台内的 python.exe。真实 HTTP、公司链接/结果、异步准备、交付、恢复、CLI 和静态边界 205 通过、24 项原外部夹具缺失跳过。见 request-green2.xml。最终轮次增加配置不可写穿、干净 wheel 的已安装工作台调用与冷读。

- 最终 Windows 原生收据 C:/Temp/s6a/iqs-r3-proof/request-final-win.xml，239 通过，24 个既有外部夹具用例跳过，0 失败，141.29 秒。真正的干净 wheel 在隔离解释器中调用初始 setup 和坏查询，从同一原生反馈公开口冷读 ValueError。并发切换用例从原部署读回原 409 与 TCP 断流，两条记录共享请求标识，新部署零误写。两种配置观察者的嵌套字典修改均无法修改活动配置。离线、无模型请求。

## P3-06B2 独审发现后的修复

- 基线 cf57aae488008b92ad1043a894584aadc3e27f7c。真实本机 HTTP 并发 RED 在 C:/Temp/s6a/iqs-r3-proof/registry-red-full.xml，两例实际复现 status 和隐式/显式选择漂移。
- 定向 Windows GREEN 在 registry-green1.xml。两条 HTTP 场景、新旧登记同时连接仍运行的隔离原生子进程、异步登记和作业退役共 5 例通过。保留原 run_id、原引用字节及一条 launch 记录。原生子进程为本仓测试工具，零外部 API。
- 受影响 Windows 大组 427 通过、24 既有 StockQA 外部夹具跳过。两项旧控制依赖测试调用者偷偷修改已经发布的字典。改用原生接口显式发布意图，原实体与范围冲突检查保留。见 registry-final-win.xml。
- 另用真实异步准备在首次访问执行器前追加登记。旧懒加载会建立两个原生执行器，实际 RED 为 registry-lazy-red.xml。将懒加载执行器持有人本身跨相容配置保留。两个配置仍各自读取冻结包，懒加载只发生一次。
- 最终精确源码的 Windows 104 例全部通过，0 跳过，31.99 秒。覆盖上述原生测试、HTTP、异步准备、原作业参考、公开 CLI 和边界。见 registry-owner-exact-win.xml。提交后交 ROOT 独审及远端双平台 CI。

## P3-06B3 原运行时与托管静态失败

- 安全工作区 C:/Temp/s6a/iqs-r3，基线 9b328e78f3bbd1f6277aa856247148cc5bad7287。新的三路并发案例先冻结旧 GET，再经真实配置接口追加登记，新入口创建受控准备、批次、交付工作。原代码旧接口误报原作业需要核对，见 registry-runtime-owner-red.xml。
- 三路均读回真实原状态与原业务 ID，再次提交都附着原作业。正常准备登记第二次追加仍只使用原执行器、一次准备、一次批派发及一次交付。末尾验证换到新状态根后旧任务仍有独立原记录。早期原生组合 261 项通过，见 registry-runtime-owner-native-suite.xml。
- 旧 PR 工作流 46284862840 的静态失败由同一完整扫描本机复现。父候选和运行时修复候选比较见 registry-runtime-static-comparison.json。之后未调整静态基线、扫描范围和 CI 阈值，真正去掉 18 条失败。真实 TCP reset 四种条件均从原根冷读，旧拒绝和断流共享原 run/attempt；原始请求的数据路径与错误仍保留。源码、四条真实 HTTP、准备和三路状态回归共 16 项通过，见 registry-runtime-and-static-green.xml。
- 最终 Windows 精确源码的工作台、准备、HTTP、评估和静态 167 项通过，32 项因本隔离根缺已明确的相邻仓夹具或前端源码按旧条件跳过。见 C:/Temp/s6a/iqs-r3-proof/registry-runtime-final-native-win.xml。独立空目录安装 wheel，SHA-256 70045ea27dcf91d93c4a2c76b871299e9c5c1ff9c38bd932a98c6a8f260e60e5。在未安装可选 schema 的新解释器，合法原恢复选择、明确于原诊断根的响应、旧 dispatch 返回及 temporal CLI 都通过。收据为 registry-runtime-wheel-final/installed-workbench.json 与 temporal-cli.json。候选交 ROOT 独审与 hosted CI。

## P3-06B4 同刻日志顺序（2026-11-29）

- 精确父版本 `d317f34f2bb5d9a146fec0cdfb0fd4e74d780a1e`。真实 Windows 规划命令写入三条同刻事件，由独立的反馈命令冷读，旧顺序实际读成开始、拒绝和失败。RED 收据为 `C:/Temp/s6a/iqs-r3-proof/clock-order-red.xml`。
- 原生 Windows 定向回归和完整源码原架构 ratchet 共 13 例通过，0 跳过及失败，20.56 秒。验证原耗时、原因引用、退出码、原 run/attempt 和公开字段。收据为 `clock-order-exact.xml` 和同名 `.runner.json`。较宽组合 201 例通过，另两例标为 `owner_assets`，需要本次隔离工区未提供的明确 C06 runtime，按原官方脱机策略不纳入。该次尝试在 `clock-order-win.xml` 保留了两例原始失败。
- 初次版本 `3b22be14` 的托管 Linux 通过。Windows 作业 141427359268 用 Python 3.12.10 执行，2 项日志排序失败、2392 项通过、848 子测试通过。新隔离工区同时冻结 UTC 与旧 `monotonic_ns`，并覆盖高精度计数同刻。两条真实 CLI 都复现旧逆序，见 `iqs-coarse-clock-red.xml`。修复及最终回归在 B5 同一候选中交接。

## P3-06B5 传输及交付所有权（2026-11-29）

- 独立工区 `C:/Temp/s6a/iqs-dr` 从 `3b22be1456cdf6ed8c3ad95c2d112317d70571df` 开始。RED 为 `C:/Temp/s6a/iqs-r3-proof/iqs-delivery-http-red.xml`。实际拒绝在原根，随后断流错误被写入替换根。真实准备 HTTP 追加登记后，原交付重复构造执行器。
- 正式 Windows 脱机标记下，217 项通过、0 失败、0 跳过，24 项由既有 `owner_assets` 标记排除，38.56 秒。覆盖原拒绝与响应写失败共享 run/attempt、后续独立错误在新根、原生交付首交及 Dashboard 统一作业恢复、现有历史和幂等兼容、完整源码 ratchet。原任务期间一个执行运行时、无新增扫描和模型请求。收据为 `iqs-delivery-http-exact.xml` 及同名 `.runner.json`。
- 较早的组合结果 215 项通过，旧停靠测试的内部 `_launch` 假对象签名漏接新的原作业调度上下文。测试改为真正捕获并重放原工作线程入口，原终态字节、不再派发等断言均保留。候选交 ROOT 独审及同版双平台 CI。
- B4 时钟修订及 B5 的精确合并源码在 Windows 无窗执行 290 项，0 失败、0 跳过，24 项执行原脱机范围的标记过滤，92.72 秒。两条同钟用例返回正确顺序，历史轮转日志原字节仍可冷读，之前的真实 HTTP、交付和完整架构扫描一并通过。最终收据为 `C:/Temp/s6a/iqs-r3-proof/iqs-delivery-clock-final.xml` 及同名 `.runner.json`。

## P3-06B6 工作台快照入口验收

- 基线 57dfa057f905fa2fedbebf9c871bc4923e152d0e。独立工区 C:/Temp/s6a/iqss。原生红测分别复现旧模块被替换和导出加载 DashboardService，见 C:/Temp/s6a/iqss-proof/native-red-final.xml。两个兼容文件现在各自保留真实模块对象；项目中这类替换从 143 个降到 141 个。
- 旧文件的默认资料根、计划零写、显式输出和问题库从原文件加载全部复验。57 项本机源码、架构和实际 CLI/F4 用例通过，见 source-final.xml。原构建的洁净 wheel 33 项通过，包含既有 iqs-temporal-assess，见 temporal-existing.xml。
- 初步洁净环境中的整套工作台快照仍依赖源码目录。wheel-final.xml 保留真实 jsonschema 缺失错误。冻结问题契约还在导入时从 REPO_ROOT 读取 schema，后续应将依赖和资源的归属一次解决，再验新 console 命令与早期错误的日志根。本切片仅完成原文件和内部读取边界。没有正式启动、下载、付费或部署。


## P3-06B7 安装后的快照契约（2026-11-29）

- 基线 95a062f93c5ddfd0cb347bca3709d92150de7ba9。隔离工区 C:/Temp/s6a/iqsp。真实基线 wheel 在已有依赖后仍报 FileNotFoundError，缺少问题模块 schema。原始收据为 C:/Temp/s6a/iqsp-proof/native-red-after-dependency.runner.json。
- 构建后 wheel SHA-256 为 584b3a2041b0b61a1b7b09c2a2055bc3983b0b441232dc6beb9016da21a5f6ca。在全新 CPython 3.13 环境用本机已缓存的固定版本 wheel 离线安装 workbench extra。安装模块用隔离模式从空目录执行，明确传入临时资料根、配置与输出。计划无写入，实际快照和原文件入口除两处生成时间外完整一致，共 48 模块、222 问题。模型和网络调用为零，未产生默认状态库。收据为 green-install.runner.json、green-installed-plan.runner.json、green-installed-snapshot.runner.json、green-source-file.runner.json、green-compare-full.runner.json。
- Windows 无窗组合通过 140 项与 72 子测试，87.01 秒。保留原 temporal 命令、已存在的工作台快照流程及静态边界校验。新测试从真实安装检查全部 47 个内建资源的文件名和 SHA-256。收据为 schema-tests-exact.xml 及同名 .runner.json。候选交 ROOT 独审及同版 CI。


## P3-06B8 问题库入口（2026-11-29）

- 精确基线 abd9aeec7b41e68c4a96d834c0f9b451e2fa5e9d，独立工区 C:/Temp/s6a/iqsq。原生 RED 从两个独立解释器复现 question_sets 和 routing 各自替换模块对象。旧 compose 命令在同一组红测仍成功。收据为 C:/Temp/s6a/iqsq-proof/questions-owner-red-separate.xml。
- 替换式入口从 141 降至 129，十个仅测试用的文件已删除，原 compose 命令和面向 StockQA 的路由路径静态保留。
- StockQA 精确版本 9f78c289a8a764d7dddab1f0fc4d94dc1aee8695 的四个真实公开 JSON 生产者与消费者组合通过。收据为 questions-stockqa-wire.xml。使用模拟 HTTP 和原持久化逻辑，无真实搜索或模型费用。
- 只读恢复和语义回归 70 项通过，重放保留原执行与状态。首轮因未配置真实本地 Agent Runtime 夹具根失败两项，已通过显式指定同一个既有模块路径复验，没有改产品逻辑或跳过测试。收据为 questions-owner-replay-native.xml。
- 最终定向源码、兼容调用和原静态边界共同通过 39 项、54 子测试，28.23 秒。另原冻结事实题投影通过。收据为 question-b8-final.xml、questions-assessment-fact-native.xml 和 questions-alias-inventory.json。
- 扩大范围的旧测试组在本机无窗运行器达到时限，无可采信的完成收据。依照原 CI 范围交同版双平台复验，未改动测试选择或旧门禁。


## P3-06B9 工作台兼容入口（2026-11-29）

- 已发布基线 5c497e87e89a0638593b0ccc18cb8519403033df，候选在 C:/Temp/s6a/iqwb。批量盘点和前后映射分别为 C:/Temp/s6a/iqwb-proof/all-129-alias-references.json 与 workbench-migration-inventory.json。替换数由 129 降至 103。工作台本轮静态收敛七个公开文件，删去十九个测试别名，保留一个外仓私有补丁依赖。
- 原 Windows 独立进程实际执行三个旧帮助命令，并分别验证五个旧文件加载时替换模块对象。原 RED 为 workbench-entrypoints-red.xml。公开路由、原工作进程拒绝与架构 105 项通过，6 项依原标记排除。原作业和恢复、导入投递以及 owner 复验 145 项通过，16 项依原标记排除。真实离线 wheel 与现有 temporal、工作台接口及内建资产验证 34 项通过。
- 对 28 个导入迁移的文件单独收集时，首个测试暴露偶然的 scripts 导入顺序。配置明确源码包所在路径后，实际收集 832 项，81 项仅按原来的 owner_assets 或 live 条件排除，无收集错误。收据 workbench-owner-collection-green.runner.json。
- Dashboard 精确版本 fd4d62d0043ff74481a60be44bcfc660f6c701f7 的原 C1 测试通过。原 Dashboard 实际适配器通过开在临时回环端口的 IQS 公开 HTTP 访问 StockWiki d80422c1170729f851d16d92aed8e5ff56bfdcbf 的真实公开存储。只创建临时空公司池，重复成员请求返回原回执，无供应商或正式服务。见 workbench-dashboard-cross.xml 和 dashboard-cross-revisions.json。
- 最终定点源码的原兼容入口、原工作进程拒绝、测试清单和原静态扫描共 14 项通过。见 workbench-final-contracts.xml。最终别名全量差异见 workbench-final-alias-delta.json。

首轮正式 Linux 复现 6 个交付归档强停用例。嵌入的原生子进程仍按旧模块对象导入，并依赖外围 PYTHONPATH。修正版从实际被测的 IQS 包确认自己的包根，在同一清理环境导入真正的工作台 owner。6 个原强停时点及 10 条工作台公开入口通过，原 exit 17、原路径存在和再次运行的字节断言均保留。C:/Temp/s6a/iqs-b9-exact-owner-child.xml。

## P3-06B10 运维工具入口（2026-11-29）

- 精确父版本 2678a09bbd5275e63774debf4171274fa803a524，隔离工区 C:/Temp/s6a/iqtool。复现六个旧入口动态替换模块。与此同时身份版本和 README 的测试规划命令通过。收据 tools-owner-red-exact.xml。共将 29 个实际命令改为静态入口，从本仓测试中迁移 20 个文件的调用并删除一个测试专用别名。替换由 103 降至 73，前后映射见 tool-entries-inventory.json。
- 切片还复现身份验证器在空环境 wheel 安装 workbench extra 后返回 validator_unavailable，见 identity-installed-red.runner.json。真实资源错误及普通输入错误的区别另由 identity-resource-source-red.xml 留证。修复后，现有文件命令和全新安装的本仓 owner 对同一真实有效夹具返回逐字节一致的 2.2.0 结果。wheel SHA-256 为 797cb79cb584e180b3c46fce2c65f4ed60a0e320c13d55466fded13c09014b22，见 identity-wheel-equivalence.json。
- 定向 Windows 验证通过入口与架构 54 项及 4 子测试、原路由和诊断 45 项、StockWiki d80422c1170729f851d16d92aed8e5ff56bfdcbf 的真实公开导出与 IQS 原命令组合 18 项。收据为 tools-final-entrypoints-and-decoupling.xml、tools-final-jobs-and-evidence.xml、tools-final-stockwiki-identity.xml。迁移后的定向源码组收集 446 项，原 owner_assets 标记排除 2 项。大范围混合组曾达到本机无窗时限，未据此宣称全量验收，交同版 CI。全部个人本机收据在 C:/Temp/s6a/iqtool-proof，本轮无正式服务、外部供应商、付费或部署。


## P3-06B11 查询与原刷新记录（2026-11-29）

- 汇合同版 461a516 在 Windows 和 Linux 均暴露 AT-06，确认为查询和刷新在函数内选择导入本仓验证器。原文件命令统一先由同一个轻量参数解析 owner 解析，再交明确的执行入口。可导入兼容入口仍转发原 owner，保持 API、schema 和机器回复。原拒绝路径只记录一次 F4 回告，通过同一个公开冷读入口取回原始 SystemExit。C:/Temp/s6a/iqfix-proof/at06-red.xml 留存原失败，at06-query-refresh-cold-read.xml 中原静态扫描和定点原生验证 127 项通过。待总控用同版双平台完整 CI 验收。

- 精确父源码为 c07cbd2154a3bba85a29e8276dcf59c3e87176de，独立工区 C:/Temp/s6a/iqry。把 16 处替换式模块降到零，全仓由 73 降到 57。五个真实调用面静态保留，11 个仅有内部调用的旧别名移除。11 个本仓测试文件转向原 owner。见 C:/Temp/s6a/iqry-proof/query-entries-inventory.json。
- 七条真实进程先失败。五条观察旧入口替换 native module，两条观察帮助还未解析就进入验证器。干净 wheel 在固定 workbench 依赖装齐后，旧查询和刷新依然真实找不到 schema。迁移内建资源同一 owner 后，原查询能力与原刷新冻结记录在源码文件和空目录安装包产生逐字节一致回应。两个验证回执均无 API 调用、数据库写入或许可授权。见 query-entry-and-lazy-help-red.xml、query-installed-schema-red.runner.json、refresh-installed-schema-red.runner.json、query-combo-wheel-equivalence.json。组合 wheel SHA-256 为 20b37c469443ce43b657526b7032c3a002d5d8b9809540d45395b7e9a13ff66e。
- Windows 定向查询、历史刷新和架构 146 项及 4 子测试通过。facts、vendor、真实 CLI 及拒绝日志 129 项通过。独立 W15 修复 71fcd5d4f5b7a08dab23eedf4f782b82d6d09b76 后原 producer 验证 1 项和主路径回归 14 项及 4 子测试通过。收据 query-refresh-root-green.xml、query-facts-vendor-runtime-exact.xml、w15-offline-bundle-explicit-root-green.xml、w15-compose-regression.xml。
- StockWiki d80422c1170729f851d16d92aed8e5ff56bfdcbf 的原查询与刷新 Python 公共客户端经真实子进程调用 IQS 文件，结果和原请求相符，临时请求零残留。StockQA 9f78c289a8a764d7dddab1f0fc4d94dc1aee8695 的旧组合先暴露 W15 兼容问题，修好后在过时的成员写接口被拒。在 proof 中复制测试，仅改用 SW 当前成员请求和幂等键，成功完成原公开查询、预览及无交互拒绝。全场组合在本机时限停止。用已生成的原 preview 和临时合成确认完成真正的 StockQA paid_response_recovery 到 StockWiki 和 IQS 的原 refresh 命令，返回同一请求、确认、预览和 owner 状态，六个数据库字节不变、零 API、零执行登记或派发。收据 stockwiki-direct-public-query-refresh.runner.json、stockqa-native-frozen-prefix-continuation.runner.json。两家外仓未改源码。
- 新独立工区初次 checkout 超时。按冻结 Git blobs 只补缺失文件，重验 48 个历史发布文件的原 CRLF SHA。Git 复核 schemas 和 questions 源码差分为空。收据 quarantine-index-metadata-reverified.runner.json。所有测试使用已验证无窗的 Windows 运行器。总控继续同版 CI 和发布。


## Windows CI 运行时限

正式查询候选的 Ubuntu 已通过，Windows 于 20:41:23 启动，20:56:29 在 15 分钟作业时限取消，未取得完整执行收据。按现有 pytest 清单把 Windows 执行拆成四组，清单每平台仍完整采集一次。原 AT-12 以同版执行记录的合计核对覆盖，分组 fixture 实际执行每项恰好一次，故意去掉一组仍会触发缺项。原架构测试保持。
## P3-06B12 执行边界与原诊断（2026-11-29）

- 组合原静态检查复现了执行能力模块与草案扫描命令之间的一处 AT-06。能力发现删除本批尚未发布且无实际消费者的 scan_main 代理。现有 thin_scan.py 继续调用实际扫描 owner，真实帮助和直接 Python 入口仍可运行。C:/Temp/s6a/iqfx2-proof/b12-b11-static-execution.xml 留存同版组合验证。待总控双平台 CI。

- 父版本 09810d30907090bed9586e699a04ed747760d019，工区 C:/Temp/s6a/iqex，正常短工区初始化。执行组 15 处模块替换降至零，全仓由 57 降至 42。13 个原命令文件和一个 StockQA 使用的任务接口继续可用，删除仅内部使用的 shared_company_ports 平铺别名。16 个本仓调用文件迁到原 owner。证据 C:/Temp/s6a/iqex-proof/execution-entries-inventory.json。
- 初始九个原生 RED 记录旧入口替换、提前加载、真实本机错误未记 F4。最终真实套接字收一条 GET 后关闭，由旧入口重放同样失败，旧版本无 F4。新版本 9 个定向用例通过，保留原 iqs-job/1 报文和退出码，公开冷读路径获取同一 run/attempt 的唯一 RemoteDisconnected。见 execution-owner-native-red.xml、execution-owner-original-tcp-red.xml、execution-owner-exact-cold-replay.xml。
- 既有搜索、执行、版本和 subject 85 项通过。主路径 Windows 组的 53 项及 4 子测试通过，另一个新增用例起初填错公开反馈文件名，已在最终确定性回归组全绿。常态跨模型恢复的旧 owner 测试起初把内部模块文件当作 CLI，改走原脚本后 5 项通过，包括原已保存回复重放零新调用。收据 execution-owner-existing-companions.xml、execution-owner-public-native.xml、execution-original-engine-recovery-final.xml。
- Dashboard 4e7139dafcd225f1813fe97c9d4a43ca9bfe349a 的真实公共 adapter 经过原文件和临时 TCP，恢复同一作业，同键启动一次、检查一次。StockWiki d80422c1170729f851d16d92aed8e5ff56bfdcbf 的公共 subject 客户端经原文件读回原请求和收据，零临时请求残留。StockQA 9f78c289a8a764d7dddab1f0fc4d94dc1aee8695 生产组合入口按已配置真实 companion 加载原引擎、核对版本及操作，旧任务文件仍返回真正工厂。全部无外部调用或费用。收据 execution-dashboard-public-wire.runner.json、execution-stockwiki-original-subject-file.runner.json、execution-stockqa-declared-ports.runner.json。
- wheel 为 4d504fc6d0fe3a629bc2c8ba5c2263836e2b5df885fa63193897373cf313c967。未安装可选依赖时真实能力发现和帮助成功、能力与旧文件输出逐字节一致。用已缓存可选依赖和隔离的合成环境变量值，源码与已安装的 search exposure 离线校验输出完全相同。收据 execution-installed-capability-equivalence.json、execution-search-contract-wheel-equivalence.json。验证过程采用私有无窗进程树。

## P3-06B13 实验命令、离线回看与工作台诊断（2026-11-29）

- 精确父版本 9077d4abcf47e5397bb943cdd8184a8df5dcb643，独立工区 C:/Temp/s6a/iqz。旧运行模块替换由 42 降至 23。18 个旧命令保留原文件和执行行为，一个内部测试入口移除。完整实际消费者和退出路线见 [退出表](alias-exit-map.md)，机读证据为 C:/Temp/s6a/iqz-proof/workbench-experiment-inventory.json。
- 真正旧命令测试初始 7 条失败。实际 HTTP 诊断、不同部署配置和空配置问题留在已有 request context，直接使用 Providers 所属的配置读取。原 applicability 文件拒绝保持 exit 3，CLI 冷读从 F4 取回原 FileNotFoundError，只有一次稳定回告。收据为 workbench-experiments-real-red.xml、experiment-native-f4-input-red.xml、workbench-provider-nonobject-red.xml、b13-all-touched-owner-paths.xml。
- 历史 B01 离线报告最初在已安装环境因读取现场模型配置而失败，见 workbench-experiment-installed-historical-red.runner.json。移除 import 的配置依赖后，源码文件和空环境 wheel 对同一个历史归档得出一致结果，仅新报告生成时间不同。八个原归档文件哈希核对成功。预算保留历史 410 次模型请求、48 次搜索和 $4.869098 上界，本轮零新调用和费用。wheel 同时在空根跑通 Workbench 的诊断，零网络和 API。见 b13-static-wheel-and-historical-archive.json。
- 不改静态扫描和基线。隔离确认本批相对原 B12 不新增静态发现，见 b13-static-baseline-delta-final.runner.json。原 B11/B12 待组合修复分别见 C:/Temp/s6a/iqfix-proof/at06-query-refresh-cold-read.xml、C:/Temp/s6a/iqfx2-proof/b12-b11-static-execution.xml。总控负责同版组合与双平台 CI。

## P3-06B14 验收、模型配置和工作台设置（2026-11-29）

- 父提交 c9ba5d9d4822468397009402d4534a325c326672。独立工区 C:/Temp/s6a/iqb14，收据目录 C:/Temp/s6a/iqb14-proof。六个真实入口动态替换和两个实例交错保存共 7 RED，未修改的原静态扫描当时通过。初次修复后同组 8 项通过，见 b14-native-red.xml 与 b14-early-unchanged-scan.xml。11 处替换消除，全仓由 23 降到 12，保留六个公开字面命令。消除 handoff validator 内已登记的一处延迟本仓导入。
- Workbench 原有 HTTP、部署、准备、执行、Owner Job 和工作台边界组合 297 项通过。另两项失败捕获到原付费恢复 JSON 被系统 GBK 解码。仅补测试显式的原始 UTF-8 编码后，原四种恢复和设置竞争共 5 项均通过。收据 b14-workbench-runtime.xml、b14-native-paid-recovery-locale.xml。原样保留真实恢复和零新发送断言。
- 已安装 B13 真实模型策略命令缺仓外 schema，出口 2。新 wheel 在独立空目录和旧文件对同一原模板输出逐字节一致。wheel SHA 7402921bf85f422eb1b019c4d50fa698e34aeb4766d1fcf7de81b955afe421bf。见 b14-model-policy-b13-wheel-red.runner.json 和 b14-model-policy-wheel-proof.json。
- 选择包含历史 G0 全树计算和多个临时 Git 仓库的混合组遇到本机短进程截止。分成实际验收及 provider 诊断两组，保留原完整范围交总控的同版双平台 CI。无正式部署、无付费、未改历史模型和归档绑定。
- 分组最终通过验收和 StockWiki 原冻结回放 45 项、模型和 F4 原传输及原引用证据 60 项。收据 b14-native-acceptance-contracts.xml 和 b14-native-providers-and-owner-replay.xml。

## P3-06B15 Foundation 与真正的子进程依赖（2026-11-29）

- 父版本 adede54bba7a280e97b083552d0496009390bfc2，独立工区 C:/Temp/s6a/iqb15。原生三项初始失败（纯底层加载 schema、对象替换、owner 缺显式依赖），修后与原静态扫描共四项通过。收据 C:/Temp/s6a/iqb15-proof/b15-native-red.xml、b15-final-unchanged-scanner.xml。
- 动态替换 12 降至 4。六个内部平铺文件移除，两条兼容文件静态化，25 个本仓测试改直接 owner。原冻结档案和公开验证 34 项通过，见 b15-archival-bindings-frozen.xml。
- Workbench 现有组合 153 个通过。另两个 B12 前写的测试仍补丁到已经静态化的脚本，迁真实执行 owner 后，原两个案例及本节点定向共 4 项通过。总控组合也同步了同样修改。见 b15-workbench-protocol-and-f4.xml、b15-native-engine-test-existing-contract.xml。
- 真实 StockQA 公开 cold/warm 工程夹具 2 项通过并生成原生账本。IQS preflight 对存在回执返回 0，对不存在返回 1 和 search_receipt_not_found。账本 SHA 不变，零新调用。见 stockqa-original-external-cold-warm.xml 和 b15-preflight-native-positive-negative.json。
- 新 wheel SHA e4ca874f1913c8ac2d37042bf59c2f06693d045f832445c451cc39600ccb56e2。空目录无 extras 可以验证规范哈希和现有 temporal 帮助。离线安装锁定 extras 后，旧搜索回执文件和安装版返回逐字节相同验收结果。见 b15-installed-foundation-proof.json。
- 历史 registry 混合组达到本机单进程限额。已拆分定点组，保留完整 CI。实测剩余尺寸、动态/延迟导入和缺项入口见 b15-measurable-p3-gaps.json。

## P3-06B16 观察预检原搜索命令组合（2026-11-29）

- 父版本 21570fce19607403f86d357992df9d5cd54131d5，工区 C:/Temp/s6a/iqb16。阻断真实 sqlite3 导入后，原文件命令对只用提供证据的普通输入和其它 wire 格式均失败。隔离到 StockQA 公共查询后，原 scanner、原文件行为、最小替身和 F4 原因冷读 13 项通过。见 C:/Temp/s6a/iqb16-proof/b16-observation-preflight-native-red.xml、b16-unchanged-scan-and-f4.xml。
- 对 StockQA a4c3d561421c30da23d8404af265c2030ddb788f 构建已验证 SHA ef4a4d2e866f8c38cef22bbdeca6be9a28ad17e90e4c6ff226a976b19be4a8e5 的 wheel。在空目录运行实际安装命令和 IQS 原文件，原存在回执 exit 0，缺失 exit 1，账本不可用单独 exit 1 并返回可冷读 F4 引用。旧工程账本 SHA 及 mtime 不变，原预算 2 条及实际 13,000 micros 保持，无真实新外部调用和费用。见 b16-real-stockqa-cli-acceptance.json。
- 以已存的 StockQA 真实工程测试两种 C06 外部上下文出站记录复验 portable 预检适用范围，见 stockqa-context-use-native-frozen-c06.xml 与 b16-observation-real-receipt-namespaces.json。两条均为 compact，原不适用的观察不再被二次误报回执缺失。未宣称验证完整 1.2.0 的现代 EXTUSE；需要原 owner 样本和回执关系的独立证据。

## P3-06B17 已安装命令和真正的离线动作（2026-11-29）

- 父提交 dee0a891ea8008efaaedd5d0c88d3a50e795b821，隔离工区 C:/Temp/s6a/iqb17。两项原生 RED 证明 wheel 缺四个目标命令、无实时模型配置的旧 dry-run 失败。报告 C:/Temp/s6a/iqb17-proof/b17-native-and-installed-console-entry-red.xml。
- 实装 wheel SHA 5317b9d28cd255534890c7a35ddd20e490509a43e0eea611e8416f0e98a4a1d2。新的四个入口和原 temporal 五个帮助通过。Workbench 打印真正启动计划，不启动服务，不执行数据根内同名脚本；snapshot 写出题库/版本，未连接 owner 的 roster 保持 unavailable；draft 实际生成一题、零搜索/模型/费用；query 能力返回验证通过、零 API 和写库。实装从没有源码及 PYTHONPATH 的空目录执行，本轮零实际付费。证据 b17-native-installed-console-report.json。
- 既有测试复用同一个 wheel fixture 证明四个发行包命令存在，避免重复构建。原边界与定向测试 b17-package-and-native-final.xml，正式同版双平台 CI 由 ROOT 继续。

## B18 · 工作台原作业恢复账本

- 基线为 B17 的 338c5dc106cf177c613743c3307e408bce0a85eb，隔离工区为 C:/Temp/s6a/iqb18。
- Windows RED [测试收据](C:/Temp/s6a/iqb18-proof/b18-reconcile-provenance-red.xml) 一项失败。只做过核查的原作业渠道正常，另一个只借错位副本的作业被误判成功。
- Windows 原 Job Facade、真实回环 HTTP 和未改的边界套件 [测试收据](C:/Temp/s6a/iqb18-proof/b18-recovery-native-green.xml) 通过 86 项。验证原并发锁、未知动作持久化及同键回放。HTTP 使用一次性本机端口与隔离配置。
- 仍保留已冻结的三个实验绑定和 StockQA 旧夹具使用的工作台别名。这里没有修改主线或部署。等待 ROOT 组合和双平台同版验收。

## B19 · 原交付协议的单一所有者（2026-11-30）

- 隔离工区 `C:/Temp/s6a/iq-dl` 起点 `9c6de473f7faa35fbfe17eba08f647975858d806`。两条独立的无网进程测试在旧版确认 receiver 绑定和 ACK 处理必须加载较大的执行网关，交付模块自身无法调用这两个操作。测试阻断执行网关导入，仍用真实本机进程交换公开 StockQA 协议，断言原账本字节、工作项和零费用。 [RED](C:/Temp/s6a/iqdl-red.xml)
- 将绑定、确认、行匹配和响应验证与既有交付读取归同一 owner。执行网关对原调用者保留入口，依赖单向，沿同一 transport 保留原错误诊断。不改变请求或回执协议。原生进程、公开合同和包边界 45 项通过。使用已发布 StockQA 原生账本的绑定、精确 ACK 回放和缺库零创建两项通过。更宽本机组合到墙钟限额，未记作通过。 [定向](C:/Temp/s6a/iqdl-green.xml) · [原生联合](C:/Temp/s6a/iqdl-two.xml)
- 历史实验绑定、StockQA 旧夹具和其他 Workbench 域仍按 P3-06 的退出表接续。

## B20 · 静态公开入口与原冻结输入（2026-11-30）

- 基线 a57d7e62250c524442d900b22693fe494fda171c。原三份历史登记分别有 922、956、957 个锁定路径，本地各有 28 个清理掉的 Python 生成缓存。实际只读预检此前均因缺缓存停止。仅当非绑定角色的缺失缓存有登记的对应源码时允许重新读取，源码、真实依赖、现有缓存及登记哈希仍按原值逐字校验。用原登记完成各 12 个 case 的只读预检，零网络或落盘。
- 三个历史文件保留原公开调用并从真实所有者静态导出。每个文件和包内所有者保有独立模块身份。实验仍按原冻结清单加载实物路径，本仓需要注入问库的测试直接定位真实 owner。替换模块对象从 4 降至 1，余 Dashboard 与 StockQA 原跨仓夹具。
- 原生隔离的 4 条 RED、28 条定向和架构、3 条实际问库/源归属用例。宽组曾达墙钟限额，已按实际受影响行为复验。第一次将实验延迟绑定换成本地包会失去历史选择并触发原静态规则，终版保留原冻结选择。 [缓存反例](C:/Temp/s6a/iqarc-red.xml) · [模块反例](C:/Temp/s6a/iqstatic-red.xml) · [主组](C:/Temp/s6a/iqstatic-owner-final.xml) · [问库组合](C:/Temp/s6a/iqstatic-owners.xml)

- 独审发现大小写相近的不同源码可能被误认为缺失缓存的来源。真实反例先失败，现使用清单的精确逻辑路径验证派生关系，重复和必需资源检查保留。终版 16 项实验与原入口回归通过，独审复核通过。 [RED](C:/Temp/s6a/iq-case-red.xml) · [终版](C:/Temp/s6a/iq-case-green.xml)

## B21 · 原批次目录和单次状态读取

- 历史归档 e0792e9 已在 StockQA 发布原作业绑定之后推入 master。正式 Windows 四分片、Ubuntu 和覆盖汇总共六项通过。[正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46516736517)
- 原设计用全目录扫描查一个批次，另一个文件损坏即可拒绝正常历史批。公开 get 真实文件用例先复现，存储 owner 现在按批 ID 读取并验证原 JSON，错误保留原文件读取原因。调度 start 与实际派发仍检视全部相关活动，保持既有重复保护，无网络或真实费用。
- 原批次断电、写入冲突、状态恢复和架构测试 131 项通过。两处注入写入失败的原用例已经接到实际文件 owner。独审确认真实情况与原字节一致。[RED](C:/Temp/s6a/iq-batch-record-red.xml) · [定向复验](C:/Temp/s6a/iq-batch-record-exact.xml)

## PR #17 修复精确测试接线

在官方 `d4eb4059f896f3d1df68da97901a4e8ba5ef29f4` 日志中核对 Windows 0、1、2 合计五个失败，Ubuntu 完整运行也出现同样的五个失败。两个根因在本地 RED 已复现。官方离线入口受影响快速组 98 项通过，原工具命令组 8 项通过，均零失败及跳过，隔离测试根恢复。C06 使用的 IQS 运行源码保留同一字节。[官方原运行](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46741981090) · [本地 RED](C:/Temp/s6a/iq-rf-ci-proof/red.xml) · [快速组收据](C:/Temp/s6a/iq-rf-ci-proof/affected-receipt.json) · [工具命令收据](C:/Temp/s6a/iq-rf-ci-proof/entrypoint-receipt.json)

## 2026-12-04 验证规则同步

记录本仓定向入口、原作业与交付公开回归、双平台发布和回执复用规则。当前自动选择方式沿用已发布工作流。GR-01 IQS 最终候选仍留在已推送的独立分支，正式切换顺序沿用总控。 [本仓规则](task_plan.md#2026-12-04-定向回归与发布批次) · [GR-01 候选](https://github.com/zhengcb81/invest-quick-scan/commit/1b498486d909b8c97857770df7dcc699794bf2c8)
