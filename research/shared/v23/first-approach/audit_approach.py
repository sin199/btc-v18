"""Separate chronological implementation with one-bar updates and no signal module calls."""
from importlib.util import spec_from_file_location, module_from_spec
from decide import (HERE,REV,old,np,pd,Path,sys,read,check,CASES,ProcessPoolExecutor)
spec = spec_from_file_location('prior_checks',REV/'audit.py')
prior = module_from_spec(spec)
spec.loader.exec_module(prior)
eq = prior.eq


def walk(b,x,y,line,records):
    prices = np.nan_to_num(b[['open','high','low','close']].to_numpy(),nan=0.)
    bars = np.rint(prices*10000).astype('int64').tolist()
    valid = [o>0 and v>0 and np.isfinite(v) and h>=max(o,c) and 0<l<=min(o,c)
             for (o,h,l,c),v in zip(bars,b.volume,strict=True)]
    warm = np.isfinite(x.to_numpy()).all(axis=1)
    stamps = b.t.to_numpy()
    rows = {(r.day,r.u):r for r in records.itertuples()}
    assert len(rows)==len(records)==2*(len(bars)//288-275)
    last_time = -86400000
    for day in range(275,len(bars)//288):
        start = 288*day
        init = bars[start-288:start]
        extrema = {1:max(h for o,h,l,c in init),-1:min(l for o,h,l,c in init)}
        previous = init[-1][3]
        key = {u:extrema[u]+(extrema[u] if line=='prior' else previous) for u in (1,-1)}
        live = set()
        status = {}
        for u,p in key.items():
            if not all(valid[start-288:start]):
                status[u] = 'gap'
            elif abs(p-2*previous)*400<=p:
                status[u] = 'starts_near'
            else:
                live.add(u)
        for i in range(start,min(start+288,len(bars)-12)):
            if not live:
                break
            if not valid[i]:
                status.update({u:'gap' for u in live})
                live.clear()
                break
            o,h,l,c = bars[i]
            first = []
            if 1 in live and h*800>=399*key[1]:
                first.append(1)
            if -1 in live and l*800<=401*key[-1]:
                first.append(-1)
            for u in first:
                live.remove(u)
                r = rows[day,u]
                p = key[u]
                before = bars[i-12][3]
                last = bars[i-1][3]
                earlier = bars[i-48][3]
                assert r.j==i and r.t==stamps[i] and r.hour==np.sign(c-before)
                assert r.near==(400*u*(p-2*c)<p)
                side = 0
                top = u==1
                if len(first)==2:
                    why = 'double'
                elif not warm[i]:
                    why = 'gap'
                elif (top and 2*h>=p) or (not top and 2*l<=p):
                    why = 'touched'
                elif h==l or abs(2*c-p)*1000<p or abs(2*c-p)*250>p:
                    why = 'range'
                elif u*(last-before)*2000<3*before:
                    why = 'weak'
                elif (top and c>o and c>earlier and 3*c>=2*h+l) or (
                        not top and c<o and c<earlier and 3*c<=2*l+h):
                    side,why = u,'follow'
                elif (top and c<o and 3*c<=h+2*l and h-o>=o-c) or (
                        not top and c>o and 3*c>=2*h+l and o-l>=c-o):
                    side,why = -u,'reject'
                else:
                    why = 'mixed'
                flag = 'silent'
                if side:
                    now = int(stamps[i])
                    if now-last_time<3600000:
                        flag = 'cooldown'
                    elif (now-1)//86400000==(last_time-1)//86400000:
                        flag = 'daily'
                    else:
                        last_time = now
                        flag = 'boundary' if (y in [2024,2025] and day in [364,454] and i%288>=276) else 'sent'
                assert (r.side,r.reason,r.state)==(side,why,flag),(r,side,why,flag)
        for u in live:
            status[u] = 'unreached'
        for u,p in key.items():
            r = rows[day,u]
            assert p==r.level2
            if u in status:
                assert r.j==-1 and r.t==0 and not r.near and not r.hour
                assert (r.side,r.reason,r.state)==(0,status[u],'silent')


def verify_case(case):
    k,y = case
    def subset(file):
        f = read(file)
        return f[(f.venue==k)&(f.year==y)].reset_index(drop=True)
    b,m,v,x = old.data(k,y)
    events = subset(HERE/'locked/decisions.csv.gz')
    alerts = subset(HERE/'locked/alerts.csv.gz')
    ledger = subset(HERE/'results/ledger.csv.gz')
    w = subset(REV/'results/early_windows.csv.gz' if y<2022 else old.WAVE/'results/members.csv.gz')
    pd.testing.assert_frame_equal(events[events.state=='sent'].reset_index(drop=True),alerts)
    pd.testing.assert_frame_equal(ledger[alerts.columns],alerts)
    for name in ['prior','midpoint']:
        walk(b,x,y,name,events[events.line==name])
    prior.labels(b,m,v,x,w)
    prior.verify_ledger(k,y,m,b,v,ledger,w)
    for r in ledger.itertuples():
        start = (r.t-int(b.t.iloc[0])+300000)//60000
        assert r.signal==round(10000*b.close.iloc[r.j])
        assert r.exit==m[start+59,3]
        for d,n in [('89',2),('15',1)]:
            price = int(m[start+n,0])
            assert price==getattr(r,'entry'+d)
            ok = r.complete
            for bar in m[start:start+n]:
                if (r.u==1 and 2*int(bar[1])>=r.level2) or (r.u==-1 and 2*int(bar[2])<=r.level2):
                    ok = False
            assert getattr(r,'untouched'+d)==ok
            assert getattr(r,'clear'+d)==(ok and r.u*(r.level2-2*price)>0)
            for name,s in {'toward':r.u,'away':-r.u,'hour':r.hour}.items():
                assert getattr(r,name+d)==(r.complete and s*(r.exit-price)>0)
    print(k,y,len(events),len(alerts),flush=True)
    return dict(venue=k,year=y,levels=len(events),first=int(sum(events.j>=0)),alerts=len(alerts),
                unpriced=int(sum(~ledger.complete)),members=len(w))


if __name__=='__main__':
    check('DECISIONS','RESULTS')
    with ProcessPoolExecutor(2) as workers:
        pd.DataFrame(list(workers.map(verify_case,CASES))).to_csv(Path(sys.argv[1]),index=False)
