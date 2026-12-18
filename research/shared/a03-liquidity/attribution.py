"""Reconstruct signed path counts without calling paths.cpp or using future candles."""
from pathlib import Path
import argparse
from model import HERE, ROOT, snapshot
from exposure import candles
from context import STEP
import numpy as np
import pandas as pd


def path_counts(c, op, sigma, ids, i):
    # Rebuild in relative price space, including the negative-log mirror.
    assert len(ids) == 1024 and ids.max()+12 < i
    prices = np.column_stack([c[ids[:, None]+np.arange(1, 13)], op[ids+2]])
    z = np.log(prices/c[ids, None])/sigma[ids, None]
    z = np.vstack([z, -z])
    future = np.exp(z*sigma[i])
    entry = future[:, -1]
    sign = np.sign(z[:, 11]-z[:, 12])
    past = np.broadcast_to(c[i-23:i+1]/c[i], (2048, 24))
    tape = np.column_stack([past, future[:, :12]])
    moves = tape[:, 12:]/tape[:, :-12]-1
    count, signed = [], []
    for d in (1, -1):
        shocks = d*moves >= 0.01-1e-12
        candidates = np.zeros(len(tape), dtype=bool)
        for j in range(2, 13):
            # Offset zero is the shock ending at i-11. Check the preceding
            # 12 endpoints and the realized path from i+j-12 through i.
            a = 11+j
            if np.any(d*(past[0, a:]/past[0, a]-1) >= 0.0025-1e-12):
                continue
            finish = future[:, j-1]
            candidates |= (shocks[:, a] & ~shocks[:, a-12:a].any(axis=1)
                           & (d*(finish-1) >= .0075-1e-12)
                           & (d*(finish/entry-1) >= .005-1e-12))
        count.append(candidates.sum())
        signed.append(sign[candidates].sum())
    return np.array(count+signed, dtype=int)


def check_periods(k, periods, all_rows, main):
    b = np.array(candles(k))
    for name, start, stop in (("prior180", 95, 275), ("last90", 275, 365), ("extra2", 365, 367)):
        high = pd.Series(b[:, 2]).shift().rolling(48).max().to_numpy()
        low = pd.Series(b[:, 3]).shift().rolling(48).min().to_numpy()
        c = b[:, 4]
        valid = ((c > high) | (c < low)) & ~((b[:, 2] > high) & (b[:, 3] < low))
        ids = []
        for j in np.flatnonzero(valid):
            if start*288 <= j < stop*288-12 and (not ids or j > ids[-1]+12):
                ids.append(j)
        sub = all_rows[(all_rows.market == k) & (all_rows.period == name)]
        np.testing.assert_array_equal(ids, sub.j)
        i = np.array(ids)
        d = np.where(c[i] > high[i], 1, -1)
        edge = np.where(d == 1, high[i], low[i])
        path = d[:, None]*(c[i[:, None]+np.arange(1, 13)]-edge[:, None])
        fail = path[:, 0] <= 0
        np.testing.assert_array_equal(sub.second == "failed", fail)
        np.testing.assert_array_equal(sub.restored, fail & (path[:, 1:] > 0).any(axis=1))
        def value(side, step):
            entry = 1+.0002*side
            end = c[i+12]/b[i+step, 1]*(1-.0002*side)
            return (side*(end-entry)-.0005*(entry+end))*1e4
        original = value(d, 2)
        for metric, truth in [("original", original), ("cancel", np.where(fail, 0, original)),
                              ("reverse", np.where(fail, value(-d, 3), original))]:
            np.testing.assert_allclose(sub[metric], truth, atol=1e-8)
        record = periods[(periods.market == k) & (periods.period == name)].iloc[0]
        assert record.n == len(ids) and record.failed == fail.sum()
        if name == "last90" and k == "okx":
            np.testing.assert_array_equal(main[(main.market == k) & (main.policy == "immediate")].j, i)


