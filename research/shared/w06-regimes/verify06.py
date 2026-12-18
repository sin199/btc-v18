"""Check chronology, fitting, ledgers and paired inference with independent calculations."""
import argparse
from collections import Counter,defaultdict
from pathlib import Path

from sklearn.linear_model import Ridge
from numpy.testing import assert_allclose as close,assert_array_equal as equal

from inputs06 import KEYS,D,PERIODS,checks,source,ind,previous,np,pd,read_csv
from design06 import features,pair,forecast
from replay06 import METHODS,FORCED,SHORT,write


def mutate(data,start):
    b,buy,eligible = (x.copy() for x in data)
    b[start:,1:5] *= np.exp(.02*np.cos(np.arange(len(b)-start)))[:,None]
    buy[start:] = b[start:,5]-buy[start:]
    return features((b,buy,eligible))


def causality(data,remote,day):
    loc,peer = features(data),features(remote)
    ctx = pair(loc,peer)
    q = np.flatnonzero(ctx.common[day*D:(day+1)*D])+day*D
    mid = q[len(q)//2]
    changed = pair(mutate(data,mid+1),mutate(remote,mid))
    for h in (3,12):
        original,stats = forecast(ctx,day,q,h)
        revised,after = forecast(changed,day,q,h)
        assert stats==after
        close(original.loc[:mid].values.astype(float),revised.loc[:mid].values.astype(float),atol=1e-10)
        assert abs(original.CrossMu-revised.CrossMu).max()>.01
        # Truncation removes every query outcome at the last row, including the entry.
        def cut(ds):
            return features(tuple(a[:mid+1] for a in ds))
        prefix,_ = forecast(pair(cut(data),cut(remote)),day,q[q<=mid],h)
        close(prefix.values.astype(float),original.loc[:mid].values.astype(float),atol=1e-9)
    return mid


def slopes(x,y,w,query,prior=0):
    reg = Ridge(alpha=len(y)*.1+prior,fit_intercept=False,solver='svd')
    reg.fit(x,y,sample_weight=w)
    return reg.predict(x),reg.predict(query)


def rebuild(c,x,train,q,h):
    # Re-solve weighted least squares via SVD. Test rows never contribute to normalization.
    entry = c.b[train+2,1]
    r = (c.b[train+h,4]-entry)*1e4/entry
    y = np.sign(r)
    amp = abs(r)/c.scale[train]
    w = np.minimum(amp,5.)
    norm = np.linalg.norm(x[train],axis=0)/np.sqrt(len(train))
    norm[norm==0] = 1
    a,b = (np.clip(x[i]/norm,-5,5) for i in [train,q])
    fitted,p = slopes(a,y,w,b)
    base_amp = c.scale[q]*amp.mean()
    state_amp = base_amp.copy()
    s = p.copy()
    for j in range(3):
        mask = c.state[train]==j
        rows = c.state[q]==j
        if not mask.any() or not rows.any():
            continue
        _,diff = slopes(a[mask],(y-fitted)[mask],w[mask],b[rows],240)
        s[rows] += diff
        ratio = (amp[mask].sum()+288*amp.mean())/(mask.sum()+288)
        state_amp[rows] = c.scale[q[rows]]*ratio
    return np.clip(p,-1,1),np.clip(s,-1,1),base_amp,state_amp


def fits(ctx,g,rows):
    c = ctx.local
    first,stop = PERIODS[rows.phase.iloc[0]]
    equal(rows.day,np.repeat(np.arange(first,stop),2))
    equal(rows.h,np.tile([12,3],stop-first))
    for row in rows.itertuples():
        start = row.day*D
        ix = np.arange(start-30*D,start)
        tr = ix[c.valid[ix]&(ix+12<start)]
        assert (len(tr),tr[0],tr[-1]+row.h)==(row.train,row.first,row.last_label)
        assert row.last_label<start
        test = g[g.i//D==row.day]
        h = row.h
        equal(test.common,ctx.common[test.i])
        both = tr[ctx.common[tr]]
        assert row.common_n==len(both) and row.fallback==sum(~test.common)
        close([row.cut,row.peak],np.percentile(c.scale[ix],[95,100]))
        equal(test.state,np.where(test.scale>row.cut,2,test.trending.astype(int)))
        equal(test.outside,test.scale>row.peak)
        # One full daily block per segment for SVD, including the first test day.
        if row.day not in (95,125,155,185,215,245,275,305,335,365):
            continue
        q = test.i.to_numpy()
        p,s,a,b = rebuild(c,c.x,tr,q,h)
        suffix = '' if h==12 else '3'
        close(test['PoolMu'+suffix],p*a,atol=1e-8)
        close(test['StateMu'+suffix],s*b,atol=1e-8)
        if h==12:
            close(test.pool_amp,a)
            close(test.state_amp,b)
            close(test.ScaleMu,p*b,atol=1e-8)
            close(test.TiltMu,s*a,atol=1e-8)
            close(test.LagMu,rebuild(c,c.delay,tr,q,h)[1]*b,atol=1e-8)
        for name,x in [('OwnLag',ctx.own),('Cross',ctx.cross)]:
            _,side,_,amp = rebuild(c,x,both,q[test.common],h)
            close(test.loc[test.common,name+'Mu'+suffix],side*amp,atol=1e-8)
            close(test.loc[~test.common,name+'Mu'+suffix],(s*b)[~test.common],atol=1e-8)


def costs(r,s):
    return 1e4*s*(r-1)-7*(1+r)-.001*s*(1-r)


def actions(g,short,b):
    q = g[g.Neutral!=0]
    assert len(short)==len(q)*2*len(SHORT)
    for h in (3,12):
        for m in (SHORT if h==3 else FORCED):
            pred = q[m+'Mu'+('3' if h==3 else '')]
            r = 1+pred.values/1e4
            plus,minus = costs(r,1),costs(r,-1)
            sign = np.sign(plus-minus)
            raw = np.where(sign==0,q.Neutral,sign)
            for name,s in [(m,raw),(m+'Net',raw*(np.maximum(plus,minus)>0))]:
                if h==12:
                    equal(s,q[name])
                else:
                    u = short[short.method==name]
                    equal(u.i,q.i)
                    equal(u.s,s)
                    close(u.mu,pred)
                    close(u.entry,b[u.i+2,1])
                    close(u.finish,b[u.i+h,4])
                    close(u.net,np.where(s,costs(u.finish/u.entry,s),0),atol=1e-8)
    equal(q.Guard,q.StateNet*~q.outside)
    equal(q.OldGuard,q.StateNet*~q.old_outside)
    equal(q.OriginalNet,q.Neutral*(costs(1+q.StateMu/1e4,q.Neutral)>0))
    for m,s in [('Reverse',-1),('Follow',1)]:
        equal(q[m],np.where(q.hour==0,q.Neutral,s*np.sign(q.hour)))
    assert (g.loc[g.Neutral==0,METHODS]==0).all().all() and (g.Wait==0).all()


def reasons(t,tag,raw,g,a,e):
    available = set(g.i)
    originals = set(g.loc[g.Neutral!=0,'i'])
    sent = dict(zip(a.i,a.s))
    for lead in (0,2):
        counts = Counter()
        for row in e.itertuples():
            s,first,*_,ok = raw[row.e]
            slots = {j for j in ok if j+lead<=first}
            usable = slots&available
            fired = usable&sent.keys()
            hit = row.early if lead else row.hit
            category = ('hit' if hit else 'no_window' if not slots else 'missing' if not usable else
                        'no_original' if not usable&originals else 'filtered' if not fired else
                        'opposite' if all(sent[j]!=s for j in fired) else 'used')
            if lead:
                assert row.reason=={'hit':'early','filtered':'absent','no_original':'absent'}.get(category,category)
            counts[category]+=1
        t['miss'].append(dict(**tag,minutes=lead*5,events=len(e),**{m:counts[m] for m in
                 ('hit','no_window','missing','no_original','filtered','opposite','used')}))
    counts = ind.why_false(raw,a)
    assert sum(counts.values())==sum(~a.hit)
    t['false'].append(dict(**tag,n=len(a),false=sum(~a.hit),
            **{m:counts[m] for m in ('no_event','late','room','delay','opposite','used')}))


def inference(test,ledger,paired):
    def outcome(phase,m):
        ref = ledger[phase,'Neutral']
        return ledger[phase,m].set_index('i').net_bp.reindex(ref.i,fill_value=0)
    def diff(phase):
        return outcome(phase,'StateNet')-outcome(phase,'PoolNet')
    x = diff('main')
    prev = pd.concat([diff('older'),diff('earlier')])
    close(test.prior_delta,prev.mean())
    close(test.delta,x.mean())
    close(paired[paired.phase=='main']['diff'],x)
    counts = np.zeros((10000,90),int)
    starts = np.random.default_rng(190606).integers(90,size=(10000,13))
    for j in range(90):
        np.add.at(counts,(np.arange(len(counts)),(starts[:,j//7]+j%7)%90),1)
    ix = x.index.to_numpy()//D-275
    n = counts@np.bincount(ix,minlength=90)
    total = counts@np.bincount(ix,weights=x,minlength=90)
    assert test.valid==sum(n>0)
    close([test.lo,test.hi],np.percentile(total[n>0]/n[n>0],[1.25,98.75]))


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    checks()
    data,base,local = {},{},{}
    for k in KEYS:
        data[k],base[k] = source(k)
        local[k] = features(data[k])
    names = ('decisions','fits','short','alerts','events','stress','summary','tests','paired','selection')
    log = {n:read_csv(folder/(n+('.csv.gz' if n in ('decisions','alerts','events') else '.csv'))) for n in names}
    records = defaultdict(list)
    for k,other in zip(KEYS,KEYS[::-1]):
        ledger = {}
        ctx = pair(local[k],local[other])
        b = local[k].b
        truth = dict(ind.events(b))
        due = previous.due(k)
        for phase,(start,end) in PERIODS.items():
            def subset(n):
                df = log[n]
                return df[(df.venue==k)&(df.phase==phase)]
            r = subset('decisions')
            equal(r.i,np.arange(start*D,end*D-12))
            g = r[r.ready].copy()
            for col in ("common","trending","outside","old_outside","high"):
                assert g[col].isin([True,False]).all()
                g[col] = g[col].astype(bool)
            equal(g.Neutral,base[k].loc[g.i])
            equal(g.i,r.i[ctx.local.valid[r.i]&r.i.isin(base[k].index)])
            fits(ctx,g,subset('fits'))
            actions(g,subset('short'),b)
            raw = {e:detail for e,detail in truth.items() if start*D+12<=e<end*D}
            tables = {n:subset(n) for n in ('alerts','events','stress','summary','selection')}
            for m in METHODS:
                def take(n):
                    x = tables[n]
                    return x[x.method==m]
                a,e = take('alerts'),take('events')
                ind.reconcile(g,a,e,raw,m)
                ind.accounts(b,due,a,take('stress'))
                ind.totals(a,e,take('summary'),None)
                tag = dict(venue=k,phase=phase,method=m)
                reasons(records,tag,raw,g,a,e)
                ledger[phase,m] = a
                size = len(ledger[phase,'Neutral'])
                sel = take('selection').iloc[0]
                assert sel.n==size and sel.taken==len(a)
                close(sel.per_original,a.net_bp.sum()/size if size else np.nan,atol=1e-9)
            mid = causality(data[k],data[other],end-1)
            records['checks'].append(dict(venue=k,phase=phase,ready=len(g),methods=len(METHODS),
                fits=len(subset('fits')),svd_days=(end-start+29)//30,perturbation_index=mid,
                alerts=len(tables['alerts']),events=len(raw),stress=len(tables['stress']),short=len(subset('short'))))
            print('verified',k,phase,flush=True)
        test = log['tests'].loc[log['tests'].venue==k].iloc[0]
        inference(test,ledger,log['paired'][log['paired'].venue==k])
    write(out,records)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    main(args.folder,args.output)
