"""One equal blend of the original price ranking with a 360-day fit, refit every 30 days."""
from models import (ROOT,BASE,base,oi,pd,np,MIN,DAY,GZIP,TAPE,shape,rank,ProcessPoolExecutor,
                    check,read,json,Path,sys,HISTORY)


def train_on_past(q,history,begin):
    stop = begin-90
    eligible = q[(q.ix>=begin-450)&(q.bar+12<stop*288)]
    parts = []
    for year,g in eligible.groupby('year'):
        m,v = history[year]
        assert g.t.max()+60*MIN<=(TAPE[stop-1]+1)*DAY
        parts.append(oi.train_labels(g[v[g.j.values]],m))
    tr = pd.concat(parts,ignore_index=True)
    assert len(tr)>=150 and tr.ix.min()>=begin-450 and tr.ix.max()<stop
    return oi.estimate(tr,oi.PRICE)


def build(venue):
    history,parts = {},[]
    metrics = read(base.OLD/'data/metrics.csv.gz').set_index('t')
    for year in HISTORY:
        parts.append(shape(venue,year,metrics))
        _,m,v,_ = oi.market(venue,year)
        history[year] = (m,v)
    a = pd.concat(parts,ignore_index=True)
    static = json.loads((ROOT/'locked/models.json').read_text())[venue]
    data,models = [],{}
    for side in [-1,1]:
        q = a[a.side==side]
        anchor = static['standard'+str(side)]['0']
        for begin in range(720,len(TAPE),30):
            end = min(begin+30,len(TAPE))
            fitted = train_on_past(q,history,begin)
            models[f'{begin}_{side}'] = fitted
            x = q[q.ix.between(begin-90,end-1)].reset_index(drop=True)
            assert max(fitted['mature'],anchor['mature'])<x.t.min()
            old = oi.predict(x,anchor)
            short = oi.predict(x,fitted)
            values = np.column_stack([old,short,(short+old)/2])
            flags,cuts = rank(x,values,begin,end)
            ids = np.flatnonzero(x.ix.values>=begin)
            f = x.loc[ids,['venue','t','year','ix','day','j','side']].copy()
            for i,key in enumerate(['m0','recent_fit','blend']):
                f[key] = flags[ids,i]
                f[key+'_score'] = values[ids,i]
                f[key+'_cut'] = cuts[ids,i]
            data.append(f)
    r = pd.concat(data,ignore_index=True).sort_values('t')
    prev = read(ROOT/'locked/frozen.csv.gz')
    ctrl = prev[(prev.venue==venue)&(prev.phase=='standard')]
    for col in ['t','side','day','m0']:
        np.testing.assert_array_equal(r[col].values,ctrl[col].values)
    for col in ['recent_fit','blend']:
        assert not r[r[col]].duplicated(['day','side']).any()
    r['block'] = ctrl.block.values
    return r,models


if __name__=='__main__':
    check('CODE','LOCK','ADAPT')
    with ProcessPoolExecutor(2) as pool:
        runs = list(pool.map(build,['bn','okx']))
    a = pd.concat([q for q,_ in runs],ignore_index=True)
    heads = {k:h for k,(_,h) in zip(['bn','okx'],runs)}
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    (out/'models.json').write_text(json.dumps(heads,sort_keys=True,allow_nan=False)+'\n')
    a.to_csv(out/'clocks.csv.gz',index=False,compression=GZIP)
    a[a.blend|a.m0].to_csv(out/'alerts.csv',index=False)
    h = a.assign(added=a.blend&~a.m0,lost=a.m0&~a.blend)
    counts = h.groupby(['venue','year','side'])[['m0','recent_fit','blend','added','lost']].sum()
    counts.to_csv(out/'counts.csv')
    print(counts)
