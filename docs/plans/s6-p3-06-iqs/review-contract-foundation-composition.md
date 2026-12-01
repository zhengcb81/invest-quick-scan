# IQS 身份与分析主体合同组合验收

P3-06D 的实施源码为 6fc1f65219eb0e48366b599844773087163946d0。独立审查绑定 20be8b24bb49c32ec88abd9afdcb74c5e2767df0。两者之间的产品源码无差异，仅测试清单和文档更新。交接树所声明的五个产品文件 SHA-256 在 UTF-8 LF 表示下全部吻合。以上五个产品文件和测试、清单通过 Git staged blob 与作者发布候选核对，组合不覆盖本仓其他 owner 的文档。

当前独立组合保留原执行引用的 d4eb405。真正的隔离 Python 进程关闭无关 schema 后，身份和分析主体仍各自可用，并保持旧门面公开引用对象。身份主体与原执行引用相关 7 项同版定向通过，JUnit iq-si-focus.xml SHA-256 f5509f08071257a16a5071dfe2cea5e67926b249b473f7fc92977b12b0450b30。更广本机宿主等待触及限时，未计入验收。待上一批独立 #17 的测试清单和日志夹具修复正式发布后，将两条测试登记合并，再跑正式 CI。

## 精确组合和首次正式 CI

合成源 `672ba938a37a05351763f682d1dbfe6b67a8d82a` 已和 #17 测试修复一起验证。定向 JUnit 29 项通过，0 失败、0 跳过。SHA-256 `bbc9c300f2d13ef542a3dcee5602b30e73a5dd9d90476c62a268aae6a2af2399`。其父树与已并入的 `e2aa99290f42217cfd45d5db6d12074a8f9e9f39` 文件树一致。

[#18 首轮正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/46750340355) Ubuntu 和 Windows 0、1、3 成功。Windows 2 单一结果查询用例在第一条无效分页请求等待回环 HTTP 达到客户端原 5 秒后退出。原精确用例本机复验 2.20 秒通过。该断言验证真实服务的查询解析与选择，与传输无关。改走原 `DashboardService.dispatch`，验证两个原 400 和 `invalid_query`，以及有效条件和组合。原 HTTP 文件其余线级、回环状态、传输拒绝和 TCP 断流用例均保留，原响应时限及产品代码保持同版。

[定向验收](C:/Temp/s6a/iq-si-http-proof/http-boundary-receipt.json) 现有离线运行器执行完整 HTTP 文件，44 项通过，无跳过，隔离根已恢复。新精确双平台复验随原 PR 运行。

JUnit SHA-256 `88b5d2ea122e33f6f104af820f7766876da1f32ee8b206400e9d727bd1385a2d`。
