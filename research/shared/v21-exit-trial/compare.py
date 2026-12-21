"""Compare five exits for the same 248 archived V21 000 fills."""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
AUDIT = HERE.parent / "v21-audit"
sys.path.insert(0, str(AUDIT))
from audit import stats
from rebuild import DAY, PERIODS, SLOT, STEP, inputs, pnl, venue_data

START, END = PERIODS["main"]
MODES = ("expiry", "fixed_1pct", "trail_1pct", "atr_bracket", "atr_trail")
EPSILON = 1e-8


def atr_fraction(history):
    """36 fully closed hours, with a plain 14-observation Wilder seed."""
    hours = history.reshape(36, 12, 5)
    high = hours[:, :, 1].max(axis=1)
    low = hours[:, :, 2].min(axis=1)
    close = hours[:, -1, 3]
    true_range = np.maximum(high[1:], close[:-1]) - np.minimum(low[1:], close[:-1])
    atr = true_range[:14].mean()
    for value in true_range[14:]:
        atr += (value - atr) / 14
    return float(np.clip(atr / close[-1], 0.005, 0.02))


def exit_fill(path, side, mode, fraction):
    """Exit bucket counted from signal time; the expiry is on the right boundary."""
    if mode == "expiry":
        return 96, path[-1][3], "expiry"
    entry = path[0][0]
    distance = entry * (fraction if mode.startswith("atr_") else 0.01)
    stop = entry - side * distance
    target = entry + side * 2 * distance
    moved = False
    for offset, (opened, high, low, _, volume) in enumerate(path, 1):
        if volume <= 0:
            continue
        adverse, favorable = (low, high) if side == 1 else (high, low)
        if side * (adverse - stop) <= EPSILON:
            price = min(opened, stop) if side == 1 else max(opened, stop)
            return offset, price, "moving" if moved else "stop"
        if mode == "atr_bracket" and side * (favorable - target) >= -EPSILON:
            return offset, target, "target"
        if mode in ("trail_1pct", "atr_trail") and side * (favorable - entry) >= distance - EPSILON:
            pullback = favorable * 0.005 if mode == "trail_1pct" else distance
            proposed = favorable - side * pullback
            if side * (proposed - stop) > 0:
                stop = proposed
                moved = True
    return 96, path[-1][3], "expiry"


def reprice(archive, markets):
    rows = []
    for venue, (bars, settlements) in markets.items():
        candles = bars[list("ohlcv")].to_numpy()
        first = int(bars.t.iat[0])
        for trade in archive[archive.venue == venue].itertuples():
            i, remainder = divmod(trade.t - first, STEP)
            assert remainder == 0 and bars.t.iat[i] == trade.t
            assert bars.t.iat[i-432] == trade.t - 432*STEP
            path = candles[i+1:i+96]
            assert path.shape == (95, 5) and min(path[0, 4], path[-1, 4]) > 0
            assert bars.t.iat[i+95] + STEP == trade.t + SLOT
            entry = path[0, 0]
            assert abs(entry - trade.entry) < 1e-7
            ratio = atr_fraction(candles[i-432:i])
            rate, mark, _ = settlements[trade.t + SLOT]
            carry = -trade.side*10_000*rate*mark/entry
            assert abs(carry - trade.funding) < 1e-7
            baseline = pnl(entry, path[-1, 3], trade.side, carry)
            for mode in MODES:
                end, price, reason = exit_fill(path, trade.side, mode, ratio)
                funding = carry if reason == "expiry" else 0.0
                net = pnl(entry, price, trade.side, funding)
                stress = pnl(entry, price, trade.side, funding, 10, 5)
                if mode == "expiry":
                    np.testing.assert_allclose([price, net, stress], [trade.exit, trade.net, trade.stress],
                                               rtol=0, atol=1e-7)
                elif mode == "fixed_1pct":
                    assert end == trade.fixed_i and abs(net - trade.fixed) < 1e-7
                elif mode == "trail_1pct":
                    assert end == trade.trail_i and abs(net - trade.trail) < 1e-7
                rows.append(dict(venue=venue, t=trade.t, utc=trade.utc, side=trade.side,
                                 episode=trade.episode, mode=mode, atr_fraction=ratio,
                                 entry_t=trade.t+STEP, entry=entry, exit_t=trade.t+end*STEP,
                                 exit_price=price, reason=reason, funding=funding,
                                 gross=trade.side*10_000*(price/entry-1),
                                 net=net, stress=stress, delta=net-baseline))
    return pd.DataFrame(rows)


