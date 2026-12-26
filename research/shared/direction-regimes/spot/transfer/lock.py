"""Apply the pre-existing two heads on the different phase. No test labels or old clock proximity."""
from pathlib import Path
import sys
import json
import pandas as pd
import numpy as np

from spot.transfer.archive import load, clocks
from spot.source import HERE, STEP, require
from spot.mismatch.minutes import references
from spot.quality.reconcile import compute, scores
from spot.prints.fit import summarize
from spot.prints.quote import verify_lock


def decide(base, x, ref, weights):
    t = base.t.values
    require(x.shape == (len(base),120,14), 'excessive view')
    ev = compute(t, x, ref)
    valid = ev.status.eq('ok').to_numpy()
    obs = summarize(base, x[:, :90].copy())
    raw = scores(obs, valid, weights)
    f = raw[['t','G','usable','A','B']].copy()
    f['F'] = (valid & (f.G < 0) & (f.B > 0)).astype(int)
    f['short_rest'] = (valid & (f.G < 0) & (f.B <= 0)).astype(int)
    f['A_conflict'] = (valid & (f.G < 0) & (f.A > 0)).astype(int)
    f['long_conflict'] = (valid & (f.G > 0) & (f.B < 0)).astype(int)
    f['prior15'] = base.s15.values
    f['prior90'] = np.where(valid, np.sign(obs.last30 - base.previous), 0)
    require(np.array_equal(f.F+f.short_rest, (valid & (f.G < 0)).astype(int)), 'short partition')
    return obs, ev, f


def run(cache, monthly, source, out):
    verify_lock(HERE/'prints/locked')
    weights = json.loads((HERE/'prints/locked/coef.json').read_text())
    base = clocks()
    t = base.t.values
    keys = t[:,None]+np.array([-STEP,0,STEP])
    bars = references(monthly, keys.ravel()).to_numpy().reshape(len(t),3,7)
    base['previous'] = bars[:,0,3]
    require((base.previous>0).all() and (bars[:,0,4]>0).all(), 'missing previous minute')
    ref = np.concatenate([keys[:,1:,None], keys[:,1:,None]+STEP-1,bars[:,1:]], axis=2)
    x = load(cache,source,120)
    obs, ev, f = decide(base,x,ref,weights)
    # Corrupt only the last 30 s and the corresponding checksum consistently. Features must not change.
    alt, expected = x.copy(), ref.copy()
    alt[:,90:,5] += (alt[:,90:,8] > 0)
    extra = (alt[:,90:,8] > 0).sum(1)
    expected[:,1,6:8] += extra[:,None]
    obs2, ev2, f2 = decide(base,alt,expected,weights)
    require(extra.sum()>0 and ev.status.equals(ev2.status),'invalid metamorphic test')
    pd.testing.assert_frame_equal(obs,obs2)
    pd.testing.assert_frame_equal(f,f2)
    _, bad, rejected = decide(base,alt,ref,weights)
    changed = (extra > 0) & ev.status.eq('ok').values
    require((rejected.loc[changed,['A','B','F','usable']].values==0).all()
            and not bad.status[changed].eq('ok').any(), 'quality bypass')
    report = dict(alarms=len(t), valid=int(f.usable.sum()), consistent_edits=int((extra>0).sum()),
                  unstable_forecasts=0, failed_checks=int(changed.sum()), old_quality_criteria='recorded_only')
    out.mkdir()
    ev.to_csv(out/'evidence.csv', index=False)
    obs.to_csv(out/'inputs.csv', index=False)
    f.to_csv(out/'decisions.csv', index=False)
    (out/'guard.json').write_text(json.dumps(report,indent=2,sort_keys=True)+'\n')
    print(report, f[['F','short_rest','A_conflict','long_conflict']].sum().to_dict())


if __name__ == '__main__':
    run(*map(Path,sys.argv[1:]))
