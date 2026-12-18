"""Reconstruct A06 signals, labels, trading cash flows and headline tests from the aligned tape."""
import subprocess
from math import isclose, isnan
from a06 import HOME, checks, source, inputs, np, pd

CLASSES = ["continue", "reverse", "neither"]
PHASES = {"earlier": (95*288, 275*288), "main": (275*288, 365*288),
          "extra": (365*288, 365*288+480)}


def read(name):
    return pd.read_csv(HOME/(name+".csv"), float_precision="round_trip")


def same(a, b):
    assert isclose(a, b, rel_tol=1e-10, abs_tol=1e-8), (a, b)


def money(s, x, y):
    if not s:
        return 0
    buy, sell = (x, y) if s == 1 else (y, x)
    return (sell*.9998*.9995 - buy*1.0002*1.0005)*10000/x


def reconstruct(c):
    last = -100
    keep = {}
    for i in range(4, len(c)):
        if i <= last+12:
            continue
        d = 1 if c[i] > c[i-1] else -1
        if (d*(c[i]-c[i-1]) > 0 and
                d*(c[i]-c[i-3]) >= (.0025-1e-12)*c[i-3] and
                d*(c[i-1]-c[i-4]) < (.0025-1e-12)*c[i-4]):
            last = i
            keep[i] = d
    return keep


def audit_row(row, b, v, buy):
    i, d = row.i, row.d
    x, y = b[i+3, 1], b[i+12, 4]
    assert row.at_ms == b[i+1, 0] and row.decision_ms == b[i+2, 0]
    assert x == row.entry and y == row.finish
    r = [d*(c-x)*1e4/x for c in b[i+3:i+13, 4]]
    label, minutes = "neither", None
    for n, value in enumerate(r, 1):
        if abs(value) >= 50-1e-8:
            label = "continue" if value > 0 else "reverse"
            minutes = n*5
            break
    assert label == row.label
    assert (minutes is None and isnan(row.minutes_to_hit)) or minutes == row.minutes_to_hit
    same(row.forward, max(0, *r))
    same(row.adverse, max(0, *(-z for z in r)))
    same(row.signed, r[-1])
    same(row.initial_bp, d*1e4*(b[i, 4]-b[i-3, 4])/b[i-3, 4])
    same(row.pre_entry_bp, d*1e4*(x-b[i, 4])/b[i, 4])
    same(row.reaction_bp, d*1e4*(b[i+1, 4]-b[i, 4])/b[i, 4])
    if row.ready:
        for span, stored in ((slice(i-2, i+1), row.net15), (slice(i+1, i+2), row.net5)):
            same(stored, d*(2*buy[span].sum()/v[span].sum()-1))
    actions = dict(Abstain=0, Follow=d, Fade=-d,
                   Reaction=d*np.sign(row.reaction_bp), Taker=d*np.sign(row.net5))
    for model in ("Price", "Flow", "Lag", "Prior"):
        if model != "Prior":
            actions[model] = 0
        if not row.ready:
            continue
        p = [getattr(row, model+"_"+c) for c in CLASSES]
        assert min(p)>0
        same(sum(p), 1)
        same(getattr(row, model+"_error"), sum((a-(label == k))**2 for a,k in zip(p, CLASSES)))
        if model != "Prior":
            pred = 1+d*getattr(row, model+"_signed")/1e4
            actions[model] = max([0,1,-1], key=lambda sign: money(sign, 1., pred))
    for name, s in actions.items():
        s = s if row.ready else 0
        assert s == getattr(row, name)
        same(money(s, x, y), getattr(row, name+"_bp"))
    same(money(d if row.ready else 0, b[i+2, 1], y), row.early_follow_bp)


