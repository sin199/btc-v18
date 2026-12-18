"""Simulation controls, paired day-block comparison and marked opportunity ledger."""
from collections import defaultdict
from pathlib import Path
import argparse
from forecast import HERE, ROOT, D, N, EXITS, SENSITIVITY, check, load, predict, np, pd
from boundary import net_bp

POLICIES = ("all_calls", "no_chase", "flat", *EXITS, *SENSITIVITY)


def minute_end(k, b):
    """Align the first one-minute trade close inside each five-minute bar."""
    result = np.full(N, np.nan)
    if k == "bn":
        with np.load(ROOT/"minute.npz") as data:
            v, c = data["v"], data["c"]
        valid = (v > 0).all(axis=1) & (c > 0).all(axis=1)
        valid &= np.isclose(v.sum(1), b[:,5], atol=1e-6, rtol=1e-7) & (c[:,-1] == b[:,4])
        result[valid] = c[valid,0]
    else:
        with np.load(ROOT/"okx-minute.npz") as data:
            a = data["a"]
        x = b[184*D:]
        n, lo, hi, o, h, l, c, v, buy = a.transpose(2,0,1)[:9]
        valid = np.isfinite(a).all((1,2)) & (n > 0).all(1) & (v > 0).all(1)
        valid &= (hi-lo+1 == n).all(1) & (hi[:,:-1]+1 == lo[:,1:]).all(1)
        valid &= (o[:,0] == x[:,1]) & (h.max(1) == x[:,2]) & (l.min(1) == x[:,3])
        valid &= (c[:,-1] == x[:,4]) & np.isclose(v.sum(1), x[:,5], atol=1e-6, rtol=1e-7)
        result[np.flatnonzero(valid)+184*D] = c[valid,0]
    return result


def observe(k, b, forecast):
    a04 = pd.read_csv(HERE.parent/"a04-calibration/results/calls.csv", float_precision="round_trip")
    other = a04.loc[a04.venue == k, ["i","s","venue","phase","seg","entry","finish","net_bp",
        "funding_known","funded_bp","early","hit","t","entry_ms","exit_ms"]]
    assert np.array_equal(other.i, forecast.i)
    f = forecast.merge(other, on=["i","s"], validate="one_to_one")
    assert len(f) == len(other)
    i, s = f.i.to_numpy(), f.s.to_numpy()
    np.testing.assert_array_equal(f.entry, b[i+2,1])
    np.testing.assert_array_equal(f.finish, b[i+12,4])
    np.testing.assert_allclose(f.net_bp, net_bp(s, f.entry, f.finish), atol=1e-9)
    f["decision_ms"] = b[i+1,0].astype("int64")+300000
    f["late_entry"] = b[i+3,1]
    f["mark1"] = s*(minute_end(k,b)[i+2]/f.entry-1)*1e4
    f["mark5"] = s*(b[i+2,4]/f.entry-1)*1e4
    f["net_late"] = net_bp(s, f.late_entry, f.finish)
    f["gross_bp"] = s*(f.finish/f.entry-1)*1e4
    f["all_calls"], f["flat"] = True, False
    for key, (_, fee, slip) in SENSITIVITY.items():
        if key.endswith("cost"):
            f[key+"_net"] = net_bp(s, f.entry, f.finish, fee, slip)
            f[key+"_late"] = net_bp(s, f.late_entry, f.finish, fee, slip)
    return f


