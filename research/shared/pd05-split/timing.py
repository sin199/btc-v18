"""PD-05B. Prefix-constrained, daily trailing thresholds on frozen scores."""
from pathlib import Path
import argparse
import subprocess
from evaluate05 import opportunities,counts
from split import HERE,np,pd,D,N,tapes,universe,check
from clock03 import settle,match,metrics

BEGIN = 125*D


def issue(g,base):
    peak = pd.concat([g[k+'_logit'].where(g[k]>0) for k in ['up','down']],axis=1).max(axis=1)
    issued,days = [],[]
    last = -100
    for day in range(125,365):
        start = D*day
        cut = peak.loc[start-D*30:start-1].quantile(.98)
        now = peak.loc[start:start+D-1]
        initial = len(issued)
        for i in now[now>=cut].index:
            if len(issued)-initial==4:
                break
            if i-last<=6 or not g.at[i,'split'] or len(issued)>=np.searchsorted(base,i,side='right'):
                continue
            issued.append(i)
            last = i
        days.append(dict(day=day,cut=cut,n=len(issued)-initial,cumulative=len(issued),
                         allowance=np.searchsorted(base,start+D)))
    assert np.all(issued>=base[:len(issued)])
    return g.loc[issued],pd.DataFrame(days)


def tests(pairs):
    raw = np.random.default_rng(1912052).integers(0,240,(10000,35))
    ix = ((raw[:,:,None]+np.arange(7))%240).reshape(10000,-1)[:,:240]
    def hist(values):
        return np.bincount(np.asarray(values,int)//D-125,minlength=240)[ix].sum(1)
    values,ns,miss = [],[],[]
    for a,g,pool in pairs:
        right = g[g.side==g.split]
        num,total = hist(right.e),hist(g.e)
        den = hist(a.index)+hist([e for e,*_ in pool])
        values.append(dict(f1=(2*len(right)/(len(a)+len(pool)),2*num/den),
                           accuracy=(len(right)/len(g),np.divide(num,total,out=np.full(len(total),np.nan),where=total>0))))
        ns.append(len(g))
        miss.append(len(a)-len(right))
    for k in ['f1','accuracy']:
        before,after = (v[k] for v in values)
        diff = after[1]-before[1]
        diff = diff[np.isfinite(diff)]
        lo,hi = np.quantile(diff,[.003125,.996875])
        yield dict(metric=k,delta=after[0]-before[0],lo=lo,hi=hi,valid=len(diff),
            passed=lo>0 and min(ns)>=30 and len(diff)>=9900 and miss[1]<=miss[0])


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError('Enable assertions and use a fresh output directory')
    check()
    for manifest in ['PREDICTIONS.sha256','SHA256SUMS']:
        subprocess.run(['sha256sum','--quiet','-c',manifest],cwd=HERE,check=True)
    scores = pd.read_csv(HERE/'predictions/scores.csv.gz',float_precision='round_trip')
    decisions = pd.read_csv(HERE/'results/decisions.csv')
    output = {}
    for k,start,b in tapes():
        def part(t):
            return t[(t.venue==k)&(t.start==start)].set_index('i')
        def save(name,frame,**tags):
            output.setdefault(name,[]).append(frame.assign(venue=k,start=start,**tags))
        grid = part(scores)
        baseline = part(decisions).loc[BEGIN:]
        chosen,days = issue(grid,baseline.index.to_numpy())
        save('days',days)
        pool = universe(b,BEGIN,N)
        den = {s:sum(not s or d==s for e,d,f,w in pool) for s in [0,1,-1]}
        pairs = []
        for clock,group in [('old',baseline),('new',chosen)]:
            save('calls',group[['decision_ms','split','selective','count','original','reverse']].reset_index(),clock=clock)
            g = opportunities(pool,group,False)
            pairs.append((group,g,pool))
            save('pairs',g[['e','first','side','i','lead_s','split','selective','count','original','reverse']],clock=clock)
            for label in ['original','reverse','count','split','selective']:
                sent = {i:int(s) for i,s in group[label].items() if s}
                signed = metrics(match(pool,sent,True),len(sent),15)
                rows = counts(g,label,clock,den)
                for r in rows:
                    r.update(sent=len(sent),unsigned=len(group)-len(sent),rematched_early=signed['early'])
                save('summary',pd.DataFrame(rows))
                cash = settle(b,sent)
                costs = []
                for lag,frame in cash.groupby('delay_min'):
                    for side in (0,1,-1):
                        p = frame if not side else frame[frame.side==side]
                        costs.append(dict(delay=lag,side=side,n=len(p),missing=(~p.valid).sum(),
                           accuracy=p.correct.mean(),gross=p.bp0.mean(),net=p.bp7.mean(),stress=p.bp15.mean()))
                save('costs',pd.DataFrame(costs),clock=clock,rule=label)
        save('tests',pd.DataFrame(tests(pairs)))
        x,y = (set(g.loc[g.side==g.split,'e']) for _,g,_ in pairs)
        save('overlap',pd.DataFrame([dict(lost=len(x-y),retained=len(x&y),added=len(y-x))]))
    dest.mkdir(parents=True)
    for name,frames in output.items():
        pd.concat(frames,ignore_index=True).to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