def bootstrap(g, record):
    # Sum seven-day blocks via prefix sums; the thirteenth block has six days.
    day = g.i//288-275
    delta = g.Price_error-g.Flow_error
    starts = np.random.default_rng(1906061).integers(90, size=(10000,13))
    ends = starts+7
    ends[:, -1] -= 1
    def totals(values):
        hist = values.groupby(day).sum().reindex(range(90), fill_value=0).to_numpy()
        cum = np.r_[0, hist, hist].cumsum()
        return (cum[ends]-cum[starts]).sum(axis=1)
    n = totals(day*0+1)
    assert record.valid == (n>0).sum() == 10000
    lo, hi = np.percentile(totals(delta)/n, [1.25,98.75])
    same(record.delta, delta.mean())
    same(record.lo, lo)
    same(record.hi, hi)


def audit_venue(k):
    b, v, buy = source(k)
    keep = reconstruct(b[:, 4])
    missing = ~np.isfinite(v+buy).all(1)
    def usable(i):
        return not missing[i-12:i+2].any()
    calls = read("results/calls").query("venue==@k")
    folds = read("results/folds").query("venue==@k")
    assert len(folds) == 10 and calls.fitted.all()
    for phase, (left, right) in PHASES.items():
        g = calls[calls.phase==phase]
        assert list(zip(g.i, g.d)) == [(i,d) for i,d in keep.items() if left<=i<right-12]
    assert not calls.i.duplicated().any()
    for f in folds.itertuples():
        begin = f.seg*288
        a = [i for i in keep if begin-90*288<=i<begin-12 and usable(i)]
        g = calls[calls.seg==f.seg]
        assert f.fit == len(a) and a[-1]+12 == f.last_label < begin <= g.i.min()
        assert g.i.max()<begin+30*288 and f.n == len(g) and f.ready == g.ready.sum()
        # Censor all observations after the decision in one example per fold.
        i = g[g.ready].i.iloc[-1]
        ix, d = np.array([i]), np.array([keep[i]])
        full = inputs(b,v,buy,ix,d)
        short = inputs(b[:i+2],v[:i+2],buy[:i+2],ix,d)
        for m in full[0]:
            np.testing.assert_array_equal(full[0][m],short[0][m])
        np.testing.assert_array_equal(full[2],short[2])
    for row in calls.itertuples():
        assert usable(row.i) == row.ready
        audit_row(row,b,v,buy)
    bootstrap(calls[calls.phase=="main"], read("results/tests").set_index("venue").loc[k])
    print(k, len(calls), "paths,", len(folds), "folds,", missing.sum(), "invalid tape bars")


def diagnostics():
    g = read("results/calls").query("ready & fitted").copy()
    h = read("volatility/predictions")
    keys = ["venue","phase","seg","i","label"]
    g = g.merge(h,on=keys,validate="one_to_one",how="outer",indicator=True)
    assert (g._merge=="both").all()
    risk = read("diagnostics/risk")
    for r in read("volatility/summary").itertuples():
        z = g[(g.venue==r.venue)&(g.phase==r.phase)]
        p = z[r.model+"_neither"]
        hits = (z.label!="neither")
        flag = p<=.5
        assert (p==.5).sum()==0
        assert r.n==len(z) and r.moved==hits.sum() and r.flagged==flag.sum()
        assert r.hits==(flag & hits).sum()
        assert r.continuation==(flag & (z.label=="continue")).sum()
        assert r.reversal==r.hits-r.continuation
        same(r.movement, ((p-(~hits))**2).mean())
        if r.model=="Price":
            row = risk[(risk.venue==r.venue)&(risk.phase==r.phase)&risk.flag].iloc[0]
            assert row.n==r.flagged and row.moved==r.hits and row.missed==r.moved-r.hits
    print(len(g), "ready cases, movement and direction counts OK")


if __name__ == "__main__":
    checks()
    for name in ("SHA256SUMS","AUDIT.sha256"):
        subprocess.run(["sha256sum","--quiet","-c",name],cwd=HOME,check=True)
    for venue in ("bn","okx"):
        audit_venue(venue)
    diagnostics()
