"""Cross-check the five-minute freshness proxy against observed final active minutes."""
from pathlib import Path
import sys
import pandas as pd
from margin_clock.common import save, check
from .forecast import HERE


def run(output):
    calls = pd.read_csv(HERE/"lock/calls.csv")
    audit = pd.read_csv(HERE/"minute/ages.csv")
    data = pd.read_csv(HERE/"lock/quotes.csv.gz")
    k = ["d", "lag", "ago", "use"]
    active = data[data.lag.isin([0, 5])].merge(audit, on=k, suffixes=("_bar", "_last"), validate="one_to_one")
    check(len(active) == len(audit) == 6504 and (active[["btc_match", "fx_match", "complete"]] == 1).all().all(),
          "minute evidence")
    # Age from the last active minute's end to its own scheduled observation boundary.
    usable = active[active.use == 1]
    check((usable.fx_age_last // 5*5 == usable.fx_age_bar).all() and
          (usable.fx_age_last <= 34).all() and (usable.btc_age <= 4).all(), "age convention")
    rows = []
    for lag in [0, 5]:
        metrics = active[active.lag == lag].groupby("d").agg(
            oldest=("fx_age_last", "max"), btc_oldest=("btc_age", "max"), no_btc=("btc_ok", "min"),
            no_fx=("fx_age_last", "min"), no_local=("local_ok", "min"), ok=("use", "min"))
        c = calls.merge(metrics, on="d", validate="one_to_one")
        check(len(c) == len(calls) and (c.ok == c["source_"+str(lag)]).all(), "joined")
        for window in ("primary", "recent"):
            for cal in ("Swap", "Wait"):
                t = c[(c.window == window) & (c[cal] == 1)]
                s = t[t.ok == 1]
                stale = s.oldest >= 30
                key = "Slow" if lag else "USD"
                rows.append(dict(window=window, calendar=cal, lag=lag, n=len(t), usable=len(s),
                                 fallback=len(t)-len(s), no_btc=t.no_btc.eq(0).sum(), no_fx=t.no_fx.lt(0).sum(),
                                 no_local=t.no_local.eq(0).sum(), btc_max=s.btc_oldest.max(),
                                 fx_median=s.oldest.median(), fx_p95=s.oldest.quantile(.95), fx_max=s.oldest.max(),
                                 ge15=s.oldest.ge(15).sum(), ge30=stale.sum(),
                                 ge30_changed=(stale & s.X.ne(s[key])).sum()))
    save(pd.DataFrame(rows), output)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
