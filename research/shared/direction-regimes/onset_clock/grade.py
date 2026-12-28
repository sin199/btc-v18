"""Descriptive endpoints, paired delays, diagnostics, costs, omissions and inference."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .source import save, dump, check, M, SPANS
from .measurement import calls, tables, KEY, ARMS, pair, reproduce_h
from .coverage import coverage
from .inference import by_month, frequency, compare
from .quotes import PRIMARY

COUNTS = ("right flat missing abstain priced funded event_tied time_changed positive stress_positive "
          "flag pre_move early tie no_touch fast first_correct first_opposite").split()
MEANS = ["gross_bp","funding_bp","net_bp","stress_bp","boundary_net_bp"]
PAIR = ("both_right both_early both_pre_move both_priced correctable conflict flat_or_missing "
        "same_return_sign max_right_sum lost gained").split()


def strata(g):
    yield "all",g
    yield "long",g[g.direction==1]
    yield "short",g[g.direction==-1]


def totals(g):
    n = len(g)
    denom = n or np.nan
    out = dict(n=n,accuracy=g.right.sum()/denom,eligible=g.direction.ne(0).sum())
    out.update({key:g[key].sum() for key in COUNTS if key in g})
    out.update({key:g[key].mean() for key in MEANS})
    out["lower_flagged"] = (g.right & (g.flag==0)).sum()/denom
    out["upper_flagged"] = (g.right | (g.flag==1)).sum()/denom
    out["positive_share"] = g.positive.sum()/(g.priced.sum() or np.nan)
    return out


def overview(first,aggr):
    records = []
    for table in (first,aggr):
        for key,g in table.groupby(["mode","used",*KEY]):
            ids = dict(zip(["mode","used",*KEY],key,strict=True))
            for side,subset in strata(g):
                records.append(dict(**ids,group=side,**totals(subset)))
    return pd.DataFrame(records)


def paired_metrics(pairs):
    rows = []
    for (w,m,u),g in pairs.groupby(["window","method","used"]):
        extra = []
        if m=="K" and u==1:
            extra = [("V_trigger",g[g.volume_at_t==1]),("no_V_trigger",g[g.volume_at_t==0])]
        for name,h in [*strata(g),*extra]:
            n = len(h)
            z = n or np.nan
            counts = {key:h[key].sum() for key in PAIR}
            rows.append(dict(window=w,method=m,used=u,group=name,n=n,
                             right_180=h.right_180.sum(),right_360=h.right_360.sum(),**counts,
                             both_rate=h.both_right.sum()/z,early_rate=h.both_early.sum()/z,
                             oracle_both=h.same_return_sign.sum()/z,
                             oracle_average=h.max_right_sum.sum()/(2*z)))
    return pd.DataFrame(rows)


def compare_quotes(first,alternative):
    keys = ["window","method","t","lag","direction","wait_s","used","flag"]
    paired = first[first.used==1].merge(alternative,on=keys,validate="1:1",suffixes=("","_alt"))
    check(len(paired)==len(alternative),"price pairing")
    is_wait = alternative["mode"].eq("wait").all()
    out = []
    for (w,m,d),g in paired.groupby(KEY):
        extra = []
        if is_wait:
            extra = [("off_grid",g[g.wait_s>0])]
            extra.extend(("wait_"+str(k),g[g.wait_s==k]) for k in range(0,241,60))
            aligned = g[g.wait_s==0]
            for col in ["right","entry_ms","entry","net_bp","funded","end_ms","end"]:
                np.testing.assert_array_equal(aligned[col].values,aligned[col+"_alt"].values)
            check(g.end_ms.eq(g.end_ms_alt).all(), "wait must not move endpoint")
        for name,h in [*strata(g),*extra]:
            matched = h.priced & h.priced_alt
            lost = h.right & ~h.right_alt
            gain = ~h.right & h.right_alt
            check(h.right.sum()+gain.sum()-lost.sum()==h.right_alt.sum(), "price change identity")
            x = h[matched]
            out.append(dict(window=w,method=m,lag=d,group=name,n=len(h),both_priced=matched.sum(),
                            original=h.right.sum(),alternate=h.right_alt.sum(),lost=lost.sum(),
                            gained=gain.sum(),net_bp=x.net_bp.mean(),alternate_bp=x.net_bp_alt.mean(),
                            net_delta_bp=(x.net_bp_alt-x.net_bp).mean(),missing=h.missing_alt.sum(),
                            positive=h.positive_alt.sum(),stress_positive=h.stress_positive_alt.sum(),
                            funding_changed=(h.funded!=h.funded_alt).sum(),
                            lag_ms=(x.entry_ms_alt-x.entry_ms).median()))
    return pd.DataFrame(out)


def overlaps(pairs):
    records = []
    for w in SPANS:
        sub = pairs[(pairs.window==w)&(pairs.used==1)]
        base = sub[sub.method=="K"].set_index("t")
        for label in ("C","V","H"):
            other = sub[sub.method==label].set_index("t")
            joined = base.join(other,how="inner",rsuffix="_other")
            dt = other.index.to_numpy()
            k = base.index.to_numpy()
            lo = dt.searchsorted(k-30*M)
            hi = dt.searchsorted(k+30*M,side="right")
            records.append(dict(window=w,other=label,n_k=len(base),n_other=len(other),same_t=len(joined),
                                agree=joined.direction.eq(joined.direction_other).sum(),
                                within_30m=(hi>lo).sum(),k_only=(hi==lo).sum()))
    return pd.DataFrame(records)


def run(market,dest):
    check(not dest.exists(),"new results directory required")
    first,aggr,wait = tables(market)
    old = reproduce_h(first)
    pairs = pair(first)
    by = by_month(first,pairs)
    ci,decision = compare(by)
    wave,delta,detail = coverage(calls())
    outputs = {
        "ledger.csv.gz":first, "aggressive.csv.gz":aggr, "wait.csv.gz":wait,
        "summary.csv":overview(first,aggr), "paired.csv":paired_metrics(pairs),
        "monthly.csv":by, "frequency.csv":frequency(by), "contrasts.csv":ci,
        "waiting.csv":compare_quotes(first,wait), "side_price.csv":compare_quotes(first,aggr),
        "overlap.csv":overlaps(pairs), "coverage.csv":wave, "wave_changes.csv":delta,
        "wave_ledger.csv.gz":detail}
    dest.mkdir(parents=True)
    for path,frame in outputs.items():
        save(frame,dest/path)
    dump(dict(**decision,previous_H=old),dest/"decision.json")
    print(decision)
    print(ci.to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
