# 首次标记价网格检查中止

结果计算前先运行了 `settlement(load_clock().t.to_numpy(), cache)`。首次实现假设标记价月包包含从 2026 年 1 月 1 日至 12 月 1 日之前所有分钟，遇到 `ValueError: marks`，未生成任何判分。原先拒绝继续的检查及位置取行逻辑如下。原行情没有改写。

```python
check(np.array_equal(mark.open_time,np.arange(START,END,MIN)),'marks')
previous=mark.close.to_numpy()[(times[active]-START)//MIN-1]
```

- [原市场清单](../sources.csv)已列出 2026 年 6 月标记价月包缺少 1,440 根。可用 479,520/480,960 根。差集恰为 UTC 2026-06-29 全天。此次只对齐真实时间戳，先确认所有需要的时刻在月包中，再取结算边界前恰好一分钟的收盘标记价。若需用到缺失分钟，仍须中止，不补值、不删提醒。资金费时间落在 8 小时边界前后 1 秒以内统一归到该边界，检验没有起止价窗口跨越这一时差。
- [官方日包](https://data.binance.vision/data/futures/um/daily/markPriceKlines/BTCUSDT/1m/BTCUSDT-1m-2026-06-29.zip) 和[官方校验](https://data.binance.vision/data/futures/um/daily/markPriceKlines/BTCUSDT/1m/BTCUSDT-1m-2026-06-29.zip.CHECKSUM)均返回 200，SHA-256 为 `200e2ef30a86e9f91c011dae30d864f73c8480fddecc73ea227958596f6cd11c`。只在独立核验中将这 1,440 分钟放进内存副本，比较按行读取的结果。它们不参与任何模型、起止价或主要费用计算。
- 独立扫描市场波段的输入为成交 K 线，所有分钟齐全。上面的问题与 10 月 8 日的盘口档案不可用分开记录。
