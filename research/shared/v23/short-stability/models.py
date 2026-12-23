"""Fixed price baseline, four optional inputs, time-ordered rank selection."""
from pathlib import Path
from math import comb
from concurrent.futures import ProcessPoolExecutor
import sys, subprocess, json
ROOT = Path(__file__).resolve().parent
DUAL = ROOT.parent/'dual-clock'
sys.path.insert(0,str(DUAL))
import dual
from dual import BASE,base,read,oi,pd,np,MIN,DAY,STEP,GZIP,day0,expit,WINDOWS
EXTRA = ['last','outside','eff','cluster']
FEATURES = oi.PRICE+EXTRA
assert FEATURES==dual.FEATURES
HISTORY = {2022:('2022-09-18',360),2023:('2023-09-18',360),**WINDOWS}
TAPE = np.array([day0(d)+i for d,n in HISTORY.values() for i in range(n)])
assert np.all(np.diff(TAPE)>0) and TAPE[540]==day0('2024-03-16') and TAPE[720]==day0('2024-09-17')
MASKS = list(range(16))


def check(*names):
    dual.check('LOCK','FACTORS','PRINTS')
    for tag in ['INPUTS',*names]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],check=True,cwd=ROOT)


def shape(venue,year,metrics,until=None,labels=False):
    b,m,v,_ = oi.market(venue,year)
    # The previous function deliberately removes 12 bars at the end of every segment.
    stop = len(b) if until is None else (275+until)*288
    b,m,v = b.iloc[:stop],m[:5*stop],v[:stop-12]
    q = dual.candidates(b,m,v).query("route=='R'").copy()
    q['ready'] = oi.append_metrics(q.copy(),metrics).ready
    q = q[q.ready].copy().assign(year=year,venue=venue)
    q['day'] = (q.t-STEP)//DAY
    q['ix'] = np.searchsorted(TAPE,q.day)
    q['bar'] = q.ix*288+(q.j%288)
    assert (TAPE[q.ix]==q.day).all() and (q.day==day0(HISTORY[year][0])+q.j//288-275).all()
    q = q[['venue','year','t','j','day','ix','bar','side',*FEATURES]]
    if labels:
        q = oi.train_labels(q,m)
        q['ok'] = v[q.j.values]
        q['hit'] &= q.ok
        q['sustained'] &= q.ok
    return q


def development(venue,metrics):
    q = pd.concat([shape(venue,2022,metrics,labels=True),shape(venue,2023,metrics,180,True)],
                  ignore_index=True)
    frozen = read(base.OLD/'locked/training.csv.gz')
    baseline = frozen[frozen.venue==venue]
    valid = q[q.ok]
    for col in ['side','t','j','hit','sustained',*oi.PRICE]:
        np.testing.assert_array_equal(valid[col].values,baseline[col].values)
    assert q.ix.max()==539 and q.t.max()+60*MIN<=TAPE[540]*DAY
    return q


def columns(mask):
    return oi.PRICE+[name for i,name in enumerate(EXTRA) if mask&(1<<i)]


def estimate(q):
    assert q.ok.all() and len(q)>=150 and q.side.nunique()==1 and q.venue.nunique()==1
    return {mask:oi.estimate(q,columns(mask)) for mask in MASKS}


def scores(x,models):
    s,ph = [],[]
    for model in models.values():
        z = np.clip((x[model['cols']].values-model['mean'])/model['sd'],-5,5)
        a,b = [expit(z@h[1:]+h[0]) for h in (model['hit'],model['sustained'])]
        s.append((a+b)/2)
        ph.append(a)
    return np.column_stack(s),np.column_stack(ph)


def rank(x,s,start,stop):
    assert x.t.is_monotonic_increasing and x.t.is_unique and x.ix.between(start-90,stop-1).all()
    assert len(x)==len(s) and np.isfinite(s).all()
    mx = pd.DataFrame(s).groupby(x.ix.to_numpy()).max().reindex(range(start-90,stop)).fillna(-np.inf)
    dis = np.column_stack([base.rolling(mx[i].values,33) for i in mx])
    idx = x.ix.values-start
    chosen = np.zeros_like(s,dtype=bool)
    cuts = np.full_like(s,np.inf)
    cuts[idx>=0] = dis[idx[idx>=0]]
    for i in range(s.shape[1]):
        chosen[:,i] = base.crosses(idx,s[:,i],cuts[:,i])
    return chosen,cuts


def shapley(z):
    assert len(z)==16
    vals = []
    for i in range(4):
        step = 1<<i
        vals.append(sum((z[j+step]-z[j])/(4*comb(3,j.bit_count())) for j in MASKS if not j&step))
    np.testing.assert_allclose(sum(vals),z[-1]-z[0],atol=1.e-12,rtol=0)
    return vals


def compare(x,flags,p):
    assert (x.ix.values>=0).all()
    truth = x.hit.values
    ok = x.ok.values
    rows = []
    for i in MASKS:
        take = flags[:,i]
        add = take&~flags[:,0]
        lost = ~take&flags[:,0]
        rows.append(dict(mask=i,n=int(take.sum()),right=int(truth[take].sum()),
                         missing=int((~ok&take).sum()),acc=truth[take].mean() if take.any() else np.nan,
                         brier=np.mean((p[ok,i]-truth[ok])**2),
                         added=int(add.sum()),added_right=int(truth[add].sum()),
                         dropped=int(lost.sum()),dropped_right=int(truth[lost].sum())))
    return pd.DataFrame(rows)


def attribution(fit,rows,test,heads):
    cells = rows.set_index('mask')
    assert cells.n.min()>0
    sa,sb = [shapley(cells[c].values) for c in ['acc','brier']]
    factors = []
    for i,key in enumerate(EXTRA):
        mask = 1<<i
        z = cells.loc[mask]
        h = heads[mask]
        train = fit[key].values
        other = test[key].values
        factors.append(dict(feature=key,train_n=len(train),test_n=len(other),
                            train_mean=train.mean(),test_mean=other.mean(),mean_z=(other.mean()-train.mean())/train.std(),
                            sd_ratio=other.std()/train.std(),hit_coef=h['hit'][-1],sustain_coef=h['sustained'][-1],
                            brier_change=z.brier-cells.loc[0,'brier'],lift=z.acc-cells.loc[0,'acc'],
                            marginal_acc=sa[i],marginal_brier=sb[i]))
    return factors
