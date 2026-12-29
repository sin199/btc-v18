"""Two prespecified endpoints. Compare direction first, then delivery, cost and missed waves."""
import csv
from decimal import Decimal
import gzip
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from .schedule import HERE, ROOT, check, read, verify, save
from .path import EDGES, S, WINDOWS, CALENDARS

M = 60_000
CONTROLS = ("X", "Reverse", "B", "Fade", "Long", "Short")
RULES = ("Guard", *CONTROLS, "B_kept", "Fade_kept")
COSTS = ("gross", "funding", "net7", "net15")
COUNT = ("n", "issued", "right", "cancelled", "cancelled_right", "priced", "unpriced", "flat", "funded",
         "pre_hit", "early_hit", "ambiguous_first", "no_hit", "cancelled_early")
KEY = ["window", "calendar", "minutes", "rule", "side"]
MONTHS = pd.date_range("2023-12", periods=36, freq="MS").strftime("%Y-%m").tolist()
DATES = dict(primary=MONTHS[:30], recent=MONTHS[30:])


def publish(frame, path):
    payload = frame.to_csv(index=False, lineterminator="\n", float_format="%.15g").encode()
    with path.open("xb") as file:
        if path.suffix == ".gz":
            with gzip.GzipFile(filename="", fileobj=file, mode="wb", mtime=0) as g:
                g.write(payload)
        else:
            file.write(payload)


def payments(a, b, valid, events, cash):
    i, j = events.searchsorted(a, side="right"), events.searchsorted(b, side="right")
    check((np.diff(events) > 0).all() and (b[valid] > a[valid]).all(), "chronology")
    check(((j[valid]-i[valid]) <= 1).all(), "multiple payments")
    charged = valid & (j > i)
    mark = np.zeros(len(a))
    when = np.zeros(len(a), dtype=np.int64)
    mark[charged], when[charged] = cash[i[charged]], events[i[charged]]
    return when, mark


def economics(paths, events, cash):
    a, p, b, q, pre, hit, side = paths.T
    valid = (p > 0) & (q > 0)
    when, paid = payments(a, b, valid, events, cash)
    denom = np.where(valid, p, np.nan)
    actual = np.where(valid, np.sign(q-p), 0)
    return dict(priced=valid.astype(int), actual=actual, event=when, move=10000*(q-p)/denom,
                fee=10000*paid/denom, turnover=(p+q)/denom,
                early=np.where((pre < 0) & (hit >= 300) & (hit < 1800) & (side == actual), actual, 0))


def endpoints(sweep):
    calls = pd.read_csv(HERE/"expiry.csv")
    fees = list(read(ROOT/"onset_clock/settlements.csv"))
    events = np.array([int(r["event_ms"]) for r in fees])
    cash = np.array([float(Decimal(r["rate"])*Decimal(r["mark"])*100) for r in fees])
    frames = []
    with np.load(sweep/"seconds.npz", allow_pickle=False) as z:
        check(np.array_equal(calls.d, z["d"]) and tuple(z["columns"]) == EDGES and
              np.array_equal(z["lag_s"], S), "second grid")
        values = z["values"]
    for minutes, ix in ((2, 0), (5, -1)):
        paths = values[:, ix]
        lag = minutes*M
        item = calls.assign(minutes=minutes, received=calls.d+lag,
                            guard=((calls.available <= lag) & (lag < calls.expires)).astype(int),
                            reverse=((calls.available <= lag) & (lag < calls.reverse_expires)).astype(int),
                            **dict(zip(EDGES, paths.T)), **economics(paths, events, cash))
        check(item.guard.equals(calls.fast if minutes == 2 else calls.slow), "before quote gate")
        frames.append(item)
    return pd.concat(frames, ignore_index=True)


