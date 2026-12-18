# V21 · 单时点纸面信号

在本目录运行。示例以 2026-12-15 12:00 UTC 为查询时刻。

```bash
python3 snapshot.py --bars candles.csv --venue bn --asof 1797336000000
```

- 输入是本地 UTF-8 CSV，首行为 `t,o,h,l,c,v`。依次为五分钟开盘 UTC 毫秒、开高低收和成交量。首根从固定 UTC 零点起，按时间升序连续排列。每次追加历史时保留同一起点，避免重置 EMA。行情模块需至少 200 根完整四小时线。即使只想看一个时点，也要保留预热数据。
- `--venue` 为 bn 或 okx，仅标记输入来自哪家交易所。程序不访问网络，不拉取报价或验证来源，不发送提醒，不写入交易记录。输出 JSON 固定包含 `mode=paper_research_only` 与 `trade_allowed=false`。只做纸面状态复核，不推定成交、仓位或收益。
- 时间均为 UTC 毫秒。只读取满足 t+300000 ≤ asof_ms 的完整行情。首根尚未收盘的行仅检查时间，后续行忽略。expected_close_ms 是应有的最近收盘时刻，closed_through_ms 是已读截止时刻。若存在时间缺口、重复或非法 OHLCV，输出 invalid_input 并以退出码 2 结束。

## 如何看结果

取最新完整四小时收盘 signal_ms 的 regime、原方向 raw_side、资格筛选后的 side（+1 多，−1 空，0 放弃）和 gate_reason。eligible 只表示该信号当时通过方向筛选，后续是否确认由 status 和 entry_reason 给出。下一次四小时收盘即切换新决策，不追溯此前的仓位。

| status | 含义 |
|---|---|
| stale | 缺少应有的最新完整五分钟线，停止计算，禁止沿用旧信号。lag_ms 为落后时长，无完整数据时为空 |
| warmup | 四小时线不足，等待预热 |
| skip | 资格未通过、等待超时或触发失效条件，本次放弃 |
| waiting_confirmation | 仍在等待首次收盘确认，最迟到 confirm_deadline_ms |
| waiting_entry | 已于 confirmed_ms 确认，模拟入场边界 entry_ms 尚未到达 |
| entry_boundary | 恰在约定模拟入场时刻，此时新线还未闭合，开盘价和能否成交均未知 |
| expired_no_chase | 模拟入场时刻已过，不能追单。expiry_ms 仍为该时点的原四小时到期界限 |

last_zero_volume 与 signal_zero_volume 标记最新已收盘行及信号行无量。entry_zero_volume 在模拟入场行收盘后才可知，未到时为 null。无量不作为确认或可成交依据。仅当输入 CSV 已及时记录完整行情，且历史未事后修订，才可把结果当作当时可见的信息。
