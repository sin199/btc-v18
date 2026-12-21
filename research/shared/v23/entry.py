"""V23 模拟入场筛选。只读取决策收盘 T 及之前的数据，不决定成交或仓位。"""

import numpy as np
import pandas as pd


def propose(bars: pd.DataFrame, side: pd.Series, room_bp: pd.Series,
            roundtrip_bp: float = 14.0) -> pd.DataFrame:
    """固定结构失效价，并给出相对 T 收盘价的双向最大可接受偏离。

    最近三根完整且有量的五分钟线组成 15 分钟结构。多头跌至窗口最低价、
    空头涨至最高价即失效。按收盘价计的失效距离为 R，往返成本为 C。
    一小时波动尺度 V 至少为 2C 且大于 R+C 才允许等待模拟入场。
    V 是波动代理，不代表预期收益或一定可达的目标。

    偏离上限取 min(R, V-C-R)/2，单位为收盘价的基点。逆向偏离时至少
    留下半个 R 的缓冲。顺向偏离时每追价 1 bp，距离失效价增加 1 bp，
    同时挤占 1 bp 的波动空间。执行端仍须检查等待期失效和实际开盘价。
    """
    if not bars.index.equals(side.index) or not bars.index.equals(room_bp.index):
        raise ValueError("方向、波动与行情索引必须一致")
    if not np.isfinite(roundtrip_bp) or roundtrip_bp < 0:
        raise ValueError("往返成本必须是非负有限数")
    times = bars["t"].to_numpy()
    if len(times) and (times[0] % 300_000 or not np.all(np.diff(times) == 300_000)):
        raise ValueError("需要连续且对齐的五分钟收盘时间")

    x = bars[["open", "high", "low", "close", "volume"]].astype(float)
    valid = (
        np.isfinite(x).all(axis=1) & (x["volume"] > 0) & (x["low"] > 0)
        & (x["low"] <= np.minimum(x["open"], x["close"]))
        & (x["high"] >= np.maximum(x["open"], x["close"]))
    )
    ready = valid.rolling(3).sum().eq(3)
    s, room = side.astype(float), room_bp.astype(float)
    low = x["low"].rolling(3).min()
    high = x["high"].rolling(3).max()
    stop = low.where(s.eq(1), high)
    close = x["close"].where(ready)
    risk = s * (close - stop) / close * 10_000
    spare = room - roundtrip_bp - risk

    reason = np.select(
        [~s.isin([-1, 1]), ~ready, ~np.isfinite(room),
         ~np.isfinite(risk) | (risk <= 0), room < 2 * roundtrip_bp, spare <= 1e-8],
        ["无有效方向", "近三根行情不足或无效", "波动估计缺失",
         "结构失效距离无效", "波动不足往返成本两倍", "扣费后波动不足以覆盖失效距离"],
        default="等待模拟入场",
    )
    allowed = reason == "等待模拟入场"
    return pd.DataFrame({
        "allowed": allowed,
        "reason": reason,
        "stop_price": stop.where(allowed),
        "stop_bp": risk.where(allowed),
        "max_chase_bp": (np.minimum(risk, spare) / 2).where(allowed, 0.0),
    }, index=bars.index)
