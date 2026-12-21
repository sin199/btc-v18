"""Closed-bar decisions and a one-position simulation per BTC venue."""

from pathlib import Path
import sys
import numpy as np
import pandas as pd

from direction import predict
from entry import propose
from exits import levels, simulate_exit
from opportunity import screen
from regime import classify

SHARED = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHARED / "v15-entry-audit"))
from signals import D, ORIGIN, SLOT, START, STEP, VERS, inputs
from execution import amount

FEES = (5, 2)
STRESS = (10, 5)
SHORT = 12
TREND = 96
COST_BP = 2*sum(FEES)
MODES = ("expiry", "fixed", "managed")
VENUES = {"bn": "BTCUSDT", "okx": "BTC-USDT-SWAP"}


def read_market(venue):
    _, _, tape, _, rates = inputs(90, venue)
    buys = tape[:, 7] if venue == "bn" else np.full(len(tape), np.nan)
    bars = pd.DataFrame({
        "t": tape[:, 0].astype("int64")+STEP,
        "open": tape[:, 1], "high": tape[:, 2], "low": tape[:, 3],
        "close": tape[:, 4], "volume": tape[:, 5], "buy_volume": buys, "mark": tape[:, -1],
    })
    return bars, rates


def threshold(score):
    levels = np.full(len(score), np.nan)
    for day in range(28*D, len(score), D):
        previous = score.iloc[day-28*D:day].dropna()
        if len(previous):
            levels[day:day+D] = previous.quantile(.95)
    return levels


def budget(raw, start, end):
    """Apply a common UTC open-day quota and six-bar minimum separation."""
    notes = np.full(len(raw), "below", dtype=object)
    last, used, day = -D, 0, -1
    for i in range(start, end):
        if not raw[i]:
            continue
        if day != i//D:
            day, used = i//D, 0
        if i-last < 6:
            notes[i] = "cooldown"
        elif used == 3:
            notes[i] = "quota"
        else:
            notes[i] = "sent"
            last, used = i, used+1
    return notes


def signals(bars, start, end):
    out = classify(bars).join(screen(bars)).join(predict(bars))
    out = out.join(propose(bars, out.side, out.room_bp, COST_BP))
    out["basic_cut"] = threshold(out.basic_score)
    out["cut"] = threshold(out.score)
    out["basic_alert"] = budget((out.basic_score >= out.basic_cut).to_numpy(), start, end)
    out["alert"] = budget((out.score >= out.cut).to_numpy(), start, end)
    out["window"] = np.where(
        (bars.t % (8*3600_000) == 0) & (out.trend_side != 0) & (out.side == out.trend_side),
        "trend", np.where(out.alert == "sent", "short", ""),
    )
    return bars[["t", "close"]].join(out)


def funding_cache(bars, rates):
    result = {}
    for t, row in rates.iterrows():
        t = int(t)
        if t < bars.t.iloc[0] or t > bars.t.iloc[-1]:
            continue
        mark = row.mark
        if not np.isfinite(mark):
            mark = bars.at[(t-int(bars.t.iloc[0]))//STEP, "mark"]
        if not np.isfinite(mark) or mark <= 0 or not np.isfinite(row.rate):
            raise ValueError(f"Invalid settlement at {t}")
        result[t] = row.rate*mark
    return result


def fees_with_funding(entry, fills, direction, opened, settlements, fee_slip):
    """Net bp on original reference notional, including each exit fill's funding."""
    fee, slip = fee_slip
    net, funding = 0., 0.
    for t, price, fraction, _ in fills:
        net += fraction*amount(entry, price, direction, fee, slip)
        due = (opened//SLOT+1)*SLOT
        for stamp in range(due, t+1, SLOT):
            funding -= fraction*direction*settlements[stamp]*10_000/entry
    return net+funding, funding


def fill_order(bars, row, i):
    waiting = bars.iloc[i+1]
    if (row.side == 1 and waiting.low <= row.stop_price) or (row.side == -1 and waiting.high >= row.stop_price):
        return "等待期间触及失效价", None
    entry = bars.at[i+2, "open"]
    if 10_000*abs(entry/row.close-1) > row.max_chase_bp:
        return "模拟开盘价偏离上限", None
    if row.side*(entry-row.stop_price) <= 1e-8:
        return "模拟开盘价已失效", None
    return "", float(entry)


def portfolio(bars, decisions, start, end, settlements):
    ledger = decisions.iloc[start:end].copy()
    ledger["action"] = "watch"
    ledger["why"] = "未触发候选"
    trades, legs = [], []
    next_free = start
    for row in ledger.itertuples():
        i = row.Index
        action, why = "watch", "预警冷却" if row.alert == "cooldown" else "当日预警额度已用" if row.alert == "quota" else "未触发候选"
        if i < next_free:
            action, why = "held", "共同入场回放的仓位占用期"
        elif row.window:
            if row.side == 0:
                why = "方向观望"
            elif row.trend_side == -row.side:
                why = "逆四小时趋势"
            elif not row.allowed:
                why = row.reason
            else:
                why, entry = fill_order(bars, row, i)
                if entry is not None:
                    action = "long" if row.side == 1 else "short"
                    why = "模拟成交"
                    horizon = TREND if row.window == "trend" else SHORT
                    next_free = i+horizon
                    opened = int(row.t)+STEP
                    path = bars.iloc[i+2:next_free+1]
                    risk_bp = abs(entry-row.stop_price)/entry*10_000
                    stressed_stop = -amount(entry, row.stop_price, row.side, *STRESS)
                    notional = min(1000., 10.*10000/max(risk_bp, stressed_stop))
                    target1, target2 = levels(row.side, entry, row.stop_price)
                    for mode in MODES:
                        fills = simulate_exit(path, row.side, entry, row.stop_price, mode)
                        assert np.isclose(sum(f[2] for f in fills), 1)
                        assert [f[0] for f in fills] == sorted(f[0] for f in fills)
                        net, funding = fees_with_funding(entry, fills, row.side, opened, settlements, FEES)
                        stress, _ = fees_with_funding(entry, fills, row.side, opened, settlements, STRESS)
                        trades.append(dict(
                            i=i, t=row.t, window=row.window, side=row.side, mode=mode,
                            open_t=opened, expiry_t=int(path.t.iloc[-1]), exit_t=fills[-1][0],
                            entry=entry, stop=row.stop_price, target1=target1, target2=target2,
                            risk_bp=risk_bp, notional=notional, net_bp=net, funding_bp=funding,
                            net=net*notional/10_000, stress=stress*notional/10_000,
                            exit_reason=fills[-1][3],
                        ))
                        for t, price, fraction, reason in fills:
                            legs.append(dict(i=i, mode=mode, t=t, price=price, fraction=fraction, reason=reason))
        ledger.at[i, "action"], ledger.at[i, "why"] = action, why
    return ledger, pd.DataFrame(trades), pd.DataFrame(legs)


def terminal(bars, i, side, horizon, settlements, charges=FEES):
    entry, exit_row = bars.at[i+2, "open"], bars.iloc[i+horizon]
    net, _ = fees_with_funding(entry, [(int(exit_row.t), exit_row.close, 1., "expiry")],
                                side, int(bars.at[i+1, "t"]), settlements, charges)
    return net
