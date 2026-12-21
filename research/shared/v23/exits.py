"""V23 五分钟出场模拟。只返回未计滑点的成交，费用和资金费由调用方逐段计入。"""

from math import isfinite

import pandas as pd

STEP = 300_000
EPS = 1e-8


def levels(side: int, entry: float, stop: float) -> tuple[float, float]:
    """以进场参考价到结构止损的距离为 1R，返回顺向 1R、2R 价格。"""
    entry, stop = float(entry), float(stop)
    if (side not in (-1, 1) or not (isfinite(entry) and isfinite(stop))
            or min(entry, stop) <= 0 or side * (entry - stop) <= EPS):
        raise ValueError("Expected a positive risk distance on the adverse side")
    delta = entry - stop
    return entry + delta, entry + 2 * delta


def simulate_exit(path: pd.DataFrame, side: int, entry: float, stop: float,
                  mode: str) -> list[tuple[int, float, float, str]]:
    """逐笔返回 (UTC 毫秒, 原价, 占原始仓位比例, 原因)。首根即进场根。

    expiry 只在末根收盘退出。fixed 保留结构止损和全仓 2R 止盈。
    managed 在 1R 平半仓，余仓仍在 2R 止盈。从分批根收盘起，每次
    收盘后把余仓止损收紧到入场原价或最佳收盘价回撤 1R 处，取保护
    更多的一条。下根才生效，尚未补偿双边费滑。空头规则对称。

    先处理开盘已触发的订单。对盘中价位，先检查已生效的止损再看
    止盈，不推断高低先后。跳空止损取更差开盘价，止盈最多给目标价。
    盘中触及按该根收盘时刻 t 记账，结算边界包含该次资金费，避免
    假定能在结算前离场；资金费也可能是收入。到期按最后的 t 和收盘价。
    """
    if path.empty or mode not in ("expiry", "fixed", "managed"):
        raise ValueError("Expected a nonempty path and a known exit mode")
    if side not in (-1, 1) or not isfinite(entry) or entry <= 0:
        raise ValueError("Invalid side or entry")
    entry = float(entry)
    if mode != "expiry":
        first, second = levels(side, entry, stop)
        stop = float(stop)
        initial_stop = stop
        delta = entry - stop

    fills = []
    remaining = 1.0
    previous = None
    columns = (path[key].to_numpy() for key in ("t", "open", "high", "low", "close"))
    for time, op, high, low, close in zip(*columns):
        t = int(time)
        if time != t or (previous is not None and t != previous + STEP):
            raise ValueError("Expected consecutive five-minute closes")
        previous = t
        op, high, low, close = float(op), float(high), float(low), float(close)
        if not (0 < low <= op <= high and low <= close <= high and isfinite(high)):
            raise ValueError(f"Invalid OHLC at {t}")
        if mode == "expiry":
            continue

        adverse, favorable = (low, high) if side == 1 else (high, low)
        open_t = t - STEP
        if side * (op - stop) <= EPS:
            reason = "stop" if remaining == 1.0 else "trail"
            fills.append((open_t, min(op, stop) if side == 1 else max(op, stop), remaining, reason))
            return fills

        if mode == "managed" and remaining == 1.0 and side * (op - first) >= -EPS:
            fills.append((open_t, first, 0.5, "tp1"))
            remaining = 0.5
        if side * (op - second) >= -EPS:
            fills.append((open_t, second, remaining, "tp2"))
            return fills

        if side * (adverse - stop) <= EPS:
            # Partial fills at this opening do not tighten the stop within this bar.
            reason = "trail" if stop != initial_stop else "stop"
            fills.append((t, stop, remaining, reason))
            return fills

        if mode == "managed" and remaining == 1.0 and side * (favorable - first) >= -EPS:
            fills.append((t, first, 0.5, "tp1"))
            remaining = 0.5
        if side * (favorable - second) >= -EPS:
            fills.append((t, second, remaining, "tp2"))
            return fills
        if remaining == 0.5:
            tighten = max if side == 1 else min
            stop = tighten(stop, entry, close - delta)

    fills.append((t, close, remaining, "expiry"))
    return fills
