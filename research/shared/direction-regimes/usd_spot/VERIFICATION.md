# 本轮交接与复核凭据

[研究结论](README.md) · [独立复算命令](REPLAY.md) · [原始方法](EVIDENCE.md) · [中文筛选表](report/btc-usd.xlsx?raw=true)

研究分支为 [research/usd-spot-f96c050](https://github.com/sin199/btc-v18/tree/research/usd-spot-f96c050/research/shared/direction-regimes/usd_spot)，从[上一轮交接](https://github.com/sin199/btc-v18/commit/f96c050230df095dca181ad38876df648b277ac7)延续。本轮只新增这个目录。起点是已公开的先发与等待历史，不读其他窗口的前瞻样本。协作依据为 [AGENTS](https://github.com/sin199/btc-v18/blob/b7764ffa2227a7f0be036d6259b8e1a459a870f4/AGENTS.md)、[共享目录介绍](https://github.com/sin199/btc-v18/blob/3f8bebc80443204fe39497902ce2cbfe6ff16bf0/README.md)和[接手约定](https://github.com/sin199/btc-v18/blob/3f8bebc80443204fe39497902ce2cbfe6ff16bf0/research/codex-a/parallel.md)。

## 按时间核查

| 内容 | 固定问题 | 实现或固定预测 | 结果 | 独立复核 |
|---|---|---|---|---|
| 旧提醒加美元价差 | [c1dd1c7](https://github.com/sin199/btc-v18/commit/c1dd1c72e993243b9415a345f20fe9b7c7b05b6a) | [e0611b8](https://github.com/sin199/btc-v18/commit/e0611b8582cd018e83302e192dba88782ff512fc) · [2575be1](https://github.com/sin199/btc-v18/commit/2575be1ce9c19bef814ec100d8ec74f31cebc0a5) | [d3ae0a8](https://github.com/sin199/btc-v18/commit/d3ae0a8d9d2238cc3ba517b928c7d4ed788beded) | [1696008](https://github.com/sin199/btc-v18/commit/1696008f495d706f3bba8d9a23f185c2ba920534) · [1295b86](https://github.com/sin199/btc-v18/commit/1295b86c63eec69ba8d17fc3d3d77c61667941f5) |
| 同名单的方向上限 | [91a0df9](https://github.com/sin199/btc-v18/commit/91a0df918972f4159571a5219ea98b47ae993357) | [1a02fb1](https://github.com/sin199/btc-v18/commit/1a02fb191ffcac75ef944703f6bc4ec9ed1c5c6f) | [ea8c8b7](https://github.com/sin199/btc-v18/commit/ea8c8b79005dd184645e58f46cb82349422b9a25) | [8834ae7](https://github.com/sin199/btc-v18/commit/8834ae7f45b190611c060e9fc47455dc9c43f415) |
| 旧排名的方向分歧 | [9ccf296](https://github.com/sin199/btc-v18/commit/9ccf296a1bc12882904d7012bb3f6be51b1dc27b) | [bbafb75](https://github.com/sin199/btc-v18/commit/bbafb7544d8cc3975575dcaef663ffe91ab4181a) | [c7b3d3f](https://github.com/sin199/btc-v18/commit/c7b3d3f63343b8fd219e895dda75a0df2da29873) | [8e26f17](https://github.com/sin199/btc-v18/commit/8e26f17e50f2d6d0ac5d3cf7279180c35bcbb09a) |
| 另排美元冲量时点 | [fe3dbcd](https://github.com/sin199/btc-v18/commit/fe3dbcdc9094611d4b284302a603e3b4b70e2d7f) | [cc1dccf](https://github.com/sin199/btc-v18/commit/cc1dccfdc9928e46012fd68f3e05cd995c17214c) · [13fb7ed](https://github.com/sin199/btc-v18/commit/13fb7ed68a575100c58de0b9f651ae2b8557e454) | [d583059](https://github.com/sin199/btc-v18/commit/d58305977fdb79d0d839edb4d34d4d3c5e9cc8c6) | [a7d579b](https://github.com/sin199/btc-v18/commit/a7d579b60d6d73e18b9b88ee75b68bd2187ebbaf) · [a1b00ce](https://github.com/sin199/btc-v18/commit/a1b00ce634c847b559bdced59f4a427404255716) |
| 先配对后比较启动 | [fe0d1e8](https://github.com/sin199/btc-v18/commit/fe0d1e80093aea0dca77081364a2d629a49e3736) | [96951cc](https://github.com/sin199/btc-v18/commit/96951cc53217aff261a09c1d806ff178b8e61fe7) · [fd88fa9](https://github.com/sin199/btc-v18/commit/fd88fa9074d60c95ed1e14e68bfa9bb5ff6ae54e) | [8e97eb8](https://github.com/sin199/btc-v18/commit/8e97eb840dfe63a5fd588d41f507a1141340509d) | [8dfbf97](https://github.com/sin199/btc-v18/commit/8dfbf977ffc842ef5fde4b7197fc9a9402ea293e) |
| 逐笔边界和首触方向 | [077741c](https://github.com/sin199/btc-v18/commit/077741c2e0ea09475e4e8595c73346bc83679e0c) | [ac2db7f](https://github.com/sin199/btc-v18/commit/ac2db7f2f10651b764657ff1b8edcb89a6c4d6a3) · [cbc3cde](https://github.com/sin199/btc-v18/commit/cbc3cde4e70e842ab516e0dfdc2bc742eb37af0b) | [76eb5b8](https://github.com/sin199/btc-v18/commit/76eb5b8cc1068ef73f126f09f8a1c9ae76d1a8f3) · [47523bc](https://github.com/sin199/btc-v18/commit/47523bc9d4035f5f605878cf8abff72fa973dbfe) | [4dc290e](https://github.com/sin199/btc-v18/commit/4dc290ecfe553c1c61eb879cb2433c132e5145c9) |

上限、分歧、启动和逐笔边界属于主结果之后的解释性工作。冲量检验在原时点结果之后才提出，使用独立锁定的候选清单，历史时段和市场数据存在重用。首次逐笔提取 [76cb6c5](https://github.com/sin199/btc-v18/commit/76cb6c5fef2f69e139bc369664c3b872b6941645) 遇到读取位置问题，未生成计分。修复与测试 [275fba1](https://github.com/sin199/btc-v18/commit/275fba1a12c6dbcbb1fef81930b5c5464aae2a73) 在重新解码前保存。

## 实际运行的检查

- 从 GitHub 新检出独立研究分支。主研究按[完整脚本](replay.sh)从已校验的原始缓存重建，六个半年块、108 个拟合、9,756 个离散分数、两套提醒日历、原候选的全部方向、冲量时点及漏报统计均与冻结文件相符。使用 19 个单元测试覆盖非活跃报价、时间边界、静默分母、资金费、冷却、并列排名、错误计数、同毫秒和非整数分价阈值等条件。
- 从远端快进到 [c1c1bbb](https://github.com/sin199/btc-v18/commit/c1c1bbb7f702b9b439aa354bd424e707bc1505f6)，运行[补充脚本](supplement.sh)核对日包摘要与缓存的两个独立读取器一致的成交切片。复核 [4,680 条价格路径和 24 组覆盖计数](pulse/precision/market.json)。无原始行情依赖的[标准库复核](pulse/precision/portable.json)也按两段合计 15,897 个事件重算。没有将更早的事件加进这两段分母。
- 使用相同环境再生成手机图和 11 张工作表，与远端文件逐字节相同。再次打开远端 Excel，从两份原始计分表逐条核对 3,400 和 3,224 行记录标识、时间、价格、多空、命中和净基点。逐月及两种口径的 4,680 行路径分别反查。[检查摘要](verify/report.json)记录每张数据页的行数，不含结论页。表中同一提醒在不同档位重复，不是 6,624 次独立预测。
- 样本、清单和图片均可在本目录复查。完成下载不要求连接交易账户。公共行情数据的成交时刻不能证明当时的 API 发布、终端收到、实际排队或成交条件。复现通过只说明计算与已存文件一致，没有任何方法获得上线结论。

## 复用时保留的限制

旧日历上的候选先跑 [screen.py](screen.py)，结合时间和方向标签的精确上限只用作排除。新日历应逐条保留未触线、报反和未报事件。对首次走向与末价走向分开计数，本次首触正确率与用户的离场选择无关。新信息如果需要额外延迟，应在预案中移动可用时间并保留旧基线。
