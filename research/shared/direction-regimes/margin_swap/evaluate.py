"""Score all precommitted choices. The routing module has no dependency on this code."""
from collections import Counter
import gzip
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
M = 60000
MONTHS = pd.date_range("2023-12", "2026-12", freq="MS", inclusive="left").strftime("%Y-%m")
CONTROLS = ["Wait", "First", "FirstO", "WaitO", "FirstF", "WaitF", "XX"]
RULES = ["Swap", *CONTROLS, "SwapB", "SwapF"]
COUNTS = ["n", "issued", "right", "pre_hit", "early_hit", "priced", "funded",
          "flat", "suspect", "path_missing", "unpriced"]
BP = ["gross", "funding", "net7", "net15"]
LABELS = ["window", "wait", "rule"]


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def verify_inputs():
    for name in ("CLOCK", "LOCK", "INPUTS"):
        for line in (HERE/(name+".sha256")).read_text().splitlines():
            digest, rel = line.split(maxsplit=1)
            verify(sha256((HERE/rel).read_bytes()).hexdigest() == digest, rel)


def save(frame, path):
    payload = frame.to_csv(index=False, float_format="%.14g", lineterminator="\n").encode()
    with path.open("xb") as f:
        if path.suffix == ".gz":
            with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as g:
                g.write(payload)
        else:
            f.write(payload)


def join():
    schedule = pd.read_csv(HERE/"choices.csv")
    base = pd.read_csv(ROOT/"margin_clock/observations/ledger.csv.gz").query("age == 5")
    columns = ["window", "arm", "month", "d", "X", "B", "O", "fade"]
    df = schedule.merge(base, on=columns, how="left", validate="one_to_many")
    ids = ["window", "d", "arm"]
    verify(len(df) == len(base) == 2*len(schedule) and set(df.wait) == {2, 5}
           and not df.duplicated(ids+["wait"]).any(), "join")
    verify(df.groupby(ids).size().eq(2).all(), "each choice must have both outcomes")
    return df.sort_values(["window", "wait", "d", "arm"]).reset_index(drop=True)


def decisions(df):
    first, last = df.action.eq("first"), df.action.isin(["wait", "replaced"])
    swap = df.action.isin(["offer", "wait"])
    mapping = {
        "Swap": (swap, "X"), "Wait": (last, "X"), "First": (first, "X"),
        "FirstO": (first, "O"), "WaitO": (last, "O"),
        "FirstF": (first, "fade"), "WaitF": (last, "fade"),
        "XX": (df.XX.eq(1), "X"), "SwapB": (swap, "B"), "SwapF": (swap, "fade"),
    }
    out = []
    for rule in RULES:
        mask, column = mapping[rule]
        sel = df[mask].copy()
        sel["rule"] = rule
        sel["sign"] = sel[column]
        verify(sel.sign.abs().eq(1).all(), "this release has no silent choices")
        verify(not sel.duplicated(["window", "wait", "slot"]).any(), rule)
        verify(sel.groupby(["window", "wait"]).d.diff().dropna().ge(60*M).all(), "spacing "+rule)
        out.append(sel)
    result = pd.concat(out, ignore_index=True)
    active = result.sign.ne(0)
    result["n"] = 1
    result["issued"] = active.astype(int)
    result["side"] = np.where(result.sign == 1, "long", "short")
    result["right"] = (result.sign*result.actual == 1).astype(int)
    result["early_hit"] = result.right*(result.sign*result.early == 1)
    result["pre_hit"] = (result.pre >= 0).astype(int)
    result["flat"] = (result.actual.eq(0) & result.priced.eq(1)).astype(int)
    result["path_missing"] = 1-result.path
    result["unpriced"] = 1-result.priced
    result["funded"] = result.event.gt(0)*result.priced
    result["gross"] = result.sign*result.move
    result["funding"] = result.sign*result.fee
    for rate in (7, 15):
        result[f"net{rate}"] = result.gross-result.funding-rate*result.turnover
    return result


def metrics(frame, monthly):
    data = pd.concat([frame, frame.assign(side="all")], ignore_index=True)
    by = [*LABELS, "side"]+(["month"] if monthly else [])
    groups = data.groupby(by)
    counts, money = groups[COUNTS].sum(), groups[BP].mean()
    if monthly:
        idx = pd.MultiIndex.from_tuples([(w, delay, method, side, month)
            for w, dates in [("primary", MONTHS[:30]), ("recent", MONTHS[30:])]
            for delay in (2, 5) for method in RULES for side in ("all", "long", "short")
            for month in dates], names=by)
        counts = counts.reindex(idx, fill_value=0)
        money = money.reindex(idx)
    return counts.join(money).assign(accuracy=counts.right/counts.n).reset_index()


