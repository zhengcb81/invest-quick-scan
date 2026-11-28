# S6 P3-06 IQS 离线时间政策

用 PLAN_ID=s6-p3-06-iqs、PWF_PLAN_ROOT=docs/plans 读取本卡。父计划为 company-wiki 的模块蓝图 M08。

1. 以发布 788f8d0ec8abff0a3f68af40bfd0960ce940991b 冻结旧路径，实际 -I -S 没有任何 StockWiki 模块可用。验证正式离线 assess_reuse 的两种政策。
2. 固定已发布 StockWiki 公共 C04 函数得出的值法则。IQS 复用其自身已有 C04 接口及 TTL 算法，移除真正的跨仓导入和没人消费的模块替换。
3. 保留原 observation、日期、refresh 判定和候选权限。oracle 字段标明实际 IQS 计算接口，参考 StockWiki 版本记在固定数据。禁止读取库存、下载或付费。
4. 运行本仓的实际时间、工作合同、UI 影子和 S6 静态边界验证，保留 CI 完整测试发现规则，由总控独审。
