"""Sparse-control experiment. Groups are only compared in aggregate, never picked retrospectively."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

from .analysis import measure, stats, MONTHS
from .common import HERE, ROOT, SIDES, verify, save, check, write_json
from .coverage import align

METHODS = {"XX": ("keep_X", "X"), "BB": ("keep_B", "B"), "1X": ("first", "X"),
           "2X": ("second", "X"), "BX": ("keep_B", "X"), "XB": ("keep_X", "B"),
           "XF": ("keep_X", "fade"), "XO": ("keep_X", "O")}
SEED = 29122613


def comparison(monthly, pick):
    main = monthly.loc[monthly.side == "all"]
    out = []
    for (arm, win, lag), t in main.groupby(["arm", "window", "wait"]):
        order = [key for key in METHODS if arm == "P" or key != "XO"]
        stats = [t.pivot(index="rule", columns="month", values=k).loc[order].to_numpy()
                 for k in ("n", "right")]
        n, hits = (x.sum(axis=1) for x in stats)
        check(n.min() > 0 and n.max()-n.min() <= 1, "budget")
        rate = hits/n
        top = int(1+np.argmax(rate[1:]))
        v = dict(arm=arm, window=win, wait=int(lag), n=int(n[0]), right=int(hits[0]),
                 best="|".join(k for k in order[1:] if rate[order.index(k)] == rate[top]),
                 best_n=int(n[top]), best_right=int(hits[top]), delta=rate[0]-rate[top],
                 lo=np.nan, hi=np.nan, empty=0, passes=0)
        if win == "primary":
            counts, successes = [z[:, pick].sum(axis=-1) for z in stats]
            good = (counts > 0).all(axis=0)
            joint = successes[:, good]/counts[:, good]
            v["empty"] = int((~good).sum())
            if good.any():
                delta = joint[0]-joint[1:].max(axis=0)
                v["lo"], v["hi"] = np.quantile(delta, [.00625, .99375])
                v["passes"] = int(good.all() and v["lo"] > 0)
        out.append(v)
    return pd.DataFrame(out)


def compute(locked, ledger, events):
    keys = ["arm", "window", "d", "month", "X", "B", "fade", "O", "score_X", "score_B"]
    z = ledger[ledger.age == 5].merge(locked, on=keys, validate="m:1")
    check(len(z) == len(locked)*2 and not z.duplicated(["arm", "d", "wait"]).any(), "alignment")
    agg, months, seats, coverage = [], [], [], []
    for (arm, win, lag), frame in z.groupby(["arm", "window", "wait"]):
        dates = MONTHS[:30] if win == "primary" else MONTHS[30:]
        waves = events[events.window == win]
        truth = waves.side.to_numpy()
        for key, (select, direction) in METHODS.items():
            if arm == "J" and key == "XO":
                continue
            r = frame[frame[select] == 1].sort_values("d").reset_index(drop=True)
            meta = dict(window=win, arm=arm, wait=int(lag), rule=key)
            sides, metrics = measure(r, [direction])
            for label, sign in SIDES.items():
                own = (sides[0] == sign) if sign else np.ones(len(r), dtype=bool)
                extra = dict(**meta, side=label)
                agg.append(stats(metrics, extra, (0, own)))
                for date in dates:
                    sub = own & r.month.eq(date).to_numpy()
                    months.append(stats(metrics, dict(**extra, month=date), (0, sub)))
                for seat in ("first", "second"):
                    seats.append(stats(metrics, dict(**extra, seat=seat), (0, own & r[seat].eq(1).to_numpy())))
            for edge in (0, 59):
                at = align(r.d.to_numpy(), waves.touch.to_numpy()+edge*1000, int(lag))
                signed = np.r_[sides[0], 0][at]*truth
                for label, group in [("all", truth != 0), ("up", truth == 1), ("down", truth == -1)]:
                    num = int(group.sum())
                    hits = int((group & (signed == 1)).sum())
                    coverage.append(dict(**meta, edge=edge, group=label, total=num, aligned=hits,
                                         opposite=int((group & (signed == -1)).sum()),
                                         silent=int((group & (at >= 0) & (signed == 0)).sum()),
                                         absent=int((group & (at < 0)).sum()), missed=num-hits))
    tables = {"summary": pd.DataFrame(agg), "monthly": pd.DataFrame(months),
              "seats": pd.DataFrame(seats), "waves": pd.DataFrame(coverage)}
    idx = np.random.Generator(np.random.PCG64(SEED)).integers(0, 30, size=(20000, 30))
    tests = tables["contrasts"] = comparison(tables["monthly"], idx)
    verdict = {}
    for arm in ("P", "J"):
        t = tables["summary"].query("window == 'primary' and arm == @arm and rule == 'XX'")
        ci = tests.query("window == 'primary' and arm == @arm")
        check((len(t), len(ci)) == (6, 2), "primary")
        verdict[arm] = dict(volume=bool(t[t.side == "all"].issued.ge(600).all()),
                            support=bool(t[t.side != "all"].n.ge(100).all()),
                            accuracy=bool(t.rate.ge(.7).all()), gain=bool(ci.passes.eq(1).all()))
    return tables, verdict


if __name__ == "__main__":
    verify("PAIR_CODE", "PAIR_LOCK", "PAIR_CONFIRM", "INPUTS", "RECEIPTS")
    frames, result = compute(pd.read_csv(HERE/"pairs.csv"),
                             pd.read_csv(HERE/"observations/ledger.csv.gz", float_precision="round_trip"),
                             pd.read_csv(ROOT/"premium/market/waves.csv.gz"))
    out = Path(sys.argv[1])
    out.mkdir()
    for title, frame in frames.items():
        save(frame, out/(title+(".csv.gz" if title == "monthly" else ".csv")))
    write_json(out/"diagnostic.json", result)
    print(result)
