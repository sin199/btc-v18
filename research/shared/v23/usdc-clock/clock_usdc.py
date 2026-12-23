"""Frozen USDT weights evaluated using another perpetual's local market as of T."""
import json
from pathlib import Path
import sys,subprocess

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'oi-selection'
sys.path.insert(0,str(OLD))
import select_oi as previous
from select_oi import np,pd,read,DAY,MIN,STEP,GZIP,PRICE,FIELDS
from collect_usdc import BEGIN,END

# Day boundaries exclusive on the right. Gap controls are never pooled with the 720 days.
WINDOWS = {
    'gap24':(1726099200000,5),'first':(1726531200000,360),
    'gap25':(1757635200000,5),'second':(1758067200000,360),
    'gap26':(1789171200000,5),'recent':(1789603200000,90),'extra':(1797379200000,7)}
REF = {2024:'first',2025:'second',2026:'recent',1222:'extra'}
PERIODS = {'main':('first','second'),'first':('first',),'second':('second',),
           'recent':('recent',),'extra':('extra',),'gaps':('gap24','gap25','gap26')}


def check(*tags):
    previous.check('DATA','LOCK','RESULTS','AUDIT','RANKS','HANDOFF')
    for tag in ['INPUTS',*tags]:
        subprocess.run(['sha256sum','--quiet','-c',tag+'.sha256'],cwd=HERE,check=True)


def load():
    with np.load(HERE/'data/bars.npz') as z:
        return z['one'],z['five'],z['good']


def candidates(m,b,good,start,days):
    i = (start-BEGIN)//STEP
    j = np.arange(i,i+days*288-12)
    assert j[0]>=288 and j[-1]+12<len(b)
    j = j[np.lib.stride_tricks.sliding_window_view(good,14).all(1)[j-13]]
    h,l,c = b[:,1:4].T
    past = j[:,None]-np.arange(1,13)
    top,low = h[past].max(1),l[past].min(1)
    above,below = h[j]>top,l[j]<low
    distance = np.where(above,h[j]-c[j-13],c[j-13]-l[j])
    ok = (above^below)&(low<c[j])&(c[j]<top)&(500*distance>=c[j-13])
    kept,last = [],-6
    for r in np.flatnonzero(ok):
        if j[r]-last>=6:
            last = j[r]
            kept.append(r)
    j = j[kept]
    u = np.where(above[kept],1,-1)
    peak = np.where(u==1,h[j],l[j])
    line = np.where(u==1,top[kept],low[kept])
    w = (j[:,None]+1)*5-np.arange(1,6)
    ordinal = 5-np.where(u[:,None]==1,m[w,1],-m[w,2]).argmax(1)
    volume = b[j[:,None]-np.arange(12),4]/1e6
    f = pd.DataFrame(dict(t=BEGIN+(j+1)*STEP,j=j,side=-u,edge=line))
    for lag in (1,3,12):
        f['r'+str(lag*5)] = u*(c[j]-c[j-lag])*10000/c[j-lag]
    f['beyond'] = 10000*u*(peak-line)/c[j-1]
    f['inside'] = 10000*u*(line-c[j])/c[j-1]
    f['width'] = 10000*(h[j]-l[j])/c[j-1]
    f['prior'] = 10000*(top[kept]-low[kept])/c[j-1]
    f['location'] = -u*(2*c[j]-h[j]-l[j])/(h[j]-l[j])
    f['share'] = volume[:,0]/volume.sum(1)
    f['minute'] = ordinal
    assert np.isfinite(f[PRICE]).all().all()
    return f


def policy(f,thresholds,score):
    q = f[['period','t','j','side','ready']].copy()
    q['score'] = score
    q['eligible'] = q.ready&q.score.ge(q.side.map(thresholds['95to99']))
    q['top'] = q.ready&q.score.ge(q.side.map(thresholds['99plus']))
    day = (q.t-1)//DAY
    for key,flag in [('first95',q.eligible),('first99',q.top)]:
        q[key] = flag&~day.where(flag).duplicated()
    q['target'] = q.first95&q.top
    q['later'] = q.top&~q.target
    assert (q.first99|~q.target).all()
    return q


def run(out):
    check('DATA')
    m,b,valid = load()
    models = json.loads((OLD/'locked/models.json').read_text())['bn']
    thresholds = read(OLD/'ranks/thresholds.csv').query("venue=='bn'").set_index('side')
    assert max(h['mature'] for h in models.values())<read(OLD/'locked/calibration.csv.gz').t.min()
    assert read(OLD/'locked/calibration.csv.gz').t.max()+60*MIN<=min(t for t,_ in WINDOWS.values())
    metrics = read(OLD/'data/metrics.csv.gz').set_index('t')
    q = pd.concat([candidates(m,b,valid,*interval).assign(period=key)
                   for key,interval in WINDOWS.items()],ignore_index=True)
    previous.append_metrics(q,metrics)
    assert q.t.is_monotonic_increasing and q.t.is_unique
    decisions = []
    for name,stale in [('native',False),('stale',True)]:
        score = np.full(len(q),np.nan)
        for side in (-1,1):
            a = q[q.ready&(q.side==side)]
            head = models[str(side)+'_full']
            np.testing.assert_allclose(head['cutoff'],thresholds.loc[side,'95to99'],rtol=0,atol=1.e-14)
            score[a.index] = previous.predict(a,head,stale)
        decisions.append(policy(q,thresholds,score).assign(clock=name))
    r = read(OLD/'locked/calls.csv.gz').query("venue=='bn'").reset_index(drop=True)
    r['period'] = r.year.map(REF)
    old = policy(r,thresholds,r.full_score)
    np.testing.assert_array_equal(old.first95,r.full)
    assert sum(old.target&old.period.isin(PERIODS['main']))==76
    decisions.append(old.assign(clock='reference'))
    mirror = old.assign(clock='mirror',j=(old.t-BEGIN)//STEP-1)
    decisions.append(mirror)
    a = pd.concat(decisions,ignore_index=True)
    assert not a.duplicated(['clock','t']).any()
    counts = a.assign(candidates=1).groupby(['clock','period'])[
        ['candidates','ready','eligible','first95','top','first99','target','later']].sum()
    out.mkdir(exist_ok=False)
    q.to_csv(out/'features.csv.gz',index=False,compression=GZIP)
    a.to_csv(out/'calls.csv.gz',index=False,compression=GZIP)
    counts.to_csv(out/'counts.csv')
    print(counts.loc['native'].to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
