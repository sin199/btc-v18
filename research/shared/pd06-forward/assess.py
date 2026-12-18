"""Evaluate frozen directions without using the alert's preceding return in the outcome."""
import argparse
from pathlib import Path
import subprocess
from train06 import HERE,PREV,labels,np,pd,tapes,check,D
from clock03 import settle,metrics,match,universe,LO,N

RULES = ['original','reverse','split','raw','stripped','launch','forward']


def score(g,method):
    y = g.target
    s = g[method]
    correct = s==y
    result = dict(rule=method,n=len(g),early=(y!=0).sum(),correct=correct.sum(),
                  opposite=(s==-y).sum(),fast=(g.state=='fast').sum(),quiet=(g.state=='quiet').sum(),
                  unavailable=g.state.isin(['expired','missing']).sum(),
                  early_after_opposite=((y!=0)&g.opposite_first).sum())
    for side,name in [(1,'up'),(-1,'down')]:
        n = (y==side).sum()
        sent = (s==side).sum()
        right = ((y==side)&correct).sum()
        result.update({name+'_sent':sent,name+'_actual':n,name+'_right':right,
                       name+'_missed':n-right,name+'_recall':right/n if n else np.nan,
                       name+'_per_alert':right/sent if sent and result['unavailable']<len(g) else np.nan})
    result['balanced'] = (result['up_recall']+result['down_recall'])/2
    return result


def compare(g):
    days = g.i.to_numpy()//D-95
    starts = np.random.default_rng(1912061).integers(0,270,(10000,39))
    idx = ((starts[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    def resample(v):
        return np.bincount(days,weights=v,minlength=270)[idx].sum(1)
    for key in ['original','reverse','split']:
        change = (g.forward==g.target).astype(int)-(g[key]==g.target).astype(int)
        samples,means,counts = [],[],[]
        for side in (1,-1):
            mask = (g.target==side)
            n = resample(mask)
            counts.append(mask.sum())
            samples.append(np.divide(resample(change*mask),n,out=np.full(len(n),np.nan),where=n>0))
            means.append(change[mask].mean())
        boot = np.mean(samples,axis=0)
        ok = boot[np.isfinite(boot)]
        lo,hi = np.quantile(ok,[.05/24,1-.05/24])
        yield dict(control=key,delta=np.mean(means),lo=lo,hi=hi,valid=len(ok),
                   passed=min(counts)>=30 and len(ok)>=9900 and lo>0)


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Use assertions and a fresh destination')
    check()
    subprocess.run(['sha256sum','--quiet','-c','FORECASTS.sha256'],cwd=HERE,check=True)
    forecasts = pd.read_csv(HERE/'forecasts/calls.csv')
    pairs = pd.read_csv(PREV/'results/paired.csv').query("scope=='alerts'")
    tables = {}
    for venue,start,b in tapes():
        def take(t):
            return t[(t.venue==venue)&(t.start==start)].copy()
        def save(key,df):
            tables.setdefault(key,[]).append(df.assign(venue=venue,start=start))
        g = take(forecasts)
        i = g.i.to_numpy()
        assert (g.decision_ms==b[i+1,0]).all()
        outcomes = []
        for wait,delay in [(5,15),(5,0),(5,89),(5,90),(10,15)]:
            a = g.merge(labels(b,i,wait,delay),on='i',validate='1:1')
            for rule in RULES:
                outcomes.append(dict(wait=wait,delay=delay,**score(a,rule)))
            if wait==5 and delay==15:
                primary = a
        save('outcomes',pd.DataFrame(outcomes))
        save('tests',pd.DataFrame(compare(primary)))
        fixed = take(pairs)[['i','e','side']].rename(columns={'side':'old_side'})
        review = primary.merge(fixed,on='i',how='left',validate='1:1')
        review['beijing'] = pd.to_datetime(review.decision_ms+15000,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%Y-%m-%d %H:%M:%S')
        save('review',review)
        pool = universe(b,LO,N)
        old,costs = [],[]
        for method in RULES:
            sent = dict(zip(g.i,g[method]))
            m = match(pool,sent,True)
            old.append(dict(rule=method,fixed=len(fixed),fixed_correct=(review.old_side==review[method]).sum(),
                            **metrics(m,len(sent),15)))
            cash = settle(b,sent)
            for lag,group in cash.groupby('delay_min'):
                for side in (0,1,-1):
                    part = group if not side else group[group.side==side]
                    costs.append(dict(rule=method,wait=lag,side=side,sent=len(part),missing=(~part.valid).sum(),
                                      correct=part.correct.sum(),accuracy=part.correct.mean(),
                                      gross=part.bp0.mean(),net=part.bp7.mean(),stress=part.bp15.mean()))
        save('legacy',pd.DataFrame(old))
        save('costs',pd.DataFrame(costs))
    dest.mkdir(parents=True)
    for key,frames in tables.items():
        pd.concat(frames,ignore_index=True).to_csv(dest/(key+'.csv'),index=False)


if __name__=='__main__':
    arg = argparse.ArgumentParser()
    arg.add_argument('out',type=Path)
    main(arg.parse_args().out)
