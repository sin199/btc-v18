"""Read-only cross-check of archived V19 candidate tests. No deployment actions."""
import argparse
import csv
from datetime import date, timedelta
from pathlib import Path
import subprocess
import pandas as pd
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
# Original test fields, not scores pooled across different objectives.
STUDIES = {
    "W01": ("v19-window", "timing", "passed", "net_positive"),
    "W02": ("w02-liquidity", "ranking", "alerts", "direction_net"),
    "W03": ("w03-abstain", "improvement", "alerts", "positive"),
    "W04": ("w04-silence", "significant", "passed", "positive"),
    "W05": ("w05-absorption", "gain", None, "historical_pass"),
    "W06": ("w06-regimes", "increment", "alert_constraints", "trading_history"),
    "A06": ("a06-flow", "increment", None, "historical_gate"),
}
W06 = ROOT / STUDIES["W06"][0]


def matrix():
    out = []
    for name, (folder, primary, alerts, economic) in STUDIES.items():
        here = ROOT/folder
        subprocess.run(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd=here, check=True)
        with (here/"results/tests.csv").open() as f:
            records = list(csv.DictReader(f))
        assert sorted(r["venue"] for r in records) == ["bn", "okx"]
        for row in records:
            def flag(k):
                if k is None:
                    return "NA"
                assert row[k] in ("True", "False")
                return row[k]
            out.append(dict(study=name, venue=row["venue"], field=primary,
                            improvement=flag(primary), alert_field=alerts or "NA",
                            alerts=flag(alerts), economics_field=economic,
                            economics=flag(economic), lo=row["lo"], hi=row["hi"]))
    return pd.DataFrame(out)


def read(path):
    return pd.read_csv(W06/path, float_precision="round_trip").query("phase == 'main'")


def check_main():
    pairs = read("results/paired.csv")
    notices = read("results/alerts.csv.gz")
    moves = read("results/events.csv.gz")
    summary = read("results/summary.csv").query("side == 'all'").set_index(["venue","method"])
    concentration = read("diagnostics/concentration.csv").set_index(["venue","method"])
    decisions = pd.read_csv(W06/"results/tests.csv").set_index("venue")
    assert not pairs.duplicated(["venue", "i"]).any()
    out = []
    for v in ("bn", "okx"):
        base = pairs[pairs.venue==v].set_index("i")
        assert (base.day == base.index//288).all()
        for m in ("Neutral","StateNet","PoolNet"):
            a = notices[(notices.venue==v)&(notices.method==m)].set_index("i")
            e = moves[(moves.venue==v)&(moves.method==m)].set_index("e")
            ref = summary.loc[v,m]
            assert a.index.is_unique and e.index.is_unique
            assert len(e)==ref.events and len(a)==ref.n
            assert set(a.index)==set(base.index[base[m]!=0])
            assert (a.s==base.loc[a.index,m]).all()
            hits = e[e.hit]
            assert hits.i.is_unique and set(hits.i)==set(a.index[a.hit])
            assert (hits.index==a.loc[hits.i,"event"].to_numpy()).all()
            assert (hits.d.to_numpy()==a.loc[hits.i,"s"].to_numpy()).all()
            early = (hits["first"]-hits.i >= 2)
            assert (hits.i<hits["first"]).all() and (hits.index-hits.i>=2).all()
            assert (early==hits.early).all() and set(a.index[a.early])==set(hits.i[early])
            assert len(hits)==ref.hits and early.sum()==ref.early
            # Entry five minutes after decision. Charge fees on actual slipped amounts.
            buy = np.where(a.s>0,a.entry,a.finish)*1.0002
            sell = np.where(a.s>0,a.finish,a.entry)*.9998
            net = (sell*.9995-buy*1.0005)*1e4/a.entry
            np.testing.assert_allclose(net,a.net_bp,atol=1e-7,rtol=0)
            all_net = net.reindex(base.index,fill_value=0)
            np.testing.assert_allclose(all_net,base[m+"_bp"],atol=1e-7,rtol=0)
            best = all_net.groupby(base.day).sum().idxmax()
            without = all_net[base.day!=best].mean()
            prev = concentration.loc[v,m]
            np.testing.assert_allclose([ref.net_bp,ref.false_rate,prev.per_original,prev.omit_best],
                [net.mean(),1-len(hits)/len(a),all_net.mean(),without],atol=1e-7,rtol=0)
            assert best == prev.best_day and a.index.to_series().floordiv(288).nunique()==prev.days
            out.append(dict(venue=v, method=m, opportunities=len(base), sent=len(a),
                active_days=int(prev.days), events=len(e), hits=len(hits), early=int(early.sum()),
                unpaired=len(a)-len(hits), net_per_sent_bp=net.mean(),
                net_per_opportunity_bp=all_net.mean(), best_day=date(2025,12,16)+timedelta(days=int(best)),
                omit_best_day_per_opportunity_bp=without))
        old = summary.loc[v,"Neutral"]
        test = summary.loc[v,"StateNet"]
        limits = test.hits>=old.hits and test.early>=old.early and test.false_rate<=old.false_rate
        assert limits == decisions.loc[v,"alert_constraints"]
    return pd.DataFrame(out)


if __name__=="__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    p = argparse.ArgumentParser()
    p.add_argument("--output", type=Path, required=True)
    dest = p.parse_args().output
    gates, core = matrix(), check_main()
    dest.mkdir(exist_ok=False, parents=True)
    gates.to_csv(dest/"criteria.csv",index=False)
    core.to_csv(dest/"comparison.csv",index=False,float_format="%.6f")
    print(core.to_string(index=False))