def decisions(frame):
    rows = []
    for calendar in CALENDARS:
        batch = frame[frame[calendar].eq(1)].copy()
        check(batch.groupby(["window", "minutes"]).d.diff().dropna().ge(60*M).all(), calendar)
        pools = dict(Guard=(batch.X, batch.guard), X=(batch.X, 1), Reverse=(batch.X, batch.reverse),
                     B=(batch.B, 1), Fade=(batch.fade, 1), Long=(1, 1), Short=(-1, 1),
                     B_kept=(batch.B, batch.guard), Fade_kept=(batch.fade, batch.guard))
        for name in RULES:
            direction, flag = pools[name]
            rows.append(batch.assign(calendar=calendar, rule=name, sign=direction, issued=flag))
    v = pd.concat(rows, ignore_index=True)
    check(v.sign.abs().eq(1).all() and v.issued.isin((0, 1)).all(), "non-binary rule")
    v["side"] = np.where(v.sign.eq(1), "long", "short")
    eligible = v.sign.eq(v.actual)
    early = v.sign.eq(v.early)
    v["n"], v["cancelled"] = 1, 1-v.issued
    v["right"], v["cancelled_right"] = v.issued*eligible, v.cancelled*eligible
    v["early_hit"], v["cancelled_early"] = v.issued*early, v.cancelled*early
    v["pre_hit"] = v.issued*v.pre_sec.ge(0)
    v["ambiguous_first"] = v.issued*v.hit_sec.ge(0)*v.first_side.eq(0)
    v["no_hit"] = v.issued*v.hit_sec.lt(0)*v.entry.gt(0)
    v["priced"] *= v.issued
    v["unpriced"] = v.issued-v.priced
    v["flat"] = v.priced*v.actual.eq(0)
    v["funded"] = v.priced*v.event.ne(0)
    v["gross"], v["funding"] = (v.sign*v.move).where(v.priced.eq(1)), (v.sign*v.fee).where(v.priced.eq(1))
    for rate in (7, 15):
        v["net"+str(rate)] = v.gross-v.funding-rate*v.turnover
    return v


def report(frame, monthly):
    cols = KEY+(["month"] if monthly else [])
    index = pd.MultiIndex.from_tuples(
        [(w, c, m, rule, side)+((month,) if monthly else ())
         for w in WINDOWS for c in CALENDARS for m in (2, 5) for rule in RULES
         for side in ("all", "long", "short") for month in (DATES[w] if monthly else [None])], names=cols)
    sample = pd.concat([frame, frame.assign(side="all")], ignore_index=True)
    groups = sample.groupby(cols)
    result = groups[list(COUNT)].sum().reindex(index, fill_value=0)
    result["accuracy"] = result.right/result.issued
    result["per_slot"] = result.right/result.n
    result["early_rate"] = result.early_hit/result.issued
    return result.join(groups[list(COSTS)].mean()).reset_index()


def waves(frame, dest):
    with gzip.open(ROOT/"premium/market/waves.csv.gz", "rt") as f:
        universe = [r for r in csv.DictReader(f) if r["window"] in WINDOWS]
    out, links = [], []
    for (w, c, m), block in frame.groupby(KEY[:3]):
        data = sorted((int(r["touch"]), int(r["side"])) for r in universe if r["window"] == w)
        stamp, sign = np.array(data).T
        check((np.diff(stamp) >= 60*M).all() and (abs(sign) == 1).all(), "wave separation")
        for edge in (0, 59):
            info = dict(window=w, calendar=c, minutes=m, edge=edge)
            threshold = stamp+edge*1000
            for rule in RULES:
                alerts = block[block.rule == rule].sort_values("received")
                times = alerts.received.to_numpy()
                j = np.searchsorted(times, threshold-5*M, side="right")-1
                matched = (j >= 0) & (times[j] >= threshold-30*M)
                event = np.where(matched, alerts.sign.to_numpy()[j]*sign, 0)
                sent = alerts.issued.to_numpy()[j]
                value = event*sent
                if rule == "Guard":
                    for k in np.flatnonzero(matched):
                        links.append(dict(**info, touch=int(stamp[k]), side=int(sign[k]),
                                          d=int(times[j[k]]-m*M), aligned=int(event[k] == 1), guard=int(sent[k])))
                for name, mask in (("all", sign != 0), ("up", sign == 1), ("down", sign == -1)):
                    v = value[mask]
                    n, right = len(v), int((v == 1).sum())
                    lost = int(((event[mask] == 1) & (v == 0)).sum())
                    avoided = int(((event[mask] == -1) & (v == 0)).sum())
                    out.append(dict(**info, rule=rule, group=name, total=n, aligned=right,
                                    opposite=int((v == -1).sum()), absent=int((v == 0).sum()),
                                    missed=n-right, lost=lost, avoided=avoided, recall=right/n))
    save(dest/"waves.csv", out)
    save(dest/"links.csv", links)