def intervals(frame, seed=21000, repetitions=10_000, block=28):
    days = (END - START) // DAY
    count = (days + block - 1) // block
    starts = np.random.default_rng(seed).integers(0, days, size=(repetitions, count))
    lengths = np.minimum(block, days - np.arange(count)*block)
    day_number = (frame.t.to_numpy() - START) // DAY

    def resample_sum(values):
        daily = np.bincount(day_number, weights=values, minlength=days)
        extended = np.r_[daily, daily[:block]]
        prefix = np.r_[0., extended.cumsum()]
        return (prefix[starts+lengths] - prefix[starts]).sum(axis=1)

    sizes = resample_sum(np.ones(len(frame)))
    eligible = sizes > 0
    for name in ("net", "delta"):
        averages = resample_sum(frame[name])[eligible] / sizes[eligible]
        lo, hi = np.quantile(averages, [.025, .975])
        yield dict(field=name, mean=frame[name].mean(), low=lo, high=hi, reps=len(averages))


def slices(frame, dropped):
    yield "main", frame
    yield "long", frame[frame.side == 1]
    yield "short", frame[frame.side == -1]
    yield "last90", frame[frame.t >= END - 90*DAY]
    yield "drop_two", frame[~frame.episode.isin(dropped)]


def run(output):
    assert __debug__
    subprocess.run(["sha256sum", "--quiet", "-c", "INPUTS.sha256"], cwd=HERE, check=True)
    inputs()
    archive = pd.read_csv(AUDIT/"results/trades.csv", float_precision="round_trip")
    archive = archive[(archive.period == "main") & archive.enter & archive.valid]
    assert archive.groupby("venue").size().to_dict() == {"bn": 124, "by": 124}
    assert not archive.duplicated(["venue", "t"]).any()
    fields = ["t", "side", "episode"]
    first, second = (archive[archive.venue == venue][fields].to_numpy() for venue in ("bn", "by"))
    np.testing.assert_array_equal(first, second)
    trades = reprice(archive, venue_data("main"))
    baseline = archive[archive.venue == "bn"]
    dropped = baseline.groupby("episode").net.sum().nlargest(2)
    summary, ci = [], []
    for (venue, mode), rows in trades.groupby(["venue", "mode"], sort=False):
        for label, sample in slices(rows, dropped.index):
            assert len(sample)
            normal, pressure = stats(sample, "net"), stats(sample, "stress")
            rec = dict(venue=venue, mode=mode, sample=label, count=len(sample),
                       wins=int(normal["wins"]), win_pct=normal["win_pct"],
                       mean_bp=normal["mean"], total_usdt=normal["total"]/10,
                       stress_usdt=pressure["total"]/10, max_drawdown_usdt=normal["max_drawdown"]/10,
                       longest_loss_run=normal["longest_loss_run"], delta_usdt=sample.delta.sum()/10)
            for reason in ("stop", "moving", "target", "expiry"):
                rec[reason] = int(sample.reason.eq(reason).sum())
            summary.append(rec)
        ci.extend(dict(venue=venue, mode=mode, **row) for row in intervals(rows))
    output.mkdir(parents=True, exist_ok=False)
    for name, records in (("trades", trades), ("summary", summary), ("intervals", ci),
                          ("dropped_episodes", dropped.rename("base_bp").reset_index())):
        pd.DataFrame(records).to_csv(output/(name+".csv"), index=False, float_format="%.9f")
    print(f"Reconciled {len(archive)} archived entries and all legacy exits; {len(trades)} observations.")


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("output", type=Path)
    run(parser.parse_args().output)
