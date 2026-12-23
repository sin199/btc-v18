"""Independent serial replay of scoring, daily order and withheld controls."""
from math import exp
from collections import defaultdict,deque
from datetime import date,timedelta
from select20 import ROOT,OLD,read,np,pd,check,sys,Path,json

NAMES = {'f20':('full',33),'price20':('price',33),'stale20':('stale',33),
         'r15':('full',15),'r24':('full',24),'r30':('full',30)}
SPAN = [(2024,'2024-09-17',360),(2025,'2025-09-17',360),(2026,'2026-09-17',90),(1222,'2026-12-16',7)]


def stamp(s):
    return (date.fromisoformat(s)-date(1970,1,1)).days


def scores(r,model):
    def predict(price,stale):
        h = model[str(r.side)+('_price' if price else '_full')]
        z = [1.]
        for name,mu,sd in zip(h['cols'],h['mean'],h['sd']):
            if stale and name.startswith(('oi_','ratio_')):
                name = 'lag_'+name
            z.append(max(-5,min(5,(getattr(r,name)-mu)/sd)))
        logits = [sum(a*b for a,b in zip(h[key],z)) for key in ['hit','sustained']]
        return sum(1/(2+2*exp(-v)) for v in logits)
    return {'price':predict(True,False),'full':predict(False,False),'stale':predict(False,True)}


def replay():
    cal = read(OLD/'locked/calibration.csv.gz')
    source = read(OLD/'locked/calls.csv.gz')
    calls = read(ROOT/'locked/calls.csv.gz')
    thresholds = read(ROOT/'locked/thresholds.csv.gz').set_index(['venue','side','day'])
    heads = json.loads((OLD/'locked/models.json').read_text())
    assert len(calls)==len(source)
    cal_end = stamp('2024-09-12')
    dates = [(None,x,-1) for x in range(cal_end-90,cal_end)]
    dates.extend((y,stamp(start)+d,d//30+1) for y,start,n in SPAN for d in range(n))
    results = []
    for k,h in heads.items():
        logs = defaultdict(list)
        for a in (cal,source):
            for r in a[a.venue==k].itertuples():
                logs[(r.t-1)//86400000].append(r)
        saved = iter(calls[calls.venue==k].itertuples())
        cuts = {}
        for side in (1,-1):
            values = sorted(scores(r,h)['full'] for r in cal[(cal.venue==k)&(cal.side==side)&cal.ready].itertuples())
            cuts[side] = [values[((len(values)-1)*v+99)//100] for v in (95,99)]
        past = defaultdict(lambda:deque(maxlen=90))
        examined,alerts = 0,0
        for y,day,block in dates:
            levels = {}
            high = defaultdict(lambda:-np.inf)
            if y:
                for side in (1,-1):
                    stored = thresholds.loc[(k,side,day)]
                    for name,(family,rank) in NAMES.items():
                        prev = sorted(past[side,family],reverse=True)
                        assert len(prev)==90
                        cut = prev[rank-1] if np.isfinite(prev[rank-1]) else np.inf
                        assert np.isclose(cut,stored[name+'_cut'],rtol=0,atol=1.e-12)
                        levels[side,name] = cut
            sent = set()
            slot = False
            for r in sorted(logs[day],key=lambda x:x.t):
                if y:
                    x = next(saved)
                    assert (r.t,r.side,r.ready,r.j,day,block,y)==(x.t,x.side,x.ready,x.j,x.day,x.block,x.year)
                    examined += 1
                if not r.ready:
                    if y:
                        assert not any(getattr(x,name) for name in [*NAMES,'strict','first95'])
                    continue
                z = scores(r,h)
                for family,value in z.items():
                    high[r.side,family] = max(high[r.side,family],value)
                    if y:
                        assert abs(getattr(x,family+'_score')-value)<1.e-12
                if not y:
                    continue
                for name,(family,rank) in NAMES.items():
                    tag = (r.side,name)
                    alert = tag not in sent and z[family]>=levels[tag]
                    assert alert==getattr(x,name)
                    if alert:
                        sent.add(tag)
                        alerts += int(name=='f20')
                first = not slot and z['full']>=cuts[r.side][0]
                assert x.first95==first and x.strict==(first and z['full']>=cuts[r.side][1])
                slot |= first
            for s in (-1,1):
                for family in ('full','price','stale'):
                    past[s,family].append(high[s,family])
        assert next(saved,None) is None
        results.append(dict(venue=k,candidates=examined,alerts=alerts,days=len(dates)-90))
    return pd.DataFrame(results)


def check_tables():
    labels = read(OLD/'results/ledger.csv.gz')
    q = read(ROOT/'locked/calls.csv.gz')
    # Independent join by venue and event time. Recompute all controls as integer tallies.
    histories = defaultdict(list)
    for r in labels.itertuples():
        histories[r.venue,r.delay].append(r)
    rows = {(x.venue,x.t):x for x in q.itertuples()}
    groups = {'main':[2024,2025],'first':[2024],'second':[2025],'recent':[2026],'extra':[1222]}
    summary = read(ROOT/'secondary/summary.csv')
    for (k,d,p,s),table in summary.groupby(['venue','delay','period','side']):
        pool = [r for r in histories[k,d] if r.year in groups[p] and (not s or r.side==s)]
        def stratum(r):
            return r.year,(r.j-79200)//25920,r.side
        rates = defaultdict(list)
        for r in pool:
            if r.ready:
                rates[stratum(r)].append(r.right)
        rates = {z:sum(v)/len(v) for z,v in rates.items()}
        for rec in table.itertuples():
            selected = [r for r in pool if getattr(rows[k,r.t],rec.method)]
            assert len(selected)==rec.n and rec.raw==len(pool)
            assert rec.silent==rec.days-len({(r.t-1)//86400000 for r in selected})
            assert rec.missed_sustained==sum(r.sustained for r in pool)-sum(r.sustained for r in selected)
            assert rec.missed_right==sum(r.right for r in pool)-sum(r.right for r in selected)
            for key in 'right missing flat hit5 hit30 sustained three first_right first_wrong dual quiet fade5 trend5 trend60 long short'.split():
                assert sum(getattr(r,key) for r in selected)==getattr(rec,key)
            if rec.n and rec.method!='raw':
                assert abs(sum(rates[stratum(r)] for r in selected)/rec.n-rec.matched)<1.e-11
    changes = read(ROOT/'secondary/change.csv')
    for r in changes.itertuples():
        sub = []
        for x in histories[r.venue,r.delay]:
            if x.year not in groups[r.period] or (r.side and r.side!=x.side):
                continue
            event = rows[r.venue,x.t]
            if (event.f20,event.strict)=={'retained':(1,1),'new':(1,0),'omitted':(0,1)}[r.group]:
                sub.append(x)
        assert len(sub)==r.n and r.right==sum(x.right for x in sub)
    return len(summary),len(changes)


if __name__=='__main__':
    check('LOCK','SECONDARY')
    frame = replay()
    print(frame.to_string(index=False),flush=True)
    print('Control rows:',check_tables(),flush=True)
    frame.to_csv(Path(sys.argv[1]),index=False)