def summary(f, policy):
    take = f[policy]
    g = f[take]
    fee_case = policy.endswith("cost")
    net = f[policy+"_net"] if fee_case else f.net_bp
    late = f[policy+"_late"] if fee_case else f.net_late
    missed, kept = net[~take], net[take]
    saved, forgone = -missed.clip(upper=0).sum(), missed.clip(lower=0).sum()
    assert np.isclose(kept.sum()-net.sum(), saved-forgone)
    ans = dict(method=policy, n=len(f), accepted=len(g), skipped=len(missed),
        skipped_positive=(missed>0).sum(), skipped_nonpositive=(missed<=0).sum(),
        skipped_zero=(missed==0).sum(), saved_sum_bp=saved, forgone_sum_bp=forgone,
        early=g.early.sum(), missed_early=f.early.sum()-g.early.sum(), matched=g.hit.sum(),
        accepted_bp=kept.mean(), per_call_bp=kept.sum()/len(f), change_bp=(saved-forgone)/len(f),
        late_per_call_bp=late[take].sum()/len(f), accepted_positive=(kept>0).sum(),
        mark1_n=g.mark1.count(), mark1_bp=g.mark1.mean(), mark5_bp=g.mark5.mean(),
        tail5_bp=kept.nsmallest(int(np.ceil(.05*len(kept)))).mean(),
        funded_n=g.funding_known.sum() if not fee_case else 0,
        funded_bp=g.funded_bp.mean() if not fee_case else np.nan)
    if policy+"_bound" in g:
        ans["beyond"] = (g.s*(g[policy+"_bound"]-g.entry) <= 0).sum()
        ans["eligible_estimates"] = f[policy+"_bound"].count()
    if policy in EXITS:
        ans["forecast_bp"] = g[policy+"_expected_bp"].mean()
        ans["realized_at_quote_bp"] = net_bp(g.s, g.c1, g.finish).mean()
    return ans


def interval(f, start, stop):
    days = stop-start
    day = f.i.to_numpy()//D-start
    assert day.min() >= 0 and day.max() < days
    delta = (f.Response.astype(int)-f.Frozen.astype(int))*f.net_bp
    rng = np.random.default_rng(190505)
    blocks = rng.integers(0, days, size=(10000,(days+6)//7,1))
    draw = ((blocks+np.arange(7))%days).reshape(10000,-1)[:,:days]
    num = np.bincount(day, weights=delta, minlength=days)[draw].sum(1)
    den = np.bincount(day, minlength=days)[draw].sum(1)
    values = num[den>0]/den[den>0]
    lo, hi = np.quantile(values,[.0125,.9875])
    return dict(delta=delta.mean(), lo=lo, hi=hi, valid=len(values))


def run(out):
    check()
    table = defaultdict(list)
    calls = []
    for venue in ("bn", "okx"):
        b, idx, sides = load(venue)
        f = observe(venue, b, predict(b[:,4], idx, sides))
        calls.append(f)
        periods = {}
        for phase, start, stop in (("earlier",155,275), ("main",275,365)):
            tag = dict(venue=venue, phase=phase)
            g = f[f.phase == phase]
            periods[phase] = interval(g, start, stop)
            groups = [("total","all",g), ("side","long",g[g.s==1]), ("side","short",g[g.s==-1])]
            for column in ("state","seg"):
                groups += [(column,str(value),sub) for value,sub in g.groupby(column)]
            for typ, value, sub in groups:
                for p in POLICIES:
                    table[typ].append(dict(**tag, group=value, **summary(sub,p)))
            for frozen in (True, False):
                for response in (True, False):
                    sub = g[(g.Frozen==frozen) & (g.Response==response)]
                    if len(sub):
                        table["switches"].append(dict(**tag, frozen=frozen, response=response,
                                                     **summary(sub, "all_calls")))
        main = f[f.phase=="main"]
        candidate = (main.net_bp*main.Response).mean()
        test = periods["main"]
        marg = {key:candidate-(main.net_bp*main[key]).mean()
                for key in ("all_calls","Reset","no_chase","flat")}
        passed = (test["valid"]>=9900 and test["lo"]>0 and periods["earlier"]["delta"]>0
                  and min(marg.values())>0 and main.Response.sum()>=50)
        table["tests"].append(dict(venue=venue, **test, earlier=periods["earlier"]["delta"],
                                  **{"vs_"+k:v for k,v in marg.items()}, passed=passed))
    out.mkdir(exist_ok=False,parents=True)
    pd.concat(calls, ignore_index=True).to_csv(out/"calls.csv",index=False)
    for key, rows in table.items():
        pd.DataFrame(rows).to_csv(out/(key+".csv"),index=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    run(parser.parse_args().output)
