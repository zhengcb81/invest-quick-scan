# IQS B13 兼容入口退出表

以 `9077d4abcf47e5397bb943cdd8184a8df5dcb643` 中实测的 42 个 `sys.modules` 替换为基线。表中名称均为 `scripts/<名称>.py` 的文件。关联证据为 C:/Temp/s6a/iqz-proof/workbench-experiment-inventory.json。保留公开文件时由同一 owner 执行原入口，包括原诊断包裹器和退出约定。

| 入口 | 负责模块 | 出口 |
| --- | --- | --- |
| accuracy_assessment | experiments | 删除平铺别名。报告和测试直接调用实验 owner。 |
| accuracy_followup | experiments | 静态绑定原 main，保留原诊断。 |
| accuracy_pilot | experiments | 静态绑定原 main，保留原诊断。 |
| accuracy_report | experiments | 静态绑定原报告命令。 |
| applic_llm_compare | experiments | 静态绑定原比较命令。 |
| applic_llm_probe | experiments | 静态绑定原试验命令。 |
| applic_pipeline_check | experiments | 静态绑定原校验命令。输入读取失败以原退出码和 F4 原因落盘。 |
| batching_benchmark | experiments | 静态绑定原 main，保留原诊断。 |
| batching_benchmark_archive | experiments | 静态绑定原归档命令和诊断。 |
| batching_benchmark_report | experiments | 静态绑定原离线报告命令，核对源码和安装版。 |
| company_agent_contrast | experiments | 保留冻结注册表中的实际名字。由固定来源绑定迁移解决，先复演旧登记及预检。 |
| company_agent_contrast_launcher | experiments | 静态绑定原 cli 和诊断。冻结模块绑定表照原字节和路径验证。 |
| company_agent_research_pilot | experiments | 保留原命令及冻结注册表的实际名字。需要与原 controller 同批验证。 |
| contract_validation | foundation | 仓内转 foundation API；清掉别名前验证旧公开契约和安装。 |
| dashboard_owner | workbench | Dashboard C38 实用常量和 worker 文件应静态保留。先让 StockQA 原夹具通过公开 worker 输入或实际 owner 设置环境，移除对旧名私有 `_env` 的补丁。 |
| deepseek_search_client | experiments | 静态绑定原诊断文件；测试走离线传输夹具。 |
| exchange_contract | foundation | 仓内转 foundation API，复验历史 exchange 和身份。 |
| g0_candidate_manifest | acceptance | 保留验收文件命令，静态调用 owner。 |
| handoff_reference_check | acceptance | 仓内测试改直接 owner，确认发行版交接调用后移除旧别名。 |
| json_io | foundation | 兼容消费者确认后内部改直接 owner。复验原子写与原诊断读取。 |
| metric_coordinates | foundation | 内部改直接 owner，复验旧坐标和指标版本。 |
| mimo_json_mode_probe | experiments | 静态绑定原 cli。 |
| mimo_pilot_extension | experiments | 静态绑定原 main。 |
| mimo_pilot_results | experiments | 静态绑定原报告命令。 |
| mimo_pilot_review_summary | experiments | 静态绑定原审查摘要命令。 |
| mimo_pro_pilot | experiments | 静态绑定原 main。 |
| model_config | providers | 本仓调用和测试迁已发布 provider API。复验配置读取和空环境。 |
| model_invocation | providers | 仓内转已有公开客户端，复验原传输和 F4。 |
| model_policy | providers | 保留已文档化的策略命令。用原 StockQA 设置路径实测；StockQA 字段名为 model_policy 的 JSON 命中不单独构成旧 Python 消费。 |
| module_contract | foundation | 迁直接 owner。先补历史 W15、固定题库发布及原来源 hash 的调用验证。 |
| observation_import_preflight | acceptance | 保留原预检程序和退出行为，测试走实际字节。 |
| observation_profiles | foundation | 迁既有观察 schema 公开入口，用原 profile 和可安装包复验。 |
| parallel_handoff_cli | acceptance | 原文件和 F4 拒绝由对应的验收 owner 保留。 |
| pipeline_review_pack | experiments | 静态绑定原评审包命令。 |
| provider_transport | providers | 迁公开 provider API，真实本机故障验证原私有传输 owner 仍保留日志。 |
| search_receipt | foundation | 静态保留原 CLI 和可冷读已保存收据，测试直接 contract owner。 |
| standard_answers | answers | 与两个实验的冻结模块绑定一批验证。另保留已公开的校验文件和现用 answer 底层 owner。 |
| stockwiki_g2b_acceptance | acceptance | 原验收命令静态保留，用 StockWiki 实际导出和 IQS 原兼容 wire 验收。 |
| stockwiki_mapping_contract | acceptance | 内部测试改实际 owner，按真实跨仓消费者检查后移除旧别名。 |
| verified_evidence_audit | acceptance | 静态保留原审查命令和 F4 确切记录。 |
| work_contract | foundation | 迁直接 owner，核对原 work ID、状态和恢复测试。 |
| zai_route_diagnostic | experiments | 静态绑定原 main 和诊断。 |

本轮完成 19 个迁移，23 个留在后续计划。普通分组还有 foundation 8、acceptance 7 和 providers 4。实际阻塞集中在 StockQA 夹具的 Workbench 私有补丁，另有三个真实冻结模块查找名要保证旧源字节、来源路径和运行次数各自可核对。Workbench 原设置、准备/执行生命周期和旧请求上下文的组合验收仍归独立 owner，provider 诊断端口的成果只覆盖当前独立的只读接线。

## B14 进度

验收 7 项和 providers 4 项迁移完成。六个原文件入口继续执行原命令，五个仅内部调用的脚本已移除。余 12 项是 foundation 8 项、三个真实冻结模块名，以及 StockQA 实际夹具调用的 dashboard_owner。历史归档快照未改。

## B15 进度

八个 Foundation 动态替换移除。module_contract 显式保留原声明，search_receipt 保留原文件命令。余四项是三条实际历史实验冻结绑定和 StockQA 使用的 dashboard_owner。后者已有公开的 child_environment，待真实外仓消费者采用。