def paired(frame, path):
    fields = ["window", "wait", "slot"]
    names = ["d", "month", "arm", "sign", "B", "right", "early_hit", "net7", "net15"]
    a, b = [frame.loc[frame.rule.eq(rule), fields+names] for rule in ("Swap", "Wait")]
    both = a.merge(b, on=fields, suffixes=("_new", "_old"), validate="one_to_one")
    both["advance_min"] = (both.d_old-both.d_new)//M
    verify((both.advance_min.ge(0) & (both.advance_min.gt(0) == both.arm_new.eq("J"))).all(),
           "not an advance")
    save(both, path/"pairs.csv.gz")
    records = []
    for (w, delay), z in both.groupby(["window", "wait"]):
        earlier = z.advance_min.gt(0)
        same = z.sign_new.eq(z.B_new)
        segments = {"complete": z.slot.gt(0), "advanced": earlier, "same_time": ~earlier,
                    "advanced_agree": earlier & same, "advanced_differ": earlier & ~same,
                    "advanced_long": earlier & z.sign_new.eq(1), "advanced_short": earlier & z.sign_new.eq(-1)}
        for tag, mask in segments.items():
            x = z[mask]
            won, ref = x.right_new.eq(1), x.right_old.eq(1)
            records.append(dict(window=w, wait=delay, group=tag, n=len(x),
                                both=int((won & ref).sum()), fixed=int((won & ~ref).sum()),
                                lost=int((~won & ref).sum()), neither=int((~won & ~ref).sum()),
                                delta=int(won.sum()-ref.sum()), median_min=x.advance_min.median(),
                                different_month=int(x.month_old.ne(x.month_new).sum()),
                                early_old=x.early_hit_old.sum(), early_new=x.early_hit_new.sum(),
                                net7_old=x.net7_old.mean(), net7_new=x.net7_new.mean(),
                                net15_old=x.net15_old.mean(), net15_new=x.net15_new.mean()))
    return pd.DataFrame(records)


def wave_tables(frame, path):
    events = pd.read_csv(ROOT/"premium/market/waves.csv.gz")
    full, monthly, changes = [], [], []
    for (w, delay), part in frame.groupby(["window", "wait"]):
        z = events.loc[events.window == w].sort_values("touch")
        dates = MONTHS[:30] if w == "primary" else MONTHS[30:]
        months = pd.to_datetime(z.touch, unit="ms", utc=True).dt.strftime("%Y-%m").to_numpy()
        verify(set(months) <= set(dates), "touch outside window")
        truth = z.side.to_numpy()
        masks = {"all": truth != 0, "up": truth == 1, "down": truth == -1}
        for edge in (0, 59):
            times = z.touch.to_numpy()+1000*edge
            info = dict(window=w, wait=delay, edge=edge)
            status = {}
            for rule in RULES:
                alerts = part[part.rule == rule].sort_values("received")
                received = alerts.received.to_numpy()
                index = np.searchsorted(received, times-5*M, side="right")-1
                valid = (index >= 0) & (received[index] >= times-30*M)
                flag = np.where(valid, truth*alerts.sign.to_numpy()[index], 0)
                status[rule] = flag
                for name, mask in masks.items():
                    f = flag[mask]
                    aligned = int((f == 1).sum())
                    full.append(dict(**info, rule=rule, group=name, total=len(f), aligned=aligned,
                                     opposite=int((f == -1).sum()), absent=int((f == 0).sum()),
                                     missed=len(f)-aligned))
                if rule in ("Swap", "Wait"):
                    for month in dates:
                        f = flag[months == month]
                        monthly.append(dict(**info, rule=rule, month=month, total=len(f),
                                            aligned=int((f == 1).sum())))
            for name, mask in masks.items():
                old, new = status["Wait"][mask], status["Swap"][mask]
                for i in (-1, 0, 1):
                    for j in (-1, 0, 1):
                        changes.append(dict(**info, group=name, old=i, new=j,
                                            waves=int(((old == i) & (new == j)).sum())))
    save(pd.DataFrame(full), path/"coverage.csv")
    save(pd.DataFrame(changes), path/"wave_changes.csv")
    return pd.DataFrame(monthly)


