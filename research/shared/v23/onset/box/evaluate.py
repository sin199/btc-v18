"""Only read the locked predictions. Reprice at the actual response-clock proxy."""
from lock import HERE, bars, np, pd, M, STEP, SCREEN, sys, Path
import hashlib
sys.path.insert(0,str(HERE.parent))
from score import inputs, amount, SLOT


def history(venue):
    c1,f1 = inputs(venue,'90d')
    c2,f2 = inputs(venue,'recent')
    c3 = pd.read_csv(HERE/f'inputs/{venue}-1m.csv.gz',index_col='t').close
    f3 = pd.read_csv(HERE/f'inputs/{venue}-funding.csv',index_col='t')
    c = pd.concat([c1,c2,c3])
    rates = pd.concat([f1,f2,f3.rate*f3.mark])
    assert (np.diff(c.index)==M).all() and rates.index.is_unique
    b = bars(venue)
    a = b[b.t>=c.index[0]].set_index('t')
    np.testing.assert_array_equal(a.close,c.loc[a.index])
    return a,c,rates


def simulate(path, p, side, lo, hi, delay):
    """path[0] is the T..T+5 response candle. entry validity is checked by caller."""
    stop = p*(1-side*.005)
    target = p*(1+side*.01)
    state = 'open'
    first, lead, when = 0,-1,999
    j, px = -1, np.nan
    for k,(o,h,l,c) in enumerate(path):
        if k==0 and delay==5:
            continue
        if not first and (k+1)*5-delay<=120 and (h>hi or l<lo):
            first = 2 if h>hi and l<lo else (1 if h>hi else -1)
            when = k
            lead = max(0,5*k-delay)
        if state!='open':
            continue
        best,worst = (h,l) if side>0 else (l,h)
        if side*(worst-stop)<=1e-8:
            j, state = k,'stop'
            px = stop if k==0 else (min(o,stop) if side>0 else max(o,stop))
        elif k and side*(best-target)>=-1e-8:
            j, state, px = k,'target',target
        elif k==36:
            j, state, px = k,'timeout',c
    full = len(path)==37
    return dict(state=state,stop=stop,target=target,idx=j,exit=px,first=first,lead=lead,
                strict=int(state=='target' and first==side and 2<=when<=j) if full else None)


def evaluate(v, g):
    b,c,rates = history(v)
    values = b[['open','high','low','close']].to_numpy()
    for r in g.itertuples():
        if r.period=='context' and (r.t<SCREEN or not r.B13):
            continue
        for method in ('B13','Follow','Fade','Box'):
            s = getattr(r,method)
            if not s or (r.period=='context' and method!='B13'):
                continue
            i = b.index.get_loc(r.t)
            path = values[i+1:i+38]
            for delay in (5,2):
                a = r.t+delay*M
                tag = dict(period=r.period,venue=v,method=method,t=r.t,side=s,
                           delay=delay,lo=r.lo,hi=r.hi,signal_px=r.price,arrival=a)
                if a>c.index[-1]:
                    yield dict(tag,state='pending')
                    continue
                p = c.at[a]
                if delay==5:
                    expired = path[0,1]>r.hi or path[0,2]<r.lo
                else:
                    expired = any(not r.lo<=c.at[r.t+k*M]<=r.hi for k in (1,2))
                if expired:
                    yield dict(tag,state='expired',first=0,lead=-1,strict=0,correct30=0)
                    continue
                trade = simulate(path,p,s,r.lo,r.hi,delay)
                tag.update(entry=p,**trade)
                j = tag.pop('idx')
                if a+30*M<=c.index[-1]:
                    tag['correct30'] = int(s*(c.at[a+30*M]-p)>0)
                if j>=0:
                    end = r.t+(j+1)*STEP
                    due = (a//SLOT+1)*SLOT
                    charge = s*rates.at[due]*10000/p if due<=end else 0.
                    net = amount(p,tag['exit'],s,5,2)-charge
                    stress = amount(p,tag['exit'],s,10,5)-charge
                    tag.update(closed=end,charge=charge,net=net,stress=stress)
                yield tag


def report(g):
    a = g[g.state!='expired']
    b = a[a.strict==1]
    assert a.net.notna().all()
    return dict(alerts=len(g),expired=len(g)-len(a),entries=len(a),
                longs=(a.side==1).sum(),long_ok=((a.side==1)&(a.correct30==1)).sum(),
                shorts=(a.side==-1).sum(),short_ok=((a.side==-1)&(a.correct30==1)).sum(),
                directional_first=(a.side==a['first']).sum(),too_soon=((a.lead>=0)&(a.lead<5)).sum(),
                stop=(a.state=='stop').sum(),target=(a.state=='target').sum(),
                timeout=(a.state=='timeout').sum(),strict=len(b),strict_rate=len(b)/len(g),
                lead_median=b.lead.median(),correct30=a.correct30.sum(),acc30=a.correct30.mean(),
                net=a.net.mean(),stress=a.stress.mean())


def score(dest):
    dest.mkdir(exist_ok=True,parents=True)
    for line in (HERE/'LOCK.sha256').read_text().splitlines():
        digest,path = line.split()
        assert hashlib.sha256((HERE/path).read_bytes()).hexdigest()==digest
    raw = pd.read_csv(HERE/'locked.csv.gz',float_precision='round_trip')
    a = pd.DataFrame([x for v,g in raw.groupby('venue') for x in evaluate(v,g)])
    a['local'] = pd.to_datetime(a.t+480*M,unit='ms').dt.strftime('%Y-%m-%d %H:%M')
    a['month'] = pd.to_datetime(a.t,unit='ms').dt.strftime('%Y-%m')
    z = a[(a.t>=SCREEN)&(a.method=='B13')&(a.delay==5)]
    z.to_csv(dest/'screen.csv',index=False)
    f = a[a.period!='context']
    f.to_csv(dest/'ledger.csv.gz',index=False,compression={'method':'gzip','mtime':0})
    keys = ['period','venue','method','delay']
    for filename,cols in [('summary',keys),('monthly',keys+['month'])]:
        rows = [dict(zip(cols,tag),**report(group)) for tag,group in f.groupby(cols)]
        pd.DataFrame(rows).to_csv(dest/(filename+'.csv'),index=False,float_format='%.8f')


if __name__ == '__main__':
    score(Path(sys.argv[1]) if len(sys.argv)>1 else HERE/'results')
