"""A04 historical research. Only local, frozen inputs. No order or notification code."""
import argparse
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from hashlib import sha256
import numpy as np
import pandas as pd

from calibration import DAY, sequential, assess, paired_difference
from economics import economics

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
W03 = HERE.parent/"w03-abstain"/"results"
RANGES = dict(earlier=(155,275), main=(275,365), extra=(366,367))


def check():
    if not __debug__:
        raise RuntimeError("Run without -O")
    for line in (HERE/"INPUTS.sha256").read_text().splitlines():
        wanted, path = line.split("  ")
        if sha256((HERE/path).read_bytes()).hexdigest() != wanted:
            raise ValueError(path)


def read(name):
    return pd.read_csv(W03/(name+".csv.gz"), float_precision="round_trip")


def tape(venue):
    name, width = ("binance.bin", 10) if venue == "bn" else ("okx.bin", 9)
    b = np.fromfile(ROOT/name, dtype="<f8").reshape(-1, width)
    assert b.shape[0] == 365*DAY and (np.diff(b[:, 0]) == 300000).all()
    assert np.isfinite(b[:, :5]).all() and (b[:, 1:5] > 0).all()
    return b


def observed(venue):
    scores = read("scored")
    f = scores[scores.venue == venue].sort_values("i").reset_index(drop=True)
    f["p_profit"] = np.where(f.Neutral == 1, f.p_winL, f.p_winS)
    f["profit"] = np.where(f.Neutral == 1, f.winL, f.winS)
    f["p_path"] = f.score
    events = read("events")
    events = events[(events.venue == venue) & (events.method == "Neutral")]
    alerts = read("alerts")
    a = alerts[(alerts.venue == venue) & (alerts.method == "Neutral")].sort_values("i")
    np.testing.assert_array_equal(a[["i", "s"]], f[["i", "Neutral"]])
    np.testing.assert_array_equal(f.profit, a.net_bp > 0)
    np.testing.assert_array_equal(f.original_early, a.early)
    np.testing.assert_array_equal(f.original_hit, a.hit)
    # W03 selected no calls in the supplement. Don't silently include new data.
    assert not (a.phase == "extra").any()
    cols = ["i","phase","venue","seg","cal","warm","Neutral","p_path","p_vol",
            "p_event","p_profit","event","profit"]
    raw = f[cols].merge(a.drop(columns=["seg","method","event","high","trending"]),
                        on=["i","venue","phase"], validate="one_to_one")
    matched = events.loc[events.hit, ["i","e","first","minutes_before"]]
    raw = raw.merge(matched, on="i", how="left", validate="one_to_one")
    assert (raw.hit == raw.e.notna()).all()
    assert (raw.early == (raw.minutes_before >= 10)).all()
    return raw, events


def similarity(tables, venue):
    data = pd.read_csv(HERE.parent/"a03-liquidity/results/alerts.csv")
    x = data[(data.market == venue) & data.method.isin(["Neutral","Price","R15"])]
    wide = x.pivot(index="i", columns="method", values="s")
    for k, v in combinations(wide, 2):
        pair = wide[[k, v]].dropna()
        union = len(wide[[k, v]].dropna(how="all"))
        tables["overlap"].append(dict(venue=venue, left=k, right=v, union=union,
            both=len(pair), equal=(pair[k] == pair[v]).sum(), fraction=len(pair)/union))


def replay(dest):
    check()
    tables = defaultdict(list)
    for venue in ("bn", "okx"):
        b = tape(venue)
        raw, events = observed(venue)
        record = sequential(raw)
        f = record.merge(raw, on="i", validate="one_to_one")
        assert len(f) == (raw.i >= 155*DAY).sum() and (f.last_label < f.i).all()
        f["exit_ms"] = f.t+3600000
        f["entry_ms"] = f.t+300000
        tables["calls"].extend(f.to_dict("records"))
        similarity(tables, venue)
        tests = {}
        for phase, (start, end) in RANGES.items():
            g = f[f.phase == phase]
            assert g.i.between(start*DAY, end*DAY-13).all()
            ev = events.loc[(events.phase == phase) & (events.e >= start*DAY+12)]
            tables["coverage"].append(dict(venue=venue, phase=phase, alerts=len(g), events=len(ev),
                start=start, stop=end, hits=g.hit.sum(), early=g.early.sum()))
            if g.empty:
                assert phase == "extra"
                continue
            assess(g, tables, venue, phase)
            economics(g, b, end, tables, venue, phase)
            tests[phase] = paired_difference(g, start, end)
        test = tests["main"]
        tables["tests"].append(dict(venue=venue, **test, previous_delta=tests["earlier"]["delta"],
            passed=test["valid"] >= 9900 and test["lo"] > 0 and test["vs_frequency"] > 0
            and tests["earlier"]["delta"] > 0))
    dest.mkdir(exist_ok=False, parents=True)
    for name, data in tables.items():
        pd.DataFrame(data).to_csv(dest/(name+".csv"), index=False, lineterminator="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    replay(parser.parse_args().output)
