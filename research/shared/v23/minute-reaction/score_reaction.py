"""Settle locked alternatives at identical executable minute proxies. Never choose with outcomes."""
from lock_reaction import HERE,MIX,REV,old,read,np,pd,GZIP,MARKETS,RULES,pin,Path,sys
from score_reversal import cashflows,WEEK,classify

DATES = {'main':[2024,2025],'2024':[2024],'2025':[2025],'2026':[2026]}
CONTROLS = ['raw_direct','away','toward','hour','minute','edge']
MIN = 60000


def market(k,y,c,w):
    b,m,v,x = old.data(k,y)
    assert c.t.is_unique
    np.testing.assert_array_equal(b.t.values[c.j],c.t)
    w = w.copy()
    w['valid149'] = (w.wave.abs()-w.t>=13*MIN)&(classify(m,w.j.values,3,13)[0]==w.side)
    assert (w.valid89==((w.wave.abs()-w.t>=12*MIN)&(w.second89==w.side))).all()
    fields = ['venue','year','clock','t','day','j','u','touched','signal','level2']+CONTROLS
    rows = []
    for tag in RULES:
        send = c[c[tag]!=0]
        rows.append(send[fields].assign(method=tag,side=send[tag]))
    f = pd.concat(rows,ignore_index=True)
    j,s,t = f.j.values,f.side.values,f.t.values
    begin = (j+1)*5
    ready = v[j]
    f['complete'] = ready
    f['exit'] = m[begin+59,3].astype('int64')
    anchor = w.set_index('j').reindex(j)
    f['wave'] = anchor.wave.fillna(0).to_numpy(dtype='int64')
    flows = cashflows(k,y,b,c.t)
    times = np.array(sorted(flows),dtype='int64')
    amount = np.r_[0.,np.cumsum([flows[stamp] for stamp in times])]
    for d,offset in [('89',2),('149',3)]:
        price = m[begin+offset,0].astype('int64')
        f['price'+d] = price
        payment = amount[times.searchsorted(t+60*MIN,'right')]-amount[times.searchsorted(t+offset*MIN,'right')]
        denom = np.where(ready,price,1)
        moves = s[:,None]*(m[begin[:,None]+[29,44,59],3].astype('int64')-price[:,None])
        gain = moves[:,2]
        gross = gain*10000/denom
        fee = 1+f.exit.values/denom
        funding = s*payment*1.e8/denom
        for key,a in dict(gross=gross,fund=funding,net=gross-7*fee-funding,stress=gross-15*fee-funding).items():
            f[key+d] = np.where(ready,a,np.nan)
        sustained = ready&(moves>0).all(1)
        eligible = anchor['valid'+d].eq(True).values & anchor.ready.eq(True).values
        early = eligible&(anchor.side.values==s)
        f['right'+d] = ready&(gain>0)
        f['held'+d] = sustained
        f['onset'+d] = eligible
        f['early'+d] = early
        f['joint'+d] = early&sustained&(gain*5000>7*price)
        f['gain'+d] = ready&(gain*200>=price)
        f['loss'+d] = ready&(gain*200<=-price)
        near = np.where(f.u.values[:,None]>0,m[begin[:,None]+np.arange(offset),1],
                        m[begin[:,None]+np.arange(offset),2]).astype('int64')
        f['hit'+d] = ready&(f.u.values[:,None]*(near*2-f.level2.values[:,None])>=0).any(1)
    return f,w


def summary(f,w):
    for side in [0,1,-1]:
        a = f if side==0 else f[f.side==side]
        possible = w[w.ready] if side==0 else w[w.ready&(w.side==side)]
        def catches(tag,d):
            return set(a.wave[(a.method==tag)&a['early'+d]])
        for d in ['89','149']:
            all_waves = set(possible.wave[possible['valid'+d]])
            ref = catches('direct',d)
            for method in RULES:
                q = a[a.method==method]
                right = q['right'+d]
                net = q['net'+d]
                got = catches(method,d)
                assert got<=all_waves
                yield dict(side=side,delay=int(d),method=method,n=len(q),right=sum(right),accuracy=right.mean(),
                           unknown=sum(~q.complete),touched=sum(q.touched),at_price=sum(q['hit'+d]),
                           held=sum(q['held'+d]),gain50=sum(q['gain'+d]),loss50=sum(q['loss'+d]),
                           launch=sum(q['onset'+d]),caught=len(got),available=len(all_waves),
                           missed=len(all_waves-got),joint=sum(q['joint'+d]),lost_direct=len(ref-got),
                           new_direct=len(got-ref),lost_wait=len(catches(method,'15')-got),
                           new_wait=len(got-catches(method,'15')),gross=q['gross'+d].mean(),
                           fund=q['fund'+d].mean(),net=net.mean(),positive=sum(net>0),stress=q['stress'+d].mean())


