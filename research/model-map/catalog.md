# 仓库模型与实验索引

[返回弱点复核](README.md) · [BTC Lab](../lab/README.md) · [主分支](https://github.com/sin199/btc-v18/tree/9c664438a891a886f4920d61b5425d5cbe3adfa7) · [共享研究快照](https://github.com/sin199/btc-v18/tree/e0a58227638f47783a3b025d57c5d658a16170c5)

按 2026-12-18 UTC 可见的仓库记录整理。链接指向固定提交或具体 PR。主复算固定在共享分支 `550f9ae`；后续文献查阅到 `e0a5822`，期间新增 PD-05，未变更本次复算输入。没有迁移模型文件或改动原始冻结目录。

## 按问题找模型

| 版本与入口 | 输出和时间 | 能支持的用途与主要限制 |
|---|---|---|
| [V15 和 V17.1](../codex-b/versions/report.md) | V15 看 30 分钟方向。V17.1 再等 5 分钟，检查余下 25 分钟 | V15 训练截止缺证据。V17.1 的失效标记可分组研究，[S01](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/s01-risk/report.md) 控制波动等变量后未证实额外价值 |
| [V16 趋势](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v21-trend/report.md) | 多周期趋势，按原持仓规则退出 | 原参考年仅 27 笔。更早四年 133 笔含资金费均值 −3.27 bp，不能按一小时提醒排名 |
| [V18 Price / 完整 R15](../../web/engine.mjs) | 主分支模拟入口。五分钟决策，预测一小时异动 | 浏览器默认 Price，OKX 完整版需连续逐笔，币安完整版仅做历史检验。[Neutral 对照](../plan.md)保留路径结构，去掉方向倾斜 |
| [V19 W08 模拟版](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v19-live/README.md) | 关注启动前余量，独立门槛、六根冷却 | 独立模拟面板。旧版 [W08](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/w08-onset/README.md) 对照留档，简版历史用 [W09 Clean](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/w09-diagnosis/report.md)。参数仅适用至 2027-01-14 UTC 开盘日 |
| [V19 简版 D1](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v19-simple/direction.md) | 观望时也能每五分钟测一次方向 | T+5 至 T+60，重叠记录多。分数、历史正确率、前台实际看到的预警分开统计 |
| [V20 最近邻](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/w09-diagnosis/report.md) | 在原机会中选少量时点 | 主段仅发 41 / 36 条。去掉各所最佳一笔后，均值均负。多观望也能减少亏损，方向贡献未证实 |
| [V21 执行](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v21-execution/report.md) · [风控](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v21-protect/report.md) · [空头](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v21-short/report.md) | 按不同周期评估入场、趋势、资金费和退出规则 | 空头获利集中。币安去掉最赚钱两段后 82 笔均值 −3.33 bp。部分实验使用 Bybit，不能混作 OKX 复验 |
| [V22 退出](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v22-exits/README.md) · [首次触及](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v22-first/README.md) | 分别评估固定入场后九种退出、15 分钟先触 ±0.20% | 近期九种退出均未扭转净亏。短线可判样本正确率 53.12% / 51.69%，全部方向中先对仅 21.39% / 19.41%。[新行情检验](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/v22-first/FORWARD.md)未结算 |

## 已经尝试过的改法

- **叠加模型。** [四版联合实验](../codex-b/versions/report.md)在币安、OKX 分别多发 255、217 条，净增命中 5、3 次，提前 F1 均降低。[A06 主动成交](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/a06-flow/report.md)也未证实追随或反向的成本优势。
- **估波动、选时段、报概率。** [W11](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/w11-expansion/report.md)两年波动概率有小幅改善。[W13](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/w13-nyflow/report.md)纽约上午主动量背离在扣费后未通过。[W14](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/w14-reliability/results/brier.csv)加预警分、趋势与波动后，方向概率误差仍未优于固定 50%。
- **固定时点再改方向。** [PD-04](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/pd04-direction/README.md)三种改法均未通过。[PD-05](https://github.com/sin199/btc-v18/blob/e0a58227638f47783a3b025d57c5d658a16170c5/research/shared/pd05-split/README.md)把上涨和下跌分开训练，先忽略方向配对。两年两所共 1,021 条提醒，50 条提前配对，跨所按年份、终点和方向去重仅 27 组。分侧模型答对 33 条，起点计数对照答对 35 条。每组 12–14 条，均不足 30 条。该配对顺序与 MAP-01 的同向匹配不同。
- **跨所价差。** [VD-01 失败记录](https://github.com/sin199/btc-v18/pull/3)两段毛均值约 0.2 bp，扣费滑后约 −13.8 bp，未转为信号。

## 验证设施与未决条件

| 入口 | 可核验内容 |
|---|---|
| [BTC Lab 与 OOS-01](https://github.com/sin199/btc-v18/pull/2) · [历史榜](../lab/historical_results_v02.json) | 插件、统一计分、历史对照与独立验证方案。历史榜不计入前瞻 |
| [R16 量价研究](https://github.com/sin199/btc-v18/blob/c029e928c6d522381821f57a0598bf4cc1cd5587/research/r16/README.md) · [R16-OOS](https://github.com/sin199/btc-v18/blob/1b2f71d2c6ca6a4882a8701e59a7c7980541e106/research/R16-OOS.md) | 两份研究管线，R16 是实验轮次，与 V16 趋势模型分开 |
| [RR-01](https://github.com/sin199/btc-v18/pull/4) · [RR-02](https://github.com/sin199/btc-v18/pull/5) · [RR-03 冻结方案](https://github.com/sin199/btc-v18/blob/7091421da52f103fa8b9e542aaf537fb814ab939/research/rr03-day/plan.md) | 依次核对合成中断、三个收盘的真实延迟、滚动 24 小时覆盖与恢复。RR-03 币安预检 451 后停用，OKX 独立观测。验收不代表方向有效 |
| [OOS-01 方案](../oos-01/plan.md) · [OOS-02 草案](https://github.com/sin199/btc-v18/pull/6) | RR-03 截止晚于 OOS-01 登记期限，不能倒签。OOS-02 仍属草案。滚动 24 小时和完整 UTC 日分开，三价到齐也不能替代完整模型需要的盘口与逐笔 |