def main(dest):
    def read(path):
        return pd.read_csv(path, float_precision="round_trip")
    scores = read(ROOT/"ref/scores.csv")
    banks = read(ROOT/"ref/banks.csv")
    calls = read(HERE/"followup/calls.csv")
    original = read(ROOT/"ref/alerts.csv")
    result, detail = [], []
    for k in ("bn", "okx"):
        check_periods(k, read(HERE/"followup/periods.csv"), read(HERE/"followup/ledger.csv"),
                      read(HERE/"results/breaks.csv"))
        b, sigma, _, _ = snapshot(k)
        refs = scores[(scores.k == k) & scores.test].set_index("i", verify_integrity=True)
        cache = {}
        for method in ("Price", "R15", "Neutral"):
            start = len(detail)
            group = calls[(calls.market == k) & (calls.method == method)]
            old = original[(original.k == k) & (original.method == method)]
            np.testing.assert_array_equal(old[["i", "s", "t"]], group[["i", "s", "t"]])
            for r in group.itertuples():
                i = r.i
                ref = refs.loc[i]
                p = ref[method+"p"]
                counts = ref[["c0", "c1", "c2", "c3"]].to_numpy(dtype=int)
                up, down = (counts[:2]+(2*p-1)*counts[2:])/2048
                assert abs(up-ref[method+"Up"]) < 1e-12 and abs(down-ref[method+"Dn"]) < 1e-12
                assert np.sign(up-down) == r.s and max(up, down) >= ref[method+"Cut"]-1e-12
                high, low = b[i-48:i, 2].max(), b[i-48:i, 3].min()
                assert (r.t, r.high, r.low) == (b[i, 0]+STEP, high, low)
                dual = b[i, 2] > high and b[i, 3] < low
                d = int(b[i, 4] > high)-int(b[i, 4] < low)
                assert (r.state == "outside") == (d != 0 and not dual)
                if not d or dual:
                    continue
                assert d == r.crossed_side and r.aligned == (d == r.s)
                if i not in cache:
                    ids = banks[(banks.k == k) & (banks.seg == ref.seg)].i.to_numpy()
                    cache[i] = path_counts(b[:, 4], b[:, 1], sigma, ids, i)
                np.testing.assert_array_equal(cache[i], counts)
                detail.append(dict(market=k, method=method, i=i, ms=r.t, high=high, low=low,
                    close=r.close, crossed=d, p=p, up_count=counts[0], down_count=counts[1],
                    up=up, down=down, signal=r.s, second=r.second, hit=r.hit, early=r.early,
                    correct=r.right, net_bp=r.net_bp))
            x = pd.DataFrame(detail[start:])
            assert len(x) == (group.state == "outside").sum()
            for phase in ("all", "held", "failed"):
                y = x if phase == "all" else x[x.second == phase]
                result.append(dict(market=k, method=method, phase=phase, alerts=len(group),
                    n=len(y), up_break=(y.crossed == 1).sum(), down_break=(y.crossed == -1).sum(),
                    zero_with_break=(np.where(y.crossed == 1, y.up_count, y.down_count) == 0).sum(),
                    opposed=(y.signal != y.crossed).sum(), p_aligned=(np.sign(y.p-.5) == y.crossed).sum(),
                    p_tied=(y.p == .5).sum(), symmetric_opposed=(
                        np.sign(y.up_count-y.down_count) == -y.crossed).sum(),
                    hits=y.hit.sum(), early=y.early.sum(), correct=y.correct.sum(), net_bp=y.net_bp.mean()))
        print(k, len(cache), "unique breakout timestamps reconstructed")
    dest.mkdir(exist_ok=False, parents=True)
    table = pd.DataFrame(detail)
    table.to_csv(dest/"scores.csv", index=False)
    unique = table.drop_duplicates(["market", "i"])
    with_break = np.where(unique.crossed == 1, unique.up_count, unique.down_count)
    unique.assign(zero=with_break == 0).groupby("market").zero.agg(["sum", "size"]).to_csv(dest/"unique.csv")
    pd.DataFrame(result).to_csv(dest/"report.csv", index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    main(parser.parse_args().output)