def paired(monthly):
    m = monthly[(monthly.window == "primary") & (monthly.side == "all")]
    gen = np.random.Generator(np.random.PCG64(29122621))
    draws = gen.integers(0, 30, size=(20000, 30))
    out = []
    for (c, t), block in m.groupby(["calendar", "minutes"]):
        def matrix(key):
            return block.pivot(index="rule", columns="month", values=key).loc[
                ["Guard", *CONTROLS], DATES["primary"]].to_numpy()
        hit, n = matrix("right"), matrix("issued")
        obs = hit.sum(axis=1)/n.sum(axis=1)
        best = int(obs[1:].argmax()+1)
        y, x = hit[:, draws].sum(axis=2), n[:, draws].sum(axis=2)
        keep = (x > 0).all(axis=0)
        scores = y[:, keep]/x[:, keep]
        gap = scores[0]-scores[1:].max(axis=0)
        lo, hi = np.quantile(gap, [0.00625, 0.99375]) if len(gap) else (np.nan, np.nan)
        out.append(dict(calendar=c, minutes=t, best=CONTROLS[best-1], accuracy=obs[0],
                        control=obs[best], gap=obs[0]-obs[best], lo=lo, hi=hi,
                        empty=int((~keep).sum()), positive=int(keep.all() and lo > 0)))
    return pd.DataFrame(out)


def decision(summary, intervals):
    table = summary[summary.rule.eq("Guard") & summary.window.eq("primary")].set_index(
        ["calendar", "minutes", "side"])
    result = {}
    for c in CALENDARS:
        gates = {}
        for t in (2, 5):
            group = table.loc[(c, t, "all")]
            sides = [table.loc[(c, t, s)] for s in ("long", "short")]
            it = intervals[intervals.calendar.eq(c) & intervals.minutes.eq(t)].iloc[0]
            gates[str(t)] = dict(volume=bool(group.issued >= 600),
                                 side_support=all(z.issued >= 100 for z in sides),
                                 overall=bool(10*group.right >= 7*group.issued > 0),
                                 by_side=all(10*z.right >= 7*z.issued > 0 for z in sides),
                                 interval=bool(it.positive))
        result[c] = dict(gates=gates, passed=all(all(row.values()) for row in gates.values()))
    return result


def run(sweep, dest):
    verify("PINS", "LOCK", "SOURCE", "BEFORE", "MARKET", "RULES", "METHOD")
    df = endpoints(sweep)
    samples = decisions(df)
    summary, monthly = report(samples, False), report(samples, True)
    intervals = paired(monthly)
    gates = decision(summary, intervals)
    dest.mkdir()
    for name, data in (("endpoints.csv.gz", df), ("summary.csv", summary),
                       ("months.csv.gz", monthly), ("intervals.csv", intervals)):
        publish(data, dest/name)
    waves(samples, dest)
    (dest/"decision.json").write_text(json.dumps(gates, indent=2, sort_keys=True)+"\n")
    print(gates)


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]))
