# S6 P3-06 IQS 进度

- 固定隔离工作区 C:/Temp/s6a/i36，收据放于 C:/Temp/s6a/i36-proof。已核对 8766 与在途内容恢复分支不属于本卡写范围。
- 已复现两个原生 -I -S 的 ModuleNotFoundError，收据 standalone-red.xml。已改到 IQS 自有时间合同并删除两条死模块路径。
- 固定矩阵记录真实 StockWiki 公共函数的原发布号 51816f59、纯值规则与源文件 LF 哈希。两个政策各用八项结果在无 StockWiki 的真实新进程重现，包括起始钟更早、精确过期、失效优先、保留未知、跨月和秒截断。
- Windows 定向 53 项及 9 项 subtests 全过，按原 CI policy 排除的唯一 owner_assets 用例未在本卡运行。Linux 无依赖同 16 个样本通过。完整 S6 静态扫描与精选迹线均正常，全量发现配置和测试文件清单未改。详细文件见 C:/Temp/s6a/i36-proof，待 ROOT 独审和发布。

托管原架构检查发现 workbench 直接访问 foundation 的内部工作合同。改走现有 versioned capability API，公开同一常量和纯函数，不触发可选 schema 初始化，不改原扫描器。独审通过；真实 Windows standalone 的公开边界、原参考值和静态检查共 109 项通过，另两项 owner-assets 由原独立入口负责。
