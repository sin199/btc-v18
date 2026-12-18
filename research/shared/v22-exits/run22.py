"""V22-01 preregistered paired comparison. Run in a new output directory."""
from collections import defaultdict
import gzip
from pathlib import Path
import sys
from source22 import (np,pd,D,T,F,START,END,CUT,N,LEFT,EXTRA,SHARED,read,net,universe,
                      history,replay,settlements,alerts)
from exits22 import HOLDS,COSTS,LABEL,risk,close_paths,serial,funding


def avg(x):
    return x.mean() if len(x) else np.nan


def stats(pnl,correct):
    win,loss = pnl[pnl>0],pnl[pnl<0]
    return dict(n=len(pnl),right=int(correct.sum()),accuracy=avg(correct),wins=len(win),
                win_rate=avg(pnl>0),net_bp=avg(pnl),mean_win=avg(win),mean_loss=avg(loss),
                payoff=-avg(win)/avg(loss),p05=np.quantile(pnl,.05) if len(pnl) else np.nan)


def interval(ix,stop,base,combo):
    days = (stop-CUT)//D
    assert (ix>=CUT).all() and (ix<stop).all()
    rng = np.random.default_rng(2201)
    pick = rng.integers(0,days,(10000,(days+6)//7))
    draw = ((pick[:,:,None]+np.arange(7))%days).reshape(10000,-1)[:,:days]
    def total(a):
        return np.bincount((ix-CUT)//D,weights=a,minlength=days)[draw].sum(axis=1)
    count = total(np.ones(len(ix)))
    assert count.min()>0
    out = dict(days=days,n=len(ix))
    for label,data in [('base',base),('combo',combo),('change',combo-base)]:
        samples = total(data)/count
        low,high = np.quantile(samples,[.00625,.99375])
        out.update({label:avg(data),label+'_lo':low,label+'_hi':high})
    out.update(better=avg(combo>base),worse=avg(combo<base),equal=avg(combo==base),
               passed=(out['combo_lo']>0 and out['change_lo']>0))
    return out


def events(k,b,calls,out):
    table = read(SHARED/'w09-diagnosis/results/events.csv.gz')
    for name,period,lo,hi in [('early','prior',LEFT,CUT),('recent','main',CUT,N)]:
        z = calls[calls.period==period]
        ev = table.query("policy=='Clean' and venue==@k and period==@period")
        sent = dict(zip(z.i,z.side))
        hits = {}
        pool = universe(b,lo,hi)
        for e,s,first,slots in pool:
            t = next((i for i in slots if sent.get(i)==s and i not in hits),None)
            if t is not None:
                hits[t] = (e,(first-t)*300-15>=600)
        assert hits=={r.i:(int(r.e),r.early) for r in z.itertuples() if r.hit}
        assert len(ev)==len(pool) and len(hits)==ev.i.notna().sum()
        assert ev[['e','side']].values.tolist()==[[a,s] for a,s,_,_ in pool]
        for s in [0,1,-1]:
            u = z if s==0 else z[z.side==s]
            v = ev if s==0 else ev[ev.side==s]
            nh = int(u.hit.sum())
            assert nh==v.i.notna().sum()
            out['events'].append(dict(venue=k,period=name,side=s,sent=len(u),events=len(v),
                hits=nh,early=int(u.early.sum()),false=len(u)-nh,missed=len(v)-nh,
                capture=nh/len(v),false_rate=1-nh/len(u),miss_rate=1-nh/len(v)))
        for error,rows in [('false',z[~z.hit]),('missed',ev[ev.i.isna()])]:
            for reason,count in rows.reason.value_counts().sort_index().items():
                out['diagnosis'].append(dict(venue=k,period=name,error=error,reason=reason,
                                             n=count,share=count/len(rows)))


def windows(ix):
    return [('all',np.ones(len(ix),bool)),('early',ix<CUT),('recent',ix>=CUT)]


def evaluate(k,stream,b,d,cash,ix,s,out,dest):
    key = dict(venue=k,stream=stream)
    r = risk(b)[ix]
    assert np.isfinite(r).all() and (abs(s)==1).all() and np.all(np.diff(ix)>0)
    ledger = dict(i=ix,side=s,risk_bp=r)
    returns = {}
    for wait in [5,0,10]:
        start = ix+1+wait//5
        entry = b[start,1]
        if wait==5:
            ledger['entry'] = entry
        for rule,end,y,reason,ambig,best,worst in close_paths(b,d,ix,s,wait,r):
            gross = s*(y/entry-1)*1e4
            correct = s*(y-entry)>0
            label = dict(**key,rule=rule)
            for fee,slip in COSTS:
                pnl = net(entry,y,s,fee,slip)
                for name,mask in windows(ix):
                    out['stress'].append(dict(**label,period=name,delay=wait,fee=fee,slip=slip,
                        n=int(mask.sum()),accuracy=avg(correct[mask]),net_bp=avg(pnl[mask]),
                        win_rate=avg(pnl[mask]>0)))
            if wait!=5:
                continue
            pnl = net(entry,y,s)
            returns[rule] = pnl
            ledger[rule] = pnl
            carry,cross = funding(cash,start,end,entry,s)
            if rule=='combo':
                ledger.update(end=end,finish=y,why=reason,ambiguous=ambig,carry=carry)
            if best is not None:
                mfe = s*(best/entry-1)*1e4
                mae = -s*(worst/entry-1)*1e4
                opportunity = net(entry,best,s)>0
                if rule=='h55':
                    ledger.update(mfe55=mfe,mae55=mae)
            for name,mask in windows(ix):
                group = dict(**label,period=name)
                for sign in [0,1,-1]:
                    a = mask if sign==0 else mask&(s==sign)
                    good = a&np.isfinite(carry)
                    out['metrics'].append(dict(**group,side=sign,gross_bp=avg(gross[a]),
                        **stats(pnl[a],correct[a]),cost_erased=int((a&correct&(pnl<=0)).sum()),
                        minutes=avg(5*(end[a]-start[a])),crossings=int(cross[a].sum()),
                        unknown_funding=int((a&~good).sum()),matched_net=avg(pnl[good]),
                        after_funding=avg(pnl[good]+carry[good])))
                    if best is not None:
                        loss = a&(pnl<=0)
                        out['path'].append(dict(**group,side=sign,n=int(a.sum()),mfe50=np.median(mfe[a]),
                            mae50=np.median(mae[a]),mfe90=np.quantile(mfe[a],.9),mae90=np.quantile(mae[a],.9),
                            ever_profitable=avg(opportunity[a]),nonwins=int(loss.sum()),
                            gave_back=int((loss&opportunity).sum()),giveback_share=avg(opportunity[loss])))
                # Each period starts flat. Remove overlapping positions without re-ranking.
                take = np.flatnonzero(mask)[serial(ix[mask],end[mask])]
                path = np.r_[0,np.cumsum(pnl[take])]
                out['single'].append(dict(**group,**stats(pnl[take],correct[take]),
                    sum_bp=path[-1],max_closed_dd_bp=np.max(np.maximum.accumulate(path)-path),
                    hold_minutes=avg((end[take]-start[take])*5)))
                if best is None:
                    for code,why in enumerate(LABEL):
                        a = mask&(reason==code)
                        out['reasons'].append(dict(**group,why=why,n=int(a.sum()),
                            ambiguous=int(ambig[a].sum()),net_bp=avg(pnl[a]),base_bp=avg(returns['h55'][a]),
                            change=avg(pnl[a]-returns['h55'][a])))
    recent = ix>=CUT
    train = ix<CUT-EXTRA
    choice = max(HOLDS,key=lambda h:avg(returns[f'h{h}'][train]))
    picked = returns[f'h{choice}']
    out['selection'].append(dict(**key,minutes=choice,train_n=int(train.sum()),early=avg(picked[train]),
                            recent=avg(picked[recent]),base=avg(returns['h55'][recent])))
    out['paired'].append(dict(**key,**interval(ix[recent],END if stream=='D1' else N,
                          returns['h55'][recent],returns['combo'][recent])))
    # One compressed per-observation ledger, all nine rules under reference costs.
    rows = pd.DataFrame(ledger)
    with (dest/f'{k}-{stream}.csv.gz').open('wb') as f:
        with gzip.GzipFile(filename='',fileobj=f,mode='wb',compresslevel=6,mtime=0) as z:
            rows.to_csv(z,index=False,float_format='%.8f')


def run(dest):
    assert __debug__
    dest.mkdir(parents=True)
    out = defaultdict(list)
    for k in ['bn','okx']:
        past,b,valid = history(k)
        d,folds = replay(k,past,b,valid)
        out['folds'].extend(folds)
        cash = settlements(k,b)
        calls = alerts(k,b)
        events(k,b,calls,out)
        for stream in ['D1','alert']:
            if stream=='D1':
                ix = np.arange(START,END)
                ix = ix[d[ix]!=0]
                s = d[ix]
            else:
                ix,s = calls.i.to_numpy(int),calls.side.to_numpy(int)
            print(k,stream,len(ix),flush=True)
            evaluate(k,stream,b,d,cash,ix,s,out,dest)
    for name,records in out.items():
        pd.DataFrame(records).to_csv(dest/f'{name}.csv',index=False,float_format='%.10f')


if __name__=='__main__':
    run(Path(sys.argv[1]).resolve())
