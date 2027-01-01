# S10 永续价格和资金费来源

窗口按 UTC 开盘时间，从 2024-09-01 00:00 至 2024-12-16 00:00，不含后者。仓库已有币安早期回放，OKX 新取的历史与币安高度同步。该段用于外部历史对照，无法代替真实首显后的前瞻。

| 永续 | 1 分钟 | 5 分钟 | 1 分钟零量 | 5 分钟零量 | 结算记录 |
|---|---:|---:|---:|---:|---:|
| 币安 BTCUSDT | 152,640 | 30,528 | 89 | 16 | 319 |
| OKX BTC-USDT-SWAP | 152,640 | 30,528 | 0 | 0 | 319 |

- K 线字段 `t,open,high,low,close,volume`，`t` 为 UTC 收盘边界毫秒，`volume` 为 BTC。时间戳连续，不以未来价格补缺。原始数据含币安月包与官方校验和、OKX history-candles 已收盘记录，OKX 按每张 0.01 BTC 核对原始张数和 BTC 量。按有成交的分钟重建五分钟开高低收，全段无交易时按原始静止报价核对。逐根量、价和成交额与交易所五分钟源一致。
- 币安原包零量分钟按 UTC 收盘出现在 10 月 28 日 16:22–16:35、16:37、20:01–21:14。在 21:15 收盘的五分钟柱内，前四分钟零量。保留全部原始记录，零量报价不代表可成交。
- 资金费字段 `t,rate,mark`，名义结算时刻毫秒、已结算费率小数、标记价格。两端均含，间隔八小时。币安 fundingRate 接口使用返回的标记价，实际资金费时间与名义时点最多相差 13 毫秒。OKX 取官方 BTC-USDT-SWAP 历史资金费率月包，包内缺少标记价，使用恰好在结算时刻结束的 OKX 四小时标记价格线收盘近似。费率仅供结算。
- `market-sources.csv` 记录 664 个原件的公开 URL 和 SHA-256。`market-digests.csv` 校验来源清单和六份解压后的 CSV 内容。相同时间的其他归档如有更新，须单列差异，避免覆盖锁定依据。

在本实验目录离线核验。可选公开重取使用独立路径，避免混写已归档数据。依赖 Python 3.12，下载另用 curl。

```sh
python3 -B market_archive.py inputs
work=$(mktemp -d)
python3 -B market_archive.py "$work/rebuilt" --cache "$work/sources" --download
diff inputs/market-digests.csv "$work/rebuilt/market-digests.csv"
```
