"""Check S10 predictors from closed windows. Does not read scored outcomes.

Run in the s10 directory.
"""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from scipy.special import expit

sys.path.insert(0, str(Path.cwd()))
import model


def independent(f, s):
    """Single observation, 289 bars, independent of all pandas rolling state."""
    assert len(f) == len(s) == 289
    x, v, b = f.T
    y, w, d = s.T
    assert np.all(v > 0) and np.all(w > 0)
    x, y = np.log(x) * 1e4, np.log(y) * 1e4
    changes = np.diff(x)
    vol = max(np.mean(changes ** 2) ** .5, 1.)
    prem = x - y
    basis = (prem[-1] - np.mean(prem[-96:])) / max(.4, np.std(prem[-96:], ddof=1))
    p = {}
    other = dict(basis=basis)
    space = dict(log_sigma=np.log(vol), spread=abs(basis))
    for k in (1, 3, 6, 12, 48):
        delta = x[-1] - x[-k - 1]
        move = delta / (np.sqrt(k) * vol)
        eff = delta / max(np.abs(changes[-k:]).sum(), .01)
        u = 2 * b[-k:].sum() / v[-k:].sum() - 1
        z = 2 * d[-k:].sum() / w[-k:].sum() - 1
        a, h = [np.log(max(q[-k:].mean(), .01) / max(q[-288:].mean(), .01))
                for q in (v, w)]
        def extend(dest, **kw):
            dest.update({f"{key}_{k}":val for key,val in kw.items()})
        extend(p, change=move, eff=eff, taker=u, impact=move*a,
               impulse=move*abs(eff), absorb=u*abs(move))
        extend(other, cash=(y[-1]-y[-1-k])/(np.sqrt(k)*vol),
               diff=prem[-1]-prem[-1-k], spot=z, lead=move*(h-a),
               gap=z-u, align=move*u*z, squeeze=basis*abs(move),
               divergence=move*abs(z-u))
        extend(space, amplitude=abs(move), volume=a, activity=h,
               noise=np.abs(changes[-k:]).mean()/vol, pressure=abs(u-z))
    return {"P":p, "S":{**p, **other}, "space":space}


def compare(table, features, cfg):
    def value(k):
        rule = cfg[k]
        z = np.array([features[k][col] for col in rule["names"]])
        z = np.clip((z - rule["center"]) / rule["scale"], -5., 5.)
        return np.dot(z, rule["weights"]) + rule["bias"]
    p, s, m = map(value, ("P", "S", "space"))
    prob = expit(m)
    hit = expit(abs(s)*cfg["S"]["slope"])
    j = np.sign(s) * (abs(s)>=cfg["S"]["cut"]) * (prob>=cfg["space"]["cut"])
    assert (table.P,table.S,table.J) == (np.sign(p),np.sign(s),j)
    err = abs(np.array([table.strength, table.p_space, table.p_hit]) - [abs(s),prob,hit])
    assert max(err)<1e-7
    return max(err)


def reject(fn):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError("malformed data accepted")


def run():
    cfg = json.loads(Path("locked/weights.json").read_text())
    calls = pd.read_csv("locked/calls.csv.gz")
    for era in ("prior","90d"):
        f, s = model.inputs(era)
        if era == "prior":
            train_f = f.loc[:model.utc("2024-09-01")]
            for h in model.H:
                idx = train_f.index.to_numpy()
                tr, ca = model.boundaries(idx,np.ones(len(idx),bool),h)
                first_test = calls.loc[calls.era.eq(era),"t"].min()
                assert idx[ca].min() - (idx[tr].max()+(5+h)*60000) >= 3600000
                assert first_test - (idx[ca].max()+(5+h)*60000) >= 3600000
                assert cfg[str(h)]["latest_label"] == idx[ca].max()+(5+h)*60000
            reject(lambda: model.fit(f,s))

        xx = calls[calls.era.eq(era)].set_index(["h","t"]).sort_index()
        assert xx.index.is_unique
        times = xx.loc[30].index
        loc = f.index.get_indexer(times)
        assert loc.min() >= 288
        diff = np.diff(times)
        assert (diff == 300000).all()
        invalid = np.r_[0, np.cumsum((f.vol.to_numpy()==0)|(s.vol.to_numpy()==0))]
        mask = invalid[loc+1] == invalid[loc-288]
        for h in model.H:
            rows = xx.loc[h]
            assert (rows.index == times).all()
            assert rows[["strength","p_hit","p_space"]].notna().all(axis=1).eq(mask).all()
            assert rows[["P","S","J"]][~mask].eq(0).all().all()
        cuts = set(np.linspace(0,len(loc)-1,96,dtype=int))
        for k in np.flatnonzero(np.diff(mask)):
            cuts.update([k,k+1])
        count = tested = 0
        maxerr = 0
        for k in sorted(cuts):
            end = loc[k]+1
            part = slice(end-289,end)
            a,b = f.iloc[part].copy(),s.iloc[part].copy()
            if not mask[k]:
                reject(lambda:model.decide(a,b,cfg))
                continue
            feats = independent(a.to_numpy(),b.to_numpy())
            count += 1
            if count%12 == 1:
                fresh = model.decide(a,b,cfg)
                tested += 1
                for h in model.H:
                    row = xx.loc[(h,times[k])]
                    for key,val in fresh[h].items():
                        assert abs(row[key]-val)<1e-7
            for h in model.H:
                maxerr = max(maxerr, compare(xx.loc[(h,times[k])], feats, cfg[str(h)]))
        reject(lambda:model.decide(a,b.set_axis(b.index+300000),cfg))
        reject(lambda:model.decide(a.iloc[1:],b.iloc[1:],cfg))
        a.iloc[0,1:] = 0.
        reject(lambda:model.decide(a,b,cfg))
        print(era, "times", len(times), "invalid", (~mask).sum(), "manual recalc", count,
              "truncated model",tested,"max error",maxerr)


if __name__ == '__main__':
    run()
