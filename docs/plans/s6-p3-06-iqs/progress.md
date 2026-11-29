# S6 P3-06 IQS 进度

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
