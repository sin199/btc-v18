"""Compare first moves with fixed signals and rolling predictions."""
from collections import defaultdict
from pathlib import Path
import sys
import gzip
from tape import np,pd,START,LEFT,CUT,N,END,D,T,F,tape
from first import SCENARIOS,first,inputs,rolling,side,separate


def ratio(a,b):
    return a/b if b else np.nan


def quant(x,p=.5):
    return np.quantile(x,p) if len(x) else np.nan


def score(chosen,valid,outcome,sign=0):
    y,t,up,down,_ = outcome
    take = valid&(chosen==sign if sign else chosen!=0)
    known = take&(abs(y)==1)
    correct,wrong = known&(chosen==y),known&(chosen!=y)
    undecided,ambiguous = take&(y==0),take&(y==2)
    n,hit,miss = take.sum(),correct.sum(),wrong.sum()
    assert n==hit+miss+undecided.sum()+ambiguous.sum()
    adverse = np.where(chosen[correct]>0,down[correct],up[correct])
    return dict(side=sign,slots=valid.sum(),flat=(valid&(chosen==0)).sum(),sent=n,
                coverage=ratio(n,valid.sum()),decided=hit+miss,correct=hit,wrong=miss,
                untouched=undecided.sum(),ambiguous=ambiguous.sum(),missing_price=0,
                accuracy=ratio(hit,hit+miss),all_hit=ratio(hit,n),all_wrong=ratio(miss,n),
                resolved=ratio(hit+miss,n),hit_minute50=quant(t[correct]),
                wrong_minute50=quant(t[wrong]),adverse50=quant(adverse),adverse90=quant(adverse,.9))


def infer(venue,signals,truth):
    # All comparisons below are restricted to exactly the same decided and issued times.
    s = signals['three']
    take = (np.arange(END)>=CUT)&(s!=0)&(abs(truth)==1)
    n = int(take.sum())
    if not n:
        return dict(venue=venue,n=0,passed=False)
    observed = truth[take]
    days = (END-CUT)//D
    j = (np.flatnonzero(take)-CUT)//D
    def correct(name):
        return (observed==signals[name][take]).astype(float)
    v = correct('three')
    rng = np.random.default_rng(2202)
    draw = rng.integers(0,days,(10000,(days+6)//7))
    chunks = ((draw[:,:,None]+np.arange(7))%days).reshape(10000,-1)[:,:days]
    def total(a):
        return np.bincount(j,weights=a,minlength=days)[chunks].sum(1)
    size = total(np.ones(n))
    valid = size>0
    out = dict(venue=venue,n=n,usable_draws=valid.sum(),days_with_calls=len(set(j)),
               constant_best=max((observed>0).mean(),(observed<0).mean()))
    for name,arr in [('accuracy',v),('D1',correct('D1')),('gain',v-correct('D1')),
                     ('price',correct('price')),('flow_gain',v-correct('price'))]:
        samples = total(arr)[valid]/size[valid]
        lo,hi = np.quantile(samples,[.00625,.99375])
        out.update({name:arr.mean(),name+'_lo':lo,name+'_hi':hi})
    for sign,col in [(1,'long'),(-1,'short')]:
        a = v[s[take]==sign]
        out[col] = ratio(a.sum(),len(a))
    out['passed'] = bool(valid.all() and out['accuracy_lo']>.5 and out['gain_lo']>0 and
                         out['long']>.5 and out['short']>.5)
    return out


def write_ledger(path,data):
    with path.open('wb') as fp:
        with gzip.GzipFile(filename='',fileobj=fp,mode='wb',mtime=0,compresslevel=6) as z:
            data.to_csv(z,index=False,float_format='%.12g')


def run(dest):
    assert __debug__
    dest.mkdir(parents=True)
    results = defaultdict(list)
    for k in ('bn','okx'):
        b,m,q,d1,calls = tape(k)
        ix = np.arange(END)
        scenarios = {name:first(m,*params) for name,params in SCENARIOS.items()}
        y,tm,up,down,anchor = scenarios['main']
        predictions = {'D1':d1,'alert':calls}
        ledger = dict(i=ix,T=T+(ix+1)*F,anchor=anchor,y=y,minute=tm,up_before=up,
                      down_before=down,D1=d1,alert=calls)
        for name,(x,cols) in inputs(b,m,q).items():
            prob,folds,weights = rolling(x,cols,y)
            for field,rows in [('folds',folds),('models',weights)]:
                results[field].extend(dict(venue=k,model=name,**r) for r in rows)
            predictions[name] = side(prob)
            ledger[name+'_score'] = prob
            ledger[name] = predictions[name]
            if name=='flow':
                predictions['three'] = side(prob,True)
                ledger['three'] = predictions['three']
        results['paired'].append(infer(k,predictions,y))
        # V19 archive excluded 12 end bars in each of its two scoring periods.
        eligible = ((ix>=LEFT)&(ix<CUT-12))|((ix>=CUT)&(ix<N-12))
        assert not (calls[~eligible]!=0).any()
        ledger['alert_available'] = eligible.astype(int)
        for label in SCENARIOS:
            if label!='main':
                ledger[label] = scenarios[label][0]
        write_ledger(dest/f'{k}.csv.gz',pd.DataFrame(ledger).iloc[START:])
        for period,lo,hi in [('year',START,END),('early',LEFT,CUT),('recent',CUT,END),('common',LEFT,END)]:
            ready = (ix>=lo)&(ix<hi)
            active = ready&eligible
            sub = {'D1':(d1,ready)}
            if period!='year':
                mask = predictions['three']!=0
                sub.update({n:(predictions[n],ready) for n in ['price','flow','three']})
                sub['single'] = (separate(predictions['three'],lo,hi),ready)
                for n in ['D1','price']:
                    sub[n+'_same'] = (predictions[n],ready&mask)
                sub['alert'] = (calls,active)
                for n in ['price','flow','three','D1']:
                    sub[n+'_alerts'] = (predictions[n],active&(calls!=0))
                for n in ['price','flow','three']:
                    sub['alert_at_'+n] = (calls,active&(calls!=0)&(predictions[n]!=0))
            for name,(candidate,domain) in sub.items():
                for case,outcome in scenarios.items():
                    for sign in [0,1,-1]:
                        row = score(candidate,domain,outcome,sign)
                        results['main' if case=='main' else 'sensitivity'].append(dict(
                            venue=k,period=period,method=name,case=case,**row))
        print(k,'ready',flush=True)
    for name,rows in results.items():
        pd.DataFrame(rows).to_csv(dest/f'{name}.csv',index=False,float_format='%.12g')


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
