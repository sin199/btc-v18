# V23 C1 方向筛选与入场研究

**[新时段实测与复核](FORWARD.md) · [研究看板](PANEL.md) · [可下载的历史回放](results/study.html) · [草稿 PR #18](https://github.com/sin199/btc-v18/pull/18)**

C1 按预测前的量价强度筛选 V23 已有方向，保留弱信号、分歧、撤回与取消。OKX BTC-USDT-SWAP 一年历史滚动检验中，30 分钟精选正确 3,171/5,572（56.91%），原 G2 为 38,110/72,938（52.25%）。精选只覆盖 5.31% 的时点，同一批时点的 G2 方向全部保留。**有方向不等于有入场机会。** 231 次满足条件的历史模拟中，43 次扣费盈利，平均每次 −13.95 bp。没有验证出费后交易优势。

## 先看什么

| 问题 | 核对依据 |
|---|---|
| 哪些方向值得再核对 | [原计划](PLAN.md)、[开发选择](weights/selection.json)、[全年与两所短窗](HISTORY.md) |
| 强度和命中率怎样对应 | [分档方案](CALIBRATION.md)、[分档表现与误差](BANDS.md) |
| 三个期限都确认会更准吗 | [同一时点的比较](AGREEMENT.md)、[对方向和模拟入场的影响](AGREEMENT-RESULTS.md) |
| 多次提醒是否重复 | [首条与重叠的定义](FREQUENCY.md)、[多空和延迟对照](CLUSTERS.md) |
| 20 小时里没有入场是否常见 | [时段定义](WINDOWS.md)、[历史次数及被拦截的原因](WINDOW-RESULTS.md) |
| 为什么判对也可能亏 | [幅度、逐分路径、延迟和资金费](COSTS.md)、[第二种入场办法的负结果](Q1-RESULTS.md) |
| 更早年份能否复现 | [预案](TRANSFER.md)、[零成交处理](AVAILABILITY.md)、[实际覆盖与结果](TRANSFER-RESULTS.md) |
| 哪些机会曾在到期前留证 | [固定 240 格](CLOCK.md)、[单独复核与起价检查](FIELD-CHECKS.md)、[签发与结算结果](FORWARD.md) |

看板按所选市场显示。方向每五分钟核对一次。30 分钟强度排前 10% 且与 G2 同向才标记精选。模拟候选要求更严格，还要等下一根开盘的第一笔。行情过时、证据缺失或价格越界时保留失败原因。具体口径见[操作说明](HOWTO.txt)。不接交易账户，不发委托。

## 离线复现

在包含本研究及基础行情文件的仓库中进入 `research/shared/v23/confidence`。依赖见 [requirements.txt](../../../requirements.txt) 与[输入说明](SOURCES.md)。运行环境为 Python 3.12.14、Node.js 24.22.3、Git、GNU coreutils。输出目录的父路径需已存在，末级目录必须不存在。

```sh
sh reproduce.sh /tmp/v23-c1-new-run
```

[脚本](reproduce.sh)校验冻结摘要并在临时目录测试本地 Git 回执流程。随后从原始归档重新训练，复算方向、入场、费用、分档与早期可用分段，按文件比较权重、结果、两种语言的预测及看板。任何差异均使脚本退出。Python 与数值库版本或硬件差异有可能导致浮点末位不同。复现不调用公开行情接口，不启动观察进程、Web 服务或自动任务。

## 新时段与历史分开

实测已封存。[新时段报告](FORWARD.md)保留 16 格缺测、224 份签发及 672 项到期记录。30 分钟精选命中 0/1，无 C1 模拟入场。不能从这段行情推断长期优势。普通离线核对可运行 `python -S -B verify_window.py`。

原始签发与结算记录保存在 `research/v23-c1-evidence-d2a22c0`。起点前固定[观察代码](https://github.com/sin199/btc-v18/commit/3d63d9654854da9095491b991b1cbcef3ff19258)及[分档参照](https://github.com/sin199/btc-v18/commit/d89180cd7fdab0a7207eddf5de9d1e1049da4652)。本机看板首显、本次研究签发、历史收盘回放采用不同起价，不能合并。独立复核采用该证据分支的完整 Git 历史，按 [CLOCK.md](CLOCK.md) 和 [FIELD-CHECKS.md](FIELD-CHECKS.md) 运行。遇访问拒绝即停止。
