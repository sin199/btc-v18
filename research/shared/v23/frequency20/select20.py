"""F20 freezes alert times using only past daily scores and the first crossing today."""
from pathlib import Path
import sys,subprocess,json
ROOT = Path(__file__).resolve().parent
OLD = ROOT.parent/'oi-selection'
LAST = ROOT.parent/'usdc-clock'
sys.path.insert(0,str(OLD))
import select_oi as oi
from select_oi import read,np,pd,MIN,DAY,STEP,GZIP
WINDOWS = {2024:('2024-09-17',360),2025:('2025-09-17',360),
           2026:('2026-09-17',90),1222:('2026-12-16',7)}
SCHEMES = {'f20':('full',33),'r15':('full',15),'r24':('full',24),'r30':('full',30),
           'price20':('price',33),'stale20':('stale',33)}
METHODS = list(SCHEMES)+['first95','strict','ready','raw']
PERIODS = {'main':[2024,2025],'first':[2024],'second':[2025],'recent':[2026],'extra':[1222]}


def check(*tags):
    oi.check('DATA','LOCK','RANKS','HANDOFF')
    for name in ['INPUTS',*tags]:
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=ROOT,check=True)


def day0(ymd):
    return pd.Timestamp(ymd,tz='UTC').value//10**6//DAY


def days():
    calendar = [day0(start)+d for start,n in WINDOWS.values() for d in range(n)]
    return np.array(list(range(day0('2024-09-12')-90,day0('2024-09-12')))+calendar)


def rolling(daily,rank):
    # Exactly the 90 complete preceding research days. An unavailable day never qualifies.
    a = np.lib.stride_tricks.sliding_window_view(daily,90)[:-1]
    cut = np.partition(a,90-rank,axis=1)[:,90-rank]
    return np.where(np.isfinite(cut),cut,np.inf)


def crosses(day,z,cuts):
    flag = np.isfinite(z)&(z>=cuts)
    first = np.zeros(len(z),bool)
    first[np.flatnonzero(flag)[np.unique(day[flag],return_index=True)[1]]] = True
    return first


def freeze(venue,train,cal,a,h,high):
    a = a.reset_index(drop=True)
    cal = cal[cal.ready].copy()
    assert train.t.max()+60*MIN<cal.t.min() and cal.t.max()+60*MIN<a.t.min()
    assert a.t.is_unique and a.t.is_monotonic_increasing and a.t.diff().dropna().min()>=30*MIN
    timeline = days()
    daily = []
    result = a[['venue','year','t','j','side','ready','full_score','price_score','stale_score']].copy()
    result['day'] = (a.t-STEP)//DAY
    result['block'] = -1
    for year,(start,n) in WINDOWS.items():
        mask = a.year==year
        offset = result.loc[mask,'day']-day0(start)
        assert len(offset) and offset.between(0,n-1).all()
        result.loc[mask,'block'] = offset//30+1
    result['first95'] = a.full
    result['strict'] = a.full&(a.full_score>=a.side.map(high))
    result['raw'] = True
    for name in SCHEMES:
        result[name] = False
    for side in [-1,1]:
        c = cal[cal.side==side]
        b = a[a.side==side]
        known = b[b.ready]
        testday = result.day.iloc[b.index].values
        base = pd.DataFrame(dict(venue=venue,side=side,day=timeline[90:]))
        for kind in ['full','price','stale']:
            head = h[str(side)+('_price' if kind=='price' else '_full')]
            scores = oi.predict(c,head,kind=='stale')
            np.testing.assert_allclose(oi.predict(known,head,kind=='stale'),known[kind+'_score'],atol=1.e-13,rtol=0)
            z = np.r_[scores,b[kind+'_score'].values]
            ids = np.r_[(c.t.values-STEP)//DAY,testday]
            mx = pd.Series(z).groupby(ids).max().reindex(timeline).fillna(-np.inf).to_numpy()
            base[kind+'_max'] = mx[90:]
            for name,(field,k) in SCHEMES.items():
                if kind!=field:
                    continue
                base[name+'_cut'] = rolling(mx,k)
                cut = base.set_index('day')[name+'_cut'].loc[testday].values
                result.loc[b.index,name] = crosses(testday,b[kind+'_score'].values,cut)
        daily.append(base)
    assert not result[result.f20].duplicated(['day','side']).any()
    assert (result.ready|~result.f20).all()
    return result,pd.concat(daily,ignore_index=True)


def run(out):
    check()
    models = json.loads((OLD/'locked/models.json').read_text())
    high = read(OLD/'ranks/thresholds.csv')
    files = [read(OLD/'locked'/(p+'.csv.gz')) for p in ['training','calibration','calls']]
    runs = [freeze(k,*[x[x.venue==k] for x in files],models[k],high[high.venue==k].set_index('side')['99plus'])
            for k in ('bn','okx')]
    out.mkdir(exist_ok=False)
    a,daily = [pd.concat(v,ignore_index=True) for v in zip(*runs)]
    for p,v in [('calls',a),('thresholds',daily)]:
        v.to_csv(out/(p+'.csv.gz'),index=False,compression=GZIP)
    t = a.groupby(['venue','year','block'])[METHODS].sum()
    assert len(t)==2*(24+3+1)
    t.to_csv(out/'frequency.csv')
    print(t.groupby(level=[0,1]).sum().to_string())
    print(a[a.f20].groupby(['venue','year','side']).size().unstack())


if __name__=='__main__':
    run(Path(sys.argv[1]))
