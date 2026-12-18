# V21 第四轮 · 决策时钟与纸面复核

沿用[第三轮行情](../v21-team/regime.md)和[开仓资格](../v21-team/direction.md)。每次 UTC 整四小时 T 收盘，仅用截至该时刻的五分钟线。i 为 T 对应的已闭合五分钟线索引。

- `choose(bars, i, side, regime)` 接收资格过滤后的方向。零方向返回 `(0, "filtered")`。趋势和爆发交给 `trend.select`，震荡交给 `range_gate.select`。通过时保留原方向，未通过置零。原因保留筛选器原短码，不反手。
- 本轮直接在 T+5 分钟即 i+2 开盘模拟入场，T+4 小时为原期限。第三轮等后续收盘确认后再入场仅用于回放对照，不参与本轮主判定。
- 在本目录执行 `python3 clock4.py --bars candles.csv --venue bn --asof 1797336000000`。输入沿用[第三轮本地 CSV](../v21-team/snapshot.md)，按 UTC 零点起连续五分钟的 t,o,h,l,c,v 排列，时间均为 UTC 毫秒。bn 或 okx 只标识数据来源。读取截止时已收盘的完整行，以最近完整四小时的收盘生成单条 JSON。不会取得未收盘行的开盘价。
- `gate_side` 和 `gate_reason` 是第三轮资格判定，`side` 和 `selection_reason` 是本轮筛选结果。eligible 仅表示在 T 时入选。状态 warmup 为预热，stale 为缺少最新完整数据，skip 为已放弃，waiting_entry 为等候 T+5，entry_boundary 为恰到 T+5，expired_no_chase 为已经错过，不追单。信号行及最新已收盘行无量分别标出，入场行无量仅在该行收盘后可知。无量不作成交依据。非法闭合数据返回 invalid_input。
- 仅复核规则与时间，固定 `trade_allowed=false`，不联网、不下单、不发送提醒、不推定成交或持仓。风险线和盈亏由统一历史回放单独处理。
