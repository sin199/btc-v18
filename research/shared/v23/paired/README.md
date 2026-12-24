# V23 D2 · 未来方向的同刻前瞻对照

[预案](PLAN.md) · [冻结实现](METHOD.md) · [计分](SCORING.md) · [签发分支](https://github.com/sin199/btc-v18/tree/research/v23-d2-ledger-118cb2b/research/shared/v23/paired/window)

本次仅看 OKX BTC-USDT-SWAP。每五分钟同时记录原版 D1 与多空对称模型 D2 对未来 30、45、60 分钟涨跌的判断。真实签发窗口为北京时间 2026-12-24 10:10 至 12-25 08:05，共 264 个预定位置。最后一组 60 分钟约在 12-25 09:05 到期。先存输入、最新成交和预测，之后独立核验同所到期首笔成交。缺测保留，漏发不补。程序签发不代表浏览器实际看到。实际准确率只按已核验记录计算。

[D1 单独试采](pilot/README.md)的 5 组均判跌，30、45、60 分钟分别对 0/5、0/5、1/5，不纳入主批。12 月 21 日的 [D1 独立审计](../d1-audit/README.md) 也单列。币安的永续接口返回 HTTP 451，本批不使用其他所的价格替代。

[反转空头稳定性专题](https://github.com/sin199/btc-v18/tree/bfaaa867da6cd04e816fbbd700320722f1a7c697/research/shared/v23/short-stability) 检验的是历史 15 分钟稀疏提醒，未通过升级条件。没有把模拟结果作为本批前瞻证据。所有研究均不接账户，不下单，不改变在线版本。

[采集缺口与存证说明](EVIDENCE.md) · [D3 持续涨跌修正副批](d3/README.md)。D3 仅使用尚未到来的新时点单独核验。