def changes(f):
    a = f[f.method=='react'].set_index('t')
    b = f[f.method=='direct'].set_index('t')
    overlap = a.index.intersection(b.index)
    for side in [0,1,-1]:
        for name,source,mask in [('retained',a,a.index.isin(b.index)),('retained_direct',b,b.index.isin(a.index)),
                                 ('added',a,~a.index.isin(b.index)),('removed',b,~b.index.isin(a.index))]:
            q = source[mask]
            if side:
                q = q[q.side==side]
            flips = sum(q.side!=b.loc[q.index,'side']) if name=='retained' else None
            yield dict(side=side,group=name,n=len(q),right=sum(q.right89),reversed=flips,
                       caught=q.wave[q.early89].nunique(),net=q.net89.mean())
    assert len(overlap)+len(a.index.union(b.index))==len(a)+len(b)


def matched(f):
    a = f[f.method.isin(['direct','react'])].copy()
    a['block'] = (a.day-275)//90
    stats = a.groupby(['year','block','side','method']).agg(
        n=('t','size'),right=('right89','sum'),net=('net89','sum'),known=('complete','sum')).unstack(fill_value=0)
    for side in [0,1,-1]:
        g = stats if not side else stats[stats.index.get_level_values('side')==side]
        common = g['n'].min(axis=1)
        for tag in ['direct','react']:
            own = g.xs(tag,axis=1,level='method')
            expected = own.mul((common/own.n).fillna(0),axis=0).sum()
            yield dict(side=side,method=tag,n=sum(own.n),kept=sum(common),strata=sum(common>0),
                       removed=sum(own.n-common),expected=expected.right,
                       accuracy=expected.right/expected.n if expected.n else np.nan,
                       net=expected.net/expected.known if expected.known else np.nan)


def paired(f,cal):
    begin = int(cal.begin.min())
    n = int(np.ceil((cal.end.max()-begin)/WEEK))
    draws = np.random.default_rng(2361).integers(n,size=(10000,n))
    counts = np.stack([np.bincount(line,minlength=n) for line in draws])
    def rates(q,right):
        ix = (q.t.values-begin-1)//WEEK
        a = np.bincount(ix,minlength=n)
        b = np.bincount(ix,weights=np.asarray(right,float),minlength=n)
        total = counts@a
        with np.errstate(divide='ignore',invalid='ignore'):
            return (counts@b)/total
    def ci(a):
        return np.nanpercentile(a,[2.5,97.5]) if np.isfinite(a).any() else (np.nan,np.nan)
    for side in [0,1,-1]:
        a = f if not side else f[f.side==side]
        q = a[a.method=='react']
        obs = q.right89
        boot = rates(q,obs)
        lo,hi = ci(boot)
        row = dict(side=side,n=len(q),right=sum(obs),accuracy=obs.mean(),lo=lo,hi=hi,
                   draws=sum(np.isfinite(boot)),joint=sum(q.joint89),net=q.net89.mean())
        for rule in ['direct']+CONTROLS:
            if rule=='direct':
                other = a[a.method=='direct']
                r = other.right89
            else:
                other = q
                r = q.complete&(q[rule]*(q.exit-q.price89)>0)
                row[rule+'_fixed'] = sum(obs&~r)
                row[rule+'_spoiled'] = sum(~obs&r)
            diff = boot-rates(other,r)
            lower,upper = ci(diff)
            row.update({rule+'_n':len(r),rule+'_right':sum(r),rule+'_delta':obs.mean()-r.mean(),
                        rule+'_lo':lower,rule+'_hi':upper,rule+'_draws':sum(np.isfinite(diff))})
        row['pass_side'] = bool(side and len(q)>=40 and obs.mean()>=.7 and lo>.6 and
                                row['direct_lo']>0 and row['raw_direct_lo']>0 and sum(q.joint89) and row['net']>0)
        yield row


def run(out):
    pin('FORECAST')
    calls = read(HERE/'locked/calls.csv.gz')
    members = read(old.WAVE/'results/members.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    pieces = []
    for k,y in MARKETS:
        if y<2024:
            continue
        def group(a):
            return a[(a.venue==k)&(a.year==y)]
        f,w = market(k,y,group(calls),group(members))
        # Identical directions and clocks, hypothetically available immediately at T.
        # This separates the one-minute repricing from the selection change.
        first = w[w.ready&w.valid15].set_index('j').side
        f['early15'] = f.side.values==first.reindex(f.j).to_numpy()
        pieces.append((f,w))
    ledger,opps = [pd.concat(arr,ignore_index=True) for arr in zip(*pieces)]
    tables = {s:[] for s in ['summary','paired','matched','changes']}
    for k in ['bn','okx']:
        for period,years in DATES.items():
            def take(a):
                return a[(a.venue==k)&a.year.isin(years)]
            for clock in ['original','mixed']:
                def add(tag,records):
                    tables[tag].extend(dict(venue=k,clock=clock,period=period,**r) for r in records)
                f = take(ledger)
                f = f[f.clock==clock]
                add('summary',summary(f,take(opps)))
                if period=='main':
                    add('paired',paired(f,take(calendar)))
                    add('matched',matched(f))
                    add('changes',changes(f))
    out.mkdir(exist_ok=False)
    ledger.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    for key,rows in tables.items():
        pd.DataFrame(rows).to_csv(out/(key+'.csv'),index=False)
    print({k:len(val) for k,val in tables.items()})


if __name__=='__main__':
    run(Path(sys.argv[1]))
