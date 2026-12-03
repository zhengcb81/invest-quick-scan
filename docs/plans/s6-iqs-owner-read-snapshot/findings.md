# 发现

IQS 原版 436399b833117f608b6ba71b55c3a8680437cd87 与工作台设置候选，在配合 StockWiki 4a1a3bc286e5a75399f0e38e3baf372cdb362b39 时都因全工作区文件断言失败。临时业务库 SHA 原样，增加的两个文件为运行诊断 runtime-events.jsonl 与锁。StockWiki 的公开 universe_list 给出原成员、数量和网络/模型计数，fixture 的真实 QuickScanStore 提供数据库路径。

测试现在从实际 StockWiki WorkspacePaths 和 QuickScanStore 取得业务目录与 SQLite 路径，对其中全部文件按路径和 SHA-256 比较。经真实工作台的 GET /api/product/universe 读取成员并逐字段匹配播种结果，核实总数和网络、模型计数。公开 set_member_pin 只改测试目录中的一名成员，第二次读到固定状态及递增的版本，SQLite 原件的 SHA 也发生变化。
