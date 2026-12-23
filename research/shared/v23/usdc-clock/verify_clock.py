"""Walk the native candles in chronological order and recompute signals without the selection engine."""
from math import exp
from clock_usdc import HERE,OLD,check,read,np,pd,sys,Path,json,DAY,MIN,STEP,BEGIN,WINDOWS

PRICE = 'r5 r15 r60 beyond inside width prior location share minute'.split()
BINS = [95,99]


def verify_calendar():
    start = pd.Timestamp('2024-09-12',tz='UTC')
    for key,days in zip(('gap24','first','gap25','second','gap26','recent','extra'),(5,360,5,360,5,90,7)):
        assert WINDOWS[key]==(start.value//10**6,days)
        start += pd.Timedelta(days=days)
    assert start==pd.Timestamp('2026-12-23',tz='UTC')


def setup(chunk):
    high,low = max(chunk[1:-1,1]),min(chunk[1:-1,2])
    h,l,c = chunk[-1,1:4]
    if not low<c<high:
        return 'close_outside'
    if (h>high)==(l<low):
        return 'both_edges' if h>high else 'no_breach'
    side,bound,extreme = (-1,high,h) if h>high else (1,low,l)
    if (chunk[0,3]-extreme)*side*10000<20*chunk[0,3]:
        return 'short_move'
    return side,bound,extreme,high-low


def features(m,b,good):
    rows = []
    for key,(start,days) in WINDOWS.items():
        hold = start
        for t in range(start+STEP,start+days*DAY-60*MIN+1,STEP):
            j = (t-BEGIN)//STEP-1
            if t<hold or not good[j-13:j+1].all():
                continue
            candles = b[j-13:j+1]
            z = setup(candles)
            if isinstance(z,str):
                continue
            d,edge,touch,span = z
            hold = t+30*MIN
            h,l,c = b[j,1:4]
            rates = [10000*d*(1-c/b[j-n,3]) for n in [1,3,12]]
            measures = [10000*x/b[j-1,3] for x in (abs(touch-edge),abs(c-edge),h-l,span)]
            loc = d*((c-l)/(h-l)-(h-c)/(h-l))
            minute = max(i+1 for i,r in enumerate(m[5*j:5*j+5]) if r[1 if d<0 else 2]==touch)
            rows.append([t,key,j,d,edge,*rates,*measures,loc,b[j,4]/sum(candles[-12:,4]),minute])
    a = pd.DataFrame(rows,columns=['t','period','j','side','edge',*PRICE])
    x = read(OLD/'data/metrics.csv.gz').set_index('t')
    for lag,prefix in [(1,''),(2,'lag_')]:
        for field in ['oi','ratio']:
            seq = [x[field].reindex(a.t-(lag+i)*STEP).values for i in range(13)]
            vals = [np.log(seq[0]/seq[3]),np.log(seq[0]/seq[-1]),
                    np.log(seq[0]/seq[3])-np.log(seq[3]/seq[-1])/3,
                    np.log(seq[0]/(sum(seq[1:])/12))]
            for name,v in zip(['r15','r60','accel','level'],vals):
                a[prefix+field+'_'+name] = v
    a['ready'] = ~a.isna().any(axis=1)
    saved = read(HERE/'locked/features.csv.gz')
    assert a.period.equals(saved.period)
    keys = [k for k in a if k!='period']
    np.testing.assert_allclose(a[keys].values.astype(float),saved[keys].values.astype(float),atol=1.e-9,rtol=0)
    return a


def score(r,h,stale=False):
    z = [1.]
    for field,mean,sd in zip(h['cols'],h['mean'],h['sd']):
        x = getattr(r,'lag_'+field if stale and field not in PRICE else field)
        z.append(min(5,max(-5,(x-mean)/sd)))
    return sum(.5/(1+exp(-sum(a*b for a,b in zip(h[k],z)))) for k in ['hit','sustained'])


def verify_calls(a,q):
    heads = json.loads((OLD/'locked/models.json').read_text())['bn']
    cal = read(OLD/'locked/calibration.csv.gz').query("venue=='bn' & ready")
    levels = {}
    frozen = read(OLD/'ranks/thresholds.csv').query("venue=='bn'").set_index('side')
    for s,g in cal.groupby('side'):
        h = heads[str(s)+'_full']
        assert h['mature']<min(g.t) and max(g.t)+3600000<min(a.t)
        values = sorted(score(r,h) for r in g.itertuples())
        levels[s] = [values[((len(g)-1)*p+99)//100] for p in BINS]
        np.testing.assert_allclose(levels[s],frozen.loc[s,['95to99','99plus']].to_numpy(dtype=float),rtol=0,atol=1.e-13)
    usdt = read(OLD/'locked/calls.csv.gz').query("venue=='bn'")
    stats = []
    for k,part in q.groupby('clock'):
        rows = a if k in ['stale','native'] else usdt
        day95,day99 = set(),set()
        assert len(rows)==len(part)
        for r,x in zip(rows.itertuples(),part.itertuples()):
            assert (r.t,r.side,r.ready)==(x.t,x.side,x.ready)
            day = (x.t-STEP)//DAY
            if x.ready:
                v = score(r,heads[str(x.side)+'_full'],k=='stale')
                assert abs(v-x.score)<1.e-10
                lo,hi = [v>=y for y in levels[x.side]]
            else:
                assert np.isnan(x.score)
                lo,hi = False,False
            assert (lo,hi)==(x.eligible,x.top)
            assert (lo and day not in day95)==x.first95
            assert (hi and day not in day99)==x.first99
            assert (hi and day not in day95)==x.target and (hi and day in day95)==x.later
            if lo:
                day95.add(day)
            if hi:
                day99.add(day)
        stats.append(dict(clock=k,rows=len(part),ready=sum(part.ready),top=sum(part.top),
                          days95=len(day95),days99=len(day99),target=sum(part.target)))
    return pd.DataFrame(stats)


def why_absent(q,b,good):
    # Descriptive breakdown of BTCUSDT target times with no corresponding BTCUSDC setup.
    scope = q[q.period.isin(['first','second'])]
    native = scope[scope.clock=='native'].set_index('t')
    absent = scope[(scope.clock=='reference')&scope.target&~scope.t.isin(native.index)]
    result = []
    for x in absent.itertuples():
        j = (x.t-BEGIN)//STEP-1
        z = setup(b[j-13:j+1]) if good[j-13:j+1].all() else 'unavailable'
        prev = native[(native.index<x.t)&(native.period==x.period)].tail(1)
        cooling = len(prev)>0 and x.t-prev.index[0]<30*MIN
        assert isinstance(z,str) or cooling
        result.append(dict(t=x.t,side=x.side,cooling=cooling,shape=z if isinstance(z,str) else 'qualified'))
    return pd.DataFrame(result)


if __name__=='__main__':
    check('DATA','LOCK','GRADE','RESULTS')
    verify_calendar()
    data = np.load(HERE/'data/bars.npz')
    a = features(data['one'],data['five'],data['good'])
    q = read(HERE/'locked/calls.csv.gz')
    stats = verify_calls(a,q)
    reasons = why_absent(q,data['five'],data['good'])
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    stats.to_csv(out/'clocks.csv',index=False)
    reasons.to_csv(out/'absent.csv',index=False)
    print(stats.to_string(index=False))
    print(reasons.groupby(['cooling','shape']).size())
