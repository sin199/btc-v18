"""V23 方向。只读取本所已收盘的五分钟线，不训练、不读取触发或结果标签。"""
import numpy as np
import pandas as pd


def predict(bars: pd.DataFrame) -> pd.DataFrame:
    """每个收盘时点 T 给出方向及独立的一小时顺势基准。

    近 15 分钟涨跌与收盘在近 1 小时高低中点的哪一侧一致时，取共同方向。
    两者冲突或有一项持平时观望。强度取 15 分钟路径效率与收盘相对中点
    距离（按半幅归一）的几何均值，范围 0 至 1，只作排序，不代表概率。
    基准比较 C(T) 与 C(T-60m)。两种判断都等满 13 根，缺价时同时暂停。

    近 15 分钟主动买卖量差占成交量的比例只作诊断。缺失、越界或零量时
    flow15 留空，flow_missing 为真。无方向或无流量时不判定 flow_confirm。
    """
    t = bars["t"].to_numpy(dtype=float, na_value=np.nan)
    if (not bars.index.equals(pd.RangeIndex(len(bars))) or
            not np.isfinite(t).all() or
            (len(t) and (t[0] % 300_000 or (np.diff(t) != 300_000).any()))):
        raise ValueError("Expected consecutive UTC five-minute close times and RangeIndex")

    prices = bars[["open", "high", "low", "close"]].astype(float)
    o, h, l, c = (prices[k] for k in prices)
    valid = (np.isfinite(prices).all(axis=1) & (l > 0) & (l <= o) & (l <= c)
             & (o <= h) & (c <= h))
    ready = valid.rolling(13).sum().eq(13)
    c = c.where(valid)
    basic = np.sign(c.diff(12)).where(ready, 0).astype(int)

    move = c.diff(3)
    path = c.diff().abs().rolling(3).sum()
    efficiency = (move.abs()/path.where(path > 0)).fillna(0).clip(0, 1)
    hi = h.where(valid).rolling(12).max()
    lo = l.where(valid).rolling(12).min()
    # A one-ULP midpoint discrepancy from decimal prices is a tie.
    displacement = c - (hi + lo)/2
    displacement = displacement.mask(displacement.abs() <= np.spacing(c), 0)
    location = (2*displacement/(hi-lo).where(hi > lo)).fillna(0).clip(-1, 1)
    aligned = ready & (np.sign(move) == np.sign(location))
    side = np.sign(move).where(aligned, 0).astype(int)
    strength = np.sqrt(efficiency*location.abs()).where(side != 0, 0.)
    reason = np.select([bars.index < 12, ~ready, move.eq(0) | location.eq(0), ~aligned],
                       ["warmup", "missing_price", "flat", "conflict"], "agree")

    volume = bars["volume"].astype(float)
    buy = bars.get("buy_volume", pd.Series(np.nan, index=bars.index)).astype(float)
    known = np.isfinite(volume) & np.isfinite(buy) & (volume > 0) & (buy >= 0) & (buy <= volume)
    total = volume.where(known).rolling(3).sum()
    flow = (2*buy-volume).where(known).rolling(3).sum()/total
    confirm = (side*flow > 0).astype("boolean").where(flow.notna() & side.ne(0))
    return pd.DataFrame(dict(side=side, strength=strength, basic_side=basic,
                             direction_ready=ready, direction_reason=reason,
                             flow15=flow, flow_missing=flow.isna(), flow_confirm=confirm),
                        index=bars.index)


if __name__ == "__main__":
    # Prefix invariance, symmetric price paths and missing taker volume.
    n = 96
    c = 1000. + np.r_[np.arange(48), np.arange(48, 0, -1)]
    tape = pd.DataFrame(dict(t=np.arange(1, n+1)*300_000, open=c, high=c+1,
                             low=c-1, close=c, volume=2., buy_volume=1.5))
    result = predict(tape)
    for cut in (1, 11, 12, 13, 47, 49, 54, 95):
        pd.testing.assert_frame_equal(predict(tape.iloc[:cut]), result.iloc[:cut], check_exact=True)
    assert not result.side.iloc[:12].any()
    assert result.side.iat[12] == 1 and result.side.iat[-1] == -1
    assert result.flow_confirm.iat[12] and not result.flow_confirm.iat[-1]
    assert result.side.iat[51] == 0 and result.basic_side.iat[51] == 1
    no_flow = predict(tape.drop(columns="buy_volume"))
    assert no_flow.flow_missing.all() and no_flow.flow_confirm.isna().all()
    pd.testing.assert_frame_equal(result.iloc[:, :5], no_flow.iloc[:, :5], check_exact=True)
    assert result.strength.between(0, 1).all()
    print("PASS V23 direction")