def bounds(raw):
    # Per complete slot keep one X, chosen once across the two delays.
    keys = ["window", "slot", "arm", "d", "action"]
    z = raw.assign(win=(raw.X*raw.actual == 1).astype(int)).pivot(index=keys, columns="wait", values="win")
    z = z.reset_index()
    rows = []
    for w, table in z.groupby("window"):
        slots = table.loc[table.action.isin(["wait", "replaced"]), "slot"]
        for label, eligible in [("first_offer_or_wait", ["offer", "wait", "replaced"]),
                                ("all_in_slot", ["first", "offer", "full", "wait", "replaced"])]:
            subset = table[table.slot.isin(slots) & table.action.isin(eligible)]
            freq = Counter()
            for _, grp in subset.groupby("slot"):
                codes = set(grp[2]*2+grp[5])
                kind = ("both" if 3 in codes else "split" if {1, 2} <= codes else
                        "fast" if 2 in codes else "slow" if 1 in codes else "none")
                freq[kind] += 1
            n = len(slots)
            verify(sum(freq.values()) == n, "slot accounting")
            a, b, c, d, e = (freq[i] for i in ("both", "fast", "slow", "split", "none"))
            limit = a+min(b+d, c+d, (b+c+d)//2)
            rows.append(dict(window=w, menu=label, slots=n, both=a, fast=b, slow=c, split=d,
                             neither=e, cap=limit, need=(7*n+9)//10))
    return pd.DataFrame(rows)


def uncertainty(monthly, waves):
    dates = MONTHS[:30]
    draws = np.random.Generator(np.random.PCG64(29122614)).integers(0, 30, size=(20_000, 30))
    records = []
    for delay in (2, 5):
        m = monthly.query("window == 'primary' and side == 'all' and wait == @delay")
        z = waves.query("window == 'primary' and edge == 0 and wait == @delay")

        def matrix(data, field, labels):
            return data.pivot(index="rule", columns="month", values=field).loc[labels, dates].to_numpy()

        counts = matrix(m, "n", ["Swap", *CONTROLS])
        wins = matrix(m, "right", ["Swap", *CONTROLS])
        values = wins.sum(axis=1)/counts.sum(axis=1)
        best = int(values[1:].argmax())+1
        sizes = counts[:, draws].sum(axis=2)
        valid = np.all(sizes > 0, axis=0)
        rates = wins[:, draws].sum(axis=2)[:, valid]/sizes[:, valid]
        raw = rates[0]-rates[1:].max(axis=0)
        l, h = np.quantile(raw, [.00625, .99375])
        records.append(dict(wait=delay, metric="accuracy", against=CONTROLS[best-1],
                            delta=values[0]-values[best], lo=l, hi=h, empty=int((~valid).sum())))
        y, b = matrix(z, "aligned", ["Swap", "Wait"])
        t, t2 = matrix(z, "total", ["Swap", "Wait"])
        verify(np.array_equal(t, t2), "wave denominators")
        total = t[draws].sum(axis=1)
        ok = total > 0
        change = 10_000*(y-b)[draws].sum(axis=1)[ok]/total[ok]
        l, h = np.quantile(change, [.00625, .99375])
        records.append(dict(wait=delay, metric="extra_per_10000", against="Wait",
                            delta=10_000*(y-b).sum()/t.sum(), lo=l, hi=h, empty=int((~ok).sum())))
    return pd.DataFrame(records)


def run(path):
    verify_inputs()
    path.mkdir()
    raw = join()
    frame = decisions(raw)
    summary, monthly = metrics(frame, False), metrics(frame, True)
    changes = paired(frame, path)
    waves = wave_tables(frame, path)
    intervals = uncertainty(monthly, waves)
    for name, table in [("summary.csv", summary), ("months.csv.gz", monthly),
                        ("changes.csv", changes), ("wave_months.csv", waves),
                        ("intervals.csv", intervals), ("limits.csv", bounds(raw))]:
        save(table, path/name)
    x = summary.query("rule == 'Swap' and window == 'primary'")
    verdict = dict(volume=bool(x.loc[x.side == "all", "issued"].min() >= 600),
                   support=bool(x.loc[x.side != "all", "issued"].min() >= 100),
                   accuracy=bool((x.right*10 >= x.n*7).all()),
                   incremental=bool((intervals.lo.gt(0) & intervals["empty"].eq(0)).all()))
    verdict["passed"] = all(verdict.values())
    (path/"decision.json").write_text(json.dumps(verdict, indent=2, sort_keys=True)+"\n")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
