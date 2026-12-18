"""Independent checks of clocks, labels, offset roots, paired intervals and payoffs."""
from pathlib import Path
from itertools import groupby
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
W03 = HERE.parent/"w03-abstain/results"
D = 288


def read(p):
    return pd.read_csv(p, float_precision="round_trip")


def close(a, b):
    np.testing.assert_allclose(a, b, atol=1e-9, rtol=1e-10, equal_nan=True)


def check_forecasts(k, b, calls, detail):
    f = read(W03/"scored.csv.gz")
    f = f[f.venue == k].sort_values("i")
    tree = read(W03.parent/"controls/predictions.csv.gz")
    tree = tree[tree.venue == k].set_index("i").loc[f.i]
    ix = f.i.to_numpy()
    c = b[:, 4]
    first = np.zeros(len(b), bool)
    side = np.zeros(len(b), int)
    for e in range(12, len(b)):
        move = c[e]-c[e-12]
        if abs(move) >= (.01-1e-12)*c[e-12]:
            side[e] = 1 if move > 0 else -1
            first[e] = side[e] not in side[e-12:e]
    event = np.array([first[i+2:i+13].any() for i in ix])
    assert np.array_equal(event, f.event)
    s = f.Neutral.to_numpy()
    ratio = b[ix+12, 4]/b[ix+2, 1]
    a = 1+s*.0002
    z = ratio*(1-s*.0002)
    net = 10000*s*(z-a)-5*(z+a)
    profit = net > 0
    probs = {"event":f.p_event.to_numpy(), "profit":np.where(s>0, f.p_winL, f.p_winS),
             "path":f.score.to_numpy(), "tree":tree.p_tree.to_numpy()}
    ys = dict(event=event, profit=profit, tree=event)
    keep = ix >= 155*D
    assert np.array_equal(ix[keep], calls.i) and np.array_equal(ix[keep], detail.i)
    assert np.array_equal(calls.s, s[keep]) and np.array_equal(calls.event, event[keep])
    assert np.array_equal(calls.profit, profit[keep])
    close(calls.net_bp, net[keep])
    close(calls.gross_bp, 10000*s[keep]*(ratio[keep]-1))
    for j in np.flatnonzero(keep):
        i = ix[j]
        past = (ix+12 < i) & (ix >= i-60*D)
        row = calls.loc[i]
        assert row.n == past.sum() > 0 and row.last_label == ix[past].max()+12
        assert row.first_input == ix[past].min()
        assert row.t == int(b[i, 0])+300000 and row.exit_ms == int(b[i+12, 0])+300000
        assert row.entry_ms == int(b[i+2, 0])
        for name, x in probs.items():
            p = np.clip(x[past], 1e-6, 1-1e-6)
            marker = detail.at[i,"high_tree"] if name == "tree" else row["high_"+name]
            if row.n < 30:
                assert not marker
                if name == "tree":
                    assert detail.at[i,"q_tree"] == x[j]
                elif name != "path":
                    assert row["q_"+name] == x[j] and row["b_"+name] == 0
                continue
            assert marker == (x[j] >= np.percentile(x[past], 80))
            if name == "path":
                continue
            q = detail.at[i, "q_tree"] if name == "tree" else row["q_"+name]
            now = np.clip(x[j], 1e-6, 1-1e-6)
            multiplier = q*(1-now)/(now*(1-q))
            adjusted = p*multiplier/(p*multiplier+1-p)
            assert abs(adjusted.sum()+10*np.log(multiplier)-ys[name][past].sum()) < 1e-7
            if name != "tree":
                assert abs(row["base_"+name]-ys[name][past].mean()) < 1e-12
                assert abs(row["b_"+name]-np.log(multiplier)) < 1e-10


def check_boot(g, test):
    y = g.event.astype(float)
    diff = (y-g.p_event)**2-(y-g.q_event)**2
    days = g.i//D-275
    totals = diff.groupby(days).agg(["sum","size"]).reindex(range(90),fill_value=0).to_numpy()
    cumulative = np.vstack([np.zeros(2), np.cumsum(np.tile(totals, (2, 1)), axis=0)])
    start = np.random.default_rng(190405).integers(90, size=(10000,13))
    stop = start+7
    stop[:, -1] -= 1
    sums = (cumulative[stop]-cumulative[start]).sum(axis=1)
    good = sums[:, 1] > 0
    lo, hi = np.percentile(sums[good, 0]/sums[good, 1], [1.25,98.75])
    close([diff.mean(),lo,hi,good.sum()], [test.delta,test.lo,test.hi,test.valid])


def check_cases(k, b, g, data, controls):
    for row in read(data/"horizons.csv").query("venue == @k").itertuples():
        sample = g[g.phase == row.phase]
        stop = 365 if row.phase == "main" else 275
        if row.period == "common":
            sample = sample[sample.i+48 < stop*D]
        assert len(sample) == row.n
        idx = sample.i.to_numpy()
        move = b[idx+row.horizon//5,4]/b[idx+1+row.delay//5,1]
        d = sample.s.to_numpy()
        gross = (move-1)*d*1e4
        costs = (1+move)*row.slip+row.fee*(1+move+(1-move)*d*row.slip/1e4)
        p = (gross > 0).mean()
        close([p,gross.mean(),costs.mean(),(gross-costs).mean()],
              [row.gross_win,row.gross_bp,row.cost_bp,row.net_bp])
        close((row.gross_win-row.break_even)*(row.win_bp+row.loss_bp), row.net_bp)
    m = g[g.phase=="main"]
    e = read(W03/"events.csv.gz")
    z = e[(e.venue==k)&(e.phase=="main")&(e.method=="Neutral")&e.early]
    rec = read(data/"groups.csv").query("venue == @k and phase == 'main' and group == 'all'").iloc[0]
    assert len(z) == rec.early
    assert sum(z["first"]-z.i >= 3) == rec.early_after5
    assert sum(z["first"]-z.i >= 4) == rec.early_after10
    bank = read(ROOT/"ref/alerts.csv")
    bank = bank[bank.k==k].pivot(index="i", columns="method", values="s").loc[m.i]
    mask = (bank.Price==bank.Neutral) & (bank.R15==bank.Neutral)
    assert np.array_equal(mask, controls.loc[m.i,"agreement"])
    chosen = []
    for i in m.i:
        if not chosen or i >= chosen[-1]+12:
            chosen.append(i)
    assert np.array_equal(controls[controls.nonoverlap].i, chosen)
    run = max(len(list(a)) for negative,a in groupby(m.loc[chosen,"net_bp"] <= 0) if negative)
    assert run == read(HERE/"controls/streaks.csv").set_index("venue").at[k,"actual"]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Use Python with assertions enabled")
    data = HERE/"results"
    issued = read(data/"calls.csv")
    extra = read(HERE/"controls/detail.csv")
    tests = read(data/"tests.csv").set_index("venue")
    for k, file, width in (("bn","binance.bin",10),("okx","okx.bin",9)):
        b = np.fromfile(ROOT/file, dtype="<f8").reshape(-1,width)
        g = issued[issued.venue==k].set_index("i",drop=False)
        ctrl = extra[extra.venue==k].set_index("i",drop=False)
        check_forecasts(k,b,g,ctrl)
        check_boot(g[g.phase=="main"], tests.loc[k])
        check_cases(k,b,g,data,ctrl)
        print("PASS", k, len(g), "calls, all labels, offsets, cost cases, intervals and agreement")
