# D3 · OKX 只增方向记录

[预定规则](../PLAN.md) · [冻结计算](../candidate.py) · [计分](../scoring.py) · [D2 直接输入](https://github.com/sin199/btc-v18/tree/research/v23-d2-ledger-118cb2b/research/shared/v23/paired/window) · [最终复核入口](https://github.com/sin199/btc-v18/tree/research/shared/research/shared/v23/paired/d3)

北京时间 2026-12-24 14:20 至 12-25 08:05，214 个位置，43 批。每个位置先读同一收盘的已签 D2 原件，用其 289 根输入算 D3，重新读取一次 OKX 最新逐笔成交，按新签发时刻统一比较三种方法。原件仅保存方向、分解、报价、来源摘要和时钟。请用 source_sha256 在 D2 分支核对输入。两批样本重合，签发时刻不同。

每批提交新原件与批次清单，清单包含上批远端回读证据。到期后另存成交对及回读汇总。以前一笔早于到期且相邻的一对成交证明到期首笔，时间容差 15 秒。该分支不交易、不连接账户，不改变线上版本。
