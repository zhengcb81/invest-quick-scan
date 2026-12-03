# IQS-G16 只读历史回答回放

源码 005ef755c62196719c0762895718af67f116f67a 经独审和同版双平台 CI，并入 master@9e77ef1ee308046c7fe06e796e371c05cdc7f220。[PR](https://github.com/zhengcb81/invest-quick-scan/pull/27) · [正式 CI](https://github.com/zhengcb81/invest-quick-scan/actions/runs/47031549427)

以已发布的 c569 归档问题包和 43 项真实冻版清单校验，构建命令仍拒绝新发历史观察。现在原入口额外提供 `replay`，用归档清单验证已保存的回答和匹配执行收据，stdout 给出通过和缺失的题目编号。无需重新生成问题、加载凭据或请求模型。测试另用冻版 2.5 路由中的零项事实复验现行规则。

重复键、非有限数、无法重新证明的清单或提示、收据外的范围、错误的执行时间和未执行的外部搜寻仍有拒绝原因。验证只涉及提供的已保存材料，不授予身份或发布资格，也不会创建观察记录。临时主体的正式归属另由身份协议处理。

```powershell
python -B scripts/standard_answers.py replay --manifest MANIFEST --answers ANSWERS --receipts RECEIPTS
```

Windows 183 项另 61 子测、独审 10 项与正式 CI 6/6。样本和临时根已恢复。[机器回执](handoff.json)
