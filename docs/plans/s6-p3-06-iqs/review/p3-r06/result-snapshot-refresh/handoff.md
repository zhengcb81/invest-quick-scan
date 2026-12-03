# IQS-G08 结果快照过期后的公开分页验收

源码 e41f1b831472aa496ac35bdeb6e02e91901034d1 已验收并入 master@b286519df6b68341dc9fe3d02d2eebd1ebd28605。[PR](https://github.com/zhengcb81/invest-quick-scan/pull/22) · [双平台正式 CI 6/6](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47009889905)

IQS 的 GET /api/product/results 使用原 owner 搜索。令牌只在捕获的配置和相同查询指纹内复用。旧版把无令牌翻页、15 分钟空闲到期、换查询和换配置一律当作 409。令牌是有期限的排序缓存，这些情况不妨碍用本次原条件重新查询。

在缓存未命中时，这条只读路径按原请求发送查询文本、市场等过滤条件、条件组合、视图、页大小和 offset。以当前 owner 数据返回一页，用新令牌和 snapshot_refreshed=true 明示分页基准变化。合并多页的消费者可据此清空旧页或回第一页。正常令牌仍返回相同排序和令牌，既有 refresh_recommended 信号继续表达 owner 发现的新数据。原进程内的 15 分钟空闲期限和 128 份容量照常工作。

基线有四条实测误拒和单独验证的无令牌 409。候选的实际 HTTP 组 45 项通过。另运行 IQS 回环监听和 StockWiki 4a1a3bc286e5a75399f0e38e3baf372cdb362b39 的真实公开本地 CLI，隔离身份库含两个独立主体，从五次请求读回首次、续页、过期、条件变化和无令牌结果，未进入执行网关，网络与模型调用均为零。临时库和临时运行根已清除。没有重启任何已部署服务。

扩展本地测试时，两条外部成员用例在旧版和候选均得到 schema 7+ 的 membership_request_required。测试直接从旧适配器发起成员写入，G08 只改搜索分页。后续由成员公开协议的工作线处理。

[机器回执](handoff.json)
