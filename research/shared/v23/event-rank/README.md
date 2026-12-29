# V23 每次突破等权与滞后主动量排序

[冻结预案](PLAN.md) · [权重](frozen) · [逐笔](results/calls.csv) · [汇总](results/summary.csv)

同一次突破的成功窗口共享训练权重，保持正样本总权重不变。币安 3,692 个成功窗口分属 1,063 件突破，OKX 3,742 个分属 1,067 件。前 215 天拟合，后 60 天只匹配提醒数。四套权重在 `f8dab46` 先于验收冻结。入场价带、失效价和到期规则一致。

## 近期 11 天全时点

2026-12-18 至 12-28 UTC。完整捕捉须同时提前、可入场、先到目标，每件突破最多计一次。各方法每日最多三条，发信数有差异。净值包含手续费、滑点和本所资金费，取消计零。

| 市场及方法 | 提醒 | 完整捕捉 | 费后每提醒 |
|---|---:|---:|---:|
| 币安原 V23 | 30 | 1 | −3.70 bp |
| 币安原突破模型 | 31 | 3 | −9.11 bp |
| 币安事件均衡 | 33 | 4 | −4.29 bp |
| 币安均衡同刻逆势 | 33 | 3 | −9.70 bp |
| OKX 原 V23 | 31 | 2 | −10.78 bp |
| OKX 原突破模型 | 23 | 1 | −6.88 bp |
| OKX 事件均衡 | 33 | 5 | +0.12 bp |
| OKX 均衡同刻逆势 | 33 | 2 | −9.64 bp |

事后可执行的突破中，至少一个有效时点达到评分门槛的数量，币安从原突破模型的 14/75 到 30/75，OKX 从 6/76 到 28/76。新增捕捉集中在三个 UTC 日期，币安 4 件在 OKX 全部重合。两所各自和原版共同捕捉的事件，均衡版均晚 10 分钟。

**未达到复验条件。** OKX 去掉最好一笔为 −0.85 bp，去最好一天 −2.97 bp，压力下 −11.04 bp。币安常规及压力均负。旧 90 日中，均衡版捕捉币安 9、OKX 8 件，低于原突破模型的 10、15 件，净值 −12.90、−14.01 bp。

## 主动量及日额度

主动量只读取截至 T−5 已闭合的本所交易。币安近期 3,156/3,156 根可用，OKX 1,252/3,156（39.67%）。OKX 接口未返回早段，另有两根成交量不符。相同可用时点下，加主动量后两所捕捉数均不变，净值从币安 −4.29 到 −6.31、OKX −3.89 到 −10.65 bp。OKX 子集不代表全段。[公开输入与校验和](flow-inputs)

[分时释放额度](QUOTA.md)的事后对照中，近期币安捕捉从 4 降至 2，OKX 从 5 降至 3，净值变为 −12.09 和 −9.46 bp。留出额度未稳定改善提醒位置。

```sh
cd research/shared/v23/event-rank
python3 -B -W error flow_features.py
python3 -B -W error pressure.py verify flow-inputs
OPENBLAS_NUM_THREADS=1 python3 -B -W error fit.py /tmp/v23-event-rank-fit
diff -rq frozen /tmp/v23-event-rank-fit
OPENBLAS_NUM_THREADS=1 python3 -B -W error assess.py --output /tmp/v23-event-rank-results
diff -rq results /tmp/v23-event-rank-results
```
