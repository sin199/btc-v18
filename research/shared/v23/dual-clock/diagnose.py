"""Post-hoc accounting for the R path. Report all eight cells, without choosing a new winner."""
from itertools import product
from dual import (ROOT,BASE,WINDOWS,PERIODS,oi,base,read,pd,np,Path,sys,check,
                  DAY,STEP,MIN,CUT,FEATURES,candidates,first,ProcessPoolExecutor,expit)

CELLS = [''.join(map(str,k)) for k in product([0,1],repeat=3)]


def reconstruct(k):
    fit,parts = [],[]
    metrics = read(base.OLD/'data/metrics.csv.gz').set_index('t')
    days = base.days()
    for year in [2022,2023,*WINDOWS]:
        b,m,v,_ = oi.market(k,year)
        q = candidates(b,m,v)
        q = q[q.route=='R'].copy()
        q['year'] = year
        q['day'] = (q.t-STEP)//DAY
        q['ready'] = oi.append_metrics(q.copy(),metrics).ready
        if year in (2022,2023):
            a = q[(q.j+12<(CUT if year==2023 else len(b)))&v[q.j.values]]
            fit.append(oi.train_labels(a,m))
            if year==2023:
                parts.append(q[(q.j>=CUT)&(q.day>=days[0])])
        else:
            parts.append(q)
    tr = pd.concat(fit,ignore_index=True)
    s = pd.concat(parts,ignore_index=True)
    assert tr.t.max()+60*MIN<s.t.min() and s.t.is_unique
    for feat in [0,1]:
        for skip in [0,1]:
            eligible = s.ready | bool(skip)
            x = tr[tr.ready | bool(skip)]
            for direction in [0,1]:
                s['score'] = np.nan
                for side in [-1,1]:
                    h = oi.estimate(x[x.side==side],FEATURES if feat else oi.PRICE)
                    y = s[eligible&(s.side==side)]
                    if direction:
                        beta = np.array(h['hit'])
                        z = np.clip((y[h['cols']].values-h['mean'])/h['sd'],-5,5)
                        score = expit(z@beta[1:]+beta[0])
                    else:
                        score = oi.predict(y,h)
                    s.loc[y.index,'score'] = score
                s[f'{feat}{direction}{skip}'] = first(s,days,eligible)[1]
    a = s[s.year!=2023].copy()
    for path,pred,ref in [(BASE/'locked/calls.csv.gz','000','price20'),
                          (ROOT/'locked/candidates.csv.gz','111','R')]:
        ctrl = read(path)
        c = ctrl[(ctrl.venue==k)&ctrl[ref]]
        assert list(zip(a[a[pred]].t,a[a[pred]].side))==list(zip(c.t,c.side))
    return a[['year','side','t',*CELLS]].assign(venue=k)


def run(out):
    check('LOCK','PROXY')
    with ProcessPoolExecutor(2) as pool:
        q = pd.concat(pool.map(reconstruct,['bn','okx']),ignore_index=True)
    oi.check('RESULTS')
    previous = read(base.OLD/'results/ledger.csv.gz')
    keys = ['venue','year','t','side']
    a = q.merge(previous[previous.delay==89][keys+['right']],on=keys,validate='one_to_one')
    assert len(q)==len(a)
    stats,effects = [],[]
    for venue,g in a.groupby('venue'):
        for period,years in PERIODS.items():
            t = g[g.year.isin(years)]
            for side in [0,1,-1]:
                b = t if not side else t[t.side==side]
                key = dict(venue=venue,period=period,side=side)
                score = {}
                for cell in CELLS:
                    sel = b[b[cell]]
                    added = b[b[cell]&~b['000']]
                    lost = b[~b[cell]&b['000']]
                    score[cell] = sel.right.mean()
                    stats.append(dict(**key,cell='x'+cell,n=len(sel),right=sel.right.sum(),accuracy=score[cell],
                                      added=len(added),added_hits=added.right.sum(),dropped=len(lost),dropped_hits=lost.right.sum()))
                for i,feature in enumerate(['extended','only_hit','drop_readiness']):
                    delta = [score[name[:i]+'1'+name[i+1:]]-score[name] for name in CELLS if name[i]=='0']
                    effects.append(dict(**key,factor=feature,mean=np.mean(delta),minimum=min(delta),maximum=max(delta)))
    out.mkdir(exist_ok=False)
    h = pd.DataFrame(stats)
    h.to_csv(out/'cells.csv',index=False)
    e = pd.DataFrame(effects)
    e.to_csv(out/'effects.csv',index=False)
    print(h.query("period=='main' and side==0").round(4).to_string(index=False))
    print(e.query("period=='main' and side==0").round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
