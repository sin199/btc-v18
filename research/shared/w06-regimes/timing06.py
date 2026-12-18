"""Post-hoc timing control. Score the same path samples, update cutoffs once per UTC day."""
import argparse
from collections import defaultdict,Counter
from pathlib import Path

from inputs06 import (KEYS,HERE,np,pd,D,read_csv,checks,bars,prior,old,ind,previous,measure,
                      log_method,divide)
from market import W03,neutral,reference
from baseline import fire
from replay06 import write

NAMES = ['Neutral','Daily98']


def update(table,k,phase,archive,b):
    ref = neutral(k,archive,phase)
    out = []
    last = -100
    for seg,z in ref.groupby('seg'):
        test = z[~z.cal].copy()
        cutoffs = {}
        stop = (test.i.max()//D)+1
        for d in range(seg,stop):
            hist = z[(z.i>=(d-30)*D)&(z.i+12<d*D)]
            assert hist.i.max()+12<d*D and len(hist)>0
            # Recompute even on days with zero ready queries.
            cutoffs[d] = np.quantile(hist.score,.98)
            if d==seg:
                assert cutoffs[d]==z.cut.iloc[0]
            ordered = np.sort(hist.score)
            lo = .98*(len(hist)-1)
            j = int(lo)
            exact = ordered[j]+(lo-j)*(ordered[j+1]-ordered[j])
            np.testing.assert_allclose(cutoffs[d],exact,atol=1e-14)
            table['cuts'].append(dict(venue=k,phase=phase,seg=seg,day=d,n=len(hist),
                first=hist.i.min(),last=hist.i.max(),queries=sum(test.i//D==d),
                fixed=z.cut.iloc[0],daily=cutoffs[d]))
        test['daily'] = (test.i//D).map(cutoffs)
        test['Daily98'],last = fire(test.i.values,test.choice.values,test.score.values,test.daily.values,last)
        out.append(test)
    g = pd.concat(out).sort_values('i').set_index('i',drop=False)
    g.index.name = None
    assert g.index.is_unique
    for name,col in zip(NAMES,('cut','daily')):
        last = -100
        for j,s,score,bound,actual in g[['i','choice','score',col,name]].values:
            emit = s if s and score>=bound and j-last>=7 else 0
            assert emit==actual
            if emit:
                last = j
    c = b[:,4]
    r = np.r_[np.nan,np.diff(np.log(c))]
    # Only for descriptive breakdown. Exclude the current row from the volatility comparison.
    vol = pd.Series(r).rolling(12).std()
    g['high'] = (vol>vol.shift(1).rolling(30*D).quantile(.95)).values[g.i]
    g['trending'] = (abs(old.roll(r,12,'sum'))>.5*old.roll(abs(r),12,'sum'))[g.i]
    table['decisions'].append(g.assign(venue=k,phase=phase))
    return g


def explain(table,tag,g,a,e,truth):
    cut = 'cut' if tag['method']=='Neutral' else 'daily'
    good = g[g.score>=g[cut]]
    above = set(good.i)
    signed = set(good.loc[good.choice!=0,'i'])
    issued = dict(zip(a.i,a.s))
    valid = set(g.i)
    for lead in [0,2]:
        why = Counter()
        for row in e.itertuples():
            d,first,*_,ok = truth[row.e]
            slots = {j for j in ok if j+lead<=first}
            fired = slots&issued.keys()
            match = row.hit if not lead else row.early
            label = ('hit' if match else 'no_window' if not slots else 'missing' if not slots&valid else
                     'below' if not slots&above else 'tie' if not slots&signed else
                     'cooldown' if not fired else 'opposite' if all(issued[i]!=d for i in fired) else 'used')
            table['why'].append(dict(**tag,minutes=lead*5,e=row.e,s=d,windows=len(slots),
                observed=len(slots&valid),over=len(slots&above),eligible=len(slots&signed),reason=label))
            why[label] += 1
        table['miss'].append(dict(**tag,minutes=lead*5,events=len(e),**{m:why[m] for m in
               ('hit','no_window','missing','below','tie','cooldown','opposite','used')}))
    counts = ind.why_false(truth,a)
    table['false'].append(dict(**tag,**{m:counts[m] for m in
                          ('no_event','late','room','delay','opposite','used')}))


def rate(a,e):
    return divide(2*e.early.sum(),len(a)+len(e))


def compare(t,k,phase,ledgers):
    a,e = ledgers['Neutral']
    x,y = ledgers['Daily98']
    np.testing.assert_array_equal(e.e,y.e)
    t['change'].append(dict(venue=k,phase=phase,new=sum(~x.i.isin(a.i)),lost=sum(~a.i.isin(x.i)),
        added_hit=sum(~e.hit&y.hit),lost_hit=sum(e.hit&~y.hit),
        added_early=sum(~e.early&y.early),lost_early=sum(e.early&~y.early),
        delta_false=sum(~x.hit)-sum(~a.hit),delta_early_f1=rate(x,y)-rate(a,e)))
    return rate(x,y)-rate(a,e)


def inference(t,k,main,prior_delta):
    starts = np.random.default_rng(190607).integers(90,size=(10000,13,1))
    block = ((starts+np.arange(7))%90).reshape(10000,-1)[:,:90]
    def boot(a,e):
        def daily(v):
            return np.bincount(v//D-275,minlength=90)[block].sum(1)
        n = daily(a.i)+daily(e.e)
        return 2*daily(e.loc[e.early,'e'])/np.where(n,n,np.nan)
    a,e = main['Neutral']
    x,y = main['Daily98']
    change = boot(x,y)-boot(a,e)
    lo,hi = np.nanquantile(change,[.0125,.9875])
    valid = np.isfinite(change).sum()
    other = x.hit.sum()>=a.hit.sum() and x.early.sum()>=a.early.sum() and x.hit.mean()>=a.hit.mean()
    t['tests'].append(dict(venue=k,neutral=rate(a,e),daily=rate(x,y),diff=rate(x,y)-rate(a,e),
          lo=lo,hi=hi,valid=valid,prior_delta=prior_delta,
          alert_criteria=valid>=9900 and lo>0 and prior_delta>0 and other,
          positive=x.net_bp.mean()>0))


def run(out):
    if out.exists():
        raise FileExistsError(out)
    checks()
    t = defaultdict(list)
    paths = read_csv(W03/'results/paths.csv.gz')
    ref = read_csv(W03/'results/summary.csv')
    for k in KEYS:
        archive = reference(k,paths)
        b = bars(k)
        truth = dict(ind.events(b))
        due = previous.due(k)
        cash,gap = prior.funding(k,len(b))
        reports = {}
        for phase,(first,end,days) in prior.PERIODS.items():
            if phase=="extra":
                first = 365  # W06 scores both days of the last fold.
            g = update(t,k,phase,archive,b)
            universe = [r for r in old.targets(b[:,4],b[:,1],end*D) if r[0]>=first*D+12]
            raw = {j:x for j,x in truth.items() if first*D+12<=j<end*D}
            ledgers = {}
            for m in NAMES:
                a,e = measure(b,g,m,universe,cash)
                a.loc[gap[a.i+13]>gap[a.i+2],'funded_bp'] = np.nan
                tag = dict(venue=k,phase=phase,method=m)
                log_method(b,a,e,t,tag,days)
                for row in t['summary'][-3:]:
                    row.update(early_f1=divide(2*row['early'],row['events']+row['n']))
                ind.reconcile(g,a,e,raw,m)
                ind.accounts(b,due,a,pd.DataFrame(t['stress'][-36:]))
                ind.totals(a,e,pd.DataFrame(t['summary'][-3:]),None)
                if m=='Neutral':
                    logged = read_csv(HERE/"results/summary.csv") if phase=="extra" else ref
                    baseline = logged[(logged.venue==k)&(logged.phase==phase)&(logged.method==m)]
                    assert len(baseline)==3
                    ind.totals(a,e,baseline,None)
                explain(t,tag,g,a,e,raw)
                ledgers[m] = a,e
            reports[phase] = ledgers,compare(t,k,phase,ledgers)
        inference(t,k,reports['main'][0],reports['earlier'][1])
    write(out,t)
    print(pd.DataFrame(t['tests']).to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    run(p.parse_args().output)
