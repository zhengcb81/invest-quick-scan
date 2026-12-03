# 进展

旧测试在原 IQS Git 对象和同一 StockWiki/UI 组合产生相同反例。保留现有宿主及其他仓库，读写均在隔离工作树或临时测试数据。此片独立于设置 PR #32。[旧版反例](C:/Temp/s6a/iq-g07-external-baseline.xml)

同一机器、同一两个外部仓，在测试进程临时工作区执行原工作台与真实 StockWiki 桥接。新版业务读取与真实写入反例同时通过，运行约 14 秒。公开反馈继续正常产生 JSONL 和锁。外部仓只提供代码，业务数据均来自测试播种。[定向收据](C:/Temp/s6a/iq-sa-read-out.xml)

独立同级目录包含 VIEW 的实际 847bcbe0 源码和样例，显式 VIEW 与默认同级参数均经过真进程。当前 UI cb11311a、StockWiki 4a1a3bc2 和 IQS 配齐后，启动器整文件 14 通过，零跳过。另由同一 StockWiki 的固定 Git 对象单独复验跨仓读写反例，1 项通过。

实际业务库 data/quick_scan/scan.sqlite 为 204,800 字节。只读查询返回一个原成员，业务库和业务目录全部 SHA 保持原值。公开 pin 后业务库 SHA 为 20acce5575af8cc4998199340b9007f9c512421eeeda08c78bfc49bbd3bebf0f，公开数据同时显示成员已固定、版本加一。StockWiki 正常写出 6 条 quick-scan.dashboard 进出事件和 1 字节锁。[整文件收据](C:/Temp/s6a/iq-sa-read-launcher-suite.xml) [实际文件摘要](C:/Temp/s6a/iq-sa-read-launcher-suite.json) [固定源验收](C:/Temp/s6a/iq-sa-read-exact-stockwiki.xml)

总控复核后，测试先解析临时工作区、业务目录、SQLite 和每个待哈希文件的实际路径并核对归属。播种和写入反例的两个子进程均使用 Windows CREATE_NO_WINDOW。新版定向实际跨仓验收通过，两个替换路径的反例均在读取临时工作区外字节前退出，实测外部读取次数均为零。[定向收据](C:/Temp/s6a/iq-sa-read-workspace-final.xml) [路径反例与进程标志](C:/Temp/s6a/iq-sa-read-workspace-final.json)

2026-12-03，ROOT 将终版 8ba6160effb3a4646630f9b1d0fb76586c52d991 并入 master ad28bb5ae3055511777266304909e2656fecaf83。正式四个 Windows 分片、Ubuntu 全量和覆盖汇总均成功。可选真实外部资源已在本机整文件 14/14、最终定向、两个越界数据反例和固定 StockWiki 版本上分别验收。[已合并 PR](https://github.com/zhengcb81/invest-quick-scan/pull/33) [正式六项](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47192116784) [独立收据](C:/Temp/s6a/iq-sa-read-workspace-final.json)
