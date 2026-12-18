"""Check clock, ledger and benchmark without importing the W12 scoring functions."""
import gzip
import json
import hashlib
from datetime import date,timedelta
from clock12 import (HERE,W10,D,F,Path,sys,np,pd,tape,segments,read,VENUES,stamp)
from revision12 import reconcile
from models.nyopen.model import predict
sys.path.insert(0,str(W10))
from verify10 import endpoints


def close(a,b):
    np.testing.assert_allclose(a,b,atol=1e-8,rtol=0,equal_nan=True)


def daylight(day):
    # US rule for all years in these tests. At 09:15 the switch has taken place.
    march = date(day.year,3,8)
    nov = date(day.year,11,1)
    first_sun = lambda x:x+timedelta(days=(6-x.weekday())%7)
    return first_sun(march)<=day<first_sun(nov)


def audit_days(k,b,d,lo,hi,actions,timing):
    idx = []
    change = []
    acts = np.zeros(hi-lo,int)
    day0 = pd.Timestamp(int(b[lo,0]),unit='ms').date()
    for offset,row in enumerate(d.itertuples()):
        day = day0+timedelta(days=offset)
        dst = daylight(day)
        i = lo+offset*D+(13 if dst else 14)*12+2
        assert str(day)==row.date and i==row.i and bool(row.dst)==dst
        assert row.T_ms==b[i,0]+F and (day.weekday()<5)==row.weekday
        h = [dict(t=int(t),c=float(c),v=float(v)) for t,_,_,_,c,v in b[i-12:i+1]]
        q = dict(t=h[-1]['t'],close_ms=int(row.T_ms),asof_ms=int(row.T_ms),history={k:h},venue=k)
        r = predict(q)
        assert (r['status']=='ready')==row.ready and r['side']==row.side
        assert predict(dict(q,asof_ms=int(row.T_ms)-1))['status']=='missing'
        assert predict(dict(q,history={k:h[1:]}))['status']=='missing'
        assert predict(dict(q,history={k:h[:-1]+[dict(h[-1],v=0)]}))['status']=='missing'
        if r['side']:
            acts[i-lo] = r['side']
            idx.append(i)
        obs = []
        for j,v in zip((i-24,i,i+24),(row.g7,row.g9,row.g11)):
            x,y = b[j+2,1],b[j+12,4]
            ok = b[j+2,5]>0 and b[j+12,5]>0
            close((y-x)*10000/x if ok else np.nan,v)
            obs.append(float(abs(y-x)>=.005*x-1e-8) if ok else np.nan)
        assert np.isfinite(sum(obs))==row.paired
        change.append(obs[1]-(obs[0]+obs[2])*.5 if row.weekday else np.nan)
    assert len(d)*D==hi-lo
    if len(actions):
        np.testing.assert_array_equal(actions.t,b[lo:hi,0])
        np.testing.assert_array_equal(actions.side,acts)
        c = np.r_[0,(b[:,5]==0).cumsum()]
        ids = np.arange(lo,hi)
        np.testing.assert_array_equal(actions.ready,c[ids+1]==c[ids-12])
        # Resample the indexed daily values directly without using the count matrix.
        rng = np.random.default_rng(191212)
        z = np.array(change)
        n = len(z)
        samples = []
        for _ in range(100):
            j = rng.integers(n,size=(100,(n+6)//7,1))
            ix = ((j+np.arange(7))%n).reshape(100,-1)[:,:n]
            samples.extend(np.nanmean(z[ix],axis=1))
        assert len(timing)==1
        row = timing.iloc[0]
        close(row.gain,np.nanmean(z))
        close([row.low,row.high],np.percentile(samples,[.625,99.375]))
    return idx


def check_ledger(b,lo,hi,a,e,s,stress):
    sent = dict(zip(a.i,a.side))
    history = {}
    expected = [(t,side,f,[j for j in slots if j<hi-12]) for t,side,f,slots in endpoints(b,hi)
                if t>=lo+12]
    assert len(e)==len(expected)
    for row,(t,side,f,slots) in zip(e.itertuples(),expected):
        assert (t,side,f,len(slots))==(row.e,row.side,row.first,row.slots)
        pairs = [j for j in slots if j not in history and sent.get(j)==side]
        if pairs:
            j = min(pairs)
            history[j] = t
            assert j==row.i and (f-j>=3)==row.early
        else:
            assert pd.isna(row.i)
    assert history==dict(zip(a.i[a.hit],a.e[a.hit]))
    for side in [0,1,-1]:
        sub = a[a.side==side] if side else a
        i,ds = sub.i.to_numpy(int),sub.side.to_numpy(int)
        row = s[s.side==side].iloc[0]
        assert (row.sent,row.hits,row.early)==(len(sub),sub.hit.sum(),sub.early.sum())
        for v in stress[stress.side==side].itertuples():
            pos = i+1+v.delay//5
            ok = (b[pos,5]>0)&(b[i+12,5]>0)
            x,y = b[pos,1],b[i+12,4]
            fees = v.fee*(x+y+ds*v.slip*(x-y)/10000)
            pl = (ds*(y-x)*10000-v.slip*(x+y)-fees)/x
            assert ok.sum()==v.priced
            close(v.net_bp,pl[ok].mean())
            if (v.delay,v.fee,v.slip)==(5,5,2):
                close(sub.net_bp,np.where(ok,pl,np.nan))
                close(row.net_bp,pl[ok].mean())
                close(row.accuracy,np.mean(ds[ok]*(y[ok]-x[ok])>0))


def check_lab(src):
    lab = HERE/'lab'
    raw = gzip.decompress((lab/'decisions.jsonl.gz').read_bytes())
    result = json.loads((lab/'result.json').read_bytes())
    registration = json.loads((lab/'registration.json').read_bytes())
    def verify_id(r,key):
        body = {k:v for k,v in r.items() if k!=key}
        txt = json.dumps(body,sort_keys=True,ensure_ascii=False,separators=(',',':'))+'\n'
        assert hashlib.sha256(txt.encode()).hexdigest()==r[key]
    verify_id(result,'result_id')
    verify_id(registration,'registration_id')
    assert result['registration_id']==registration['registration_id']
    assert hashlib.sha256(raw).hexdigest()==result['decisions_sha']
    stream = pd.DataFrame([json.loads(line) for line in raw.splitlines()])
    decisions = read(src/'decisions.csv.gz')
    alerts = read(src/'alerts.csv.gz')
    events = read(src/'events.csv.gz')
    for k in VENUES:
        ref = decisions[(decisions.venue==k)&(decisions.variant=='archive')].set_index('t')
        v = stream[stream.venue==k]
        assert len(v)==90*D and v.t.is_unique and (v.registration_id==result['registration_id']).all()
        assert (v.t.to_numpy()==stamp('2026-09-17')+F*np.arange(90*D)).all()
        np.testing.assert_array_equal(v.side,ref.loc[v.t,'side'])
        np.testing.assert_array_equal(v.status=='ready',ref.loc[v.t,'ready'])
        select = lambda tab:tab[(tab.venue==k)&(tab.period=='main')]
        a,e = select(alerts),select(events)
        test = result['venues'][k]
        lab_a = pd.DataFrame(test['alerts'])
        np.testing.assert_array_equal(a.T_ms,lab_a.t+F)
        close(a.net_bp,lab_a.net_bp)
        close(a.net_bp,lab_a.funded_bp)
        close(a.correct,lab_a.delayed_right)
        close(a.from_signal,lab_a.right)
        times = pd.to_datetime(e.utc,utc=True).astype('int64')//10**6
        np.testing.assert_array_equal(times,[z['t']+F for z in test['events']])
        np.testing.assert_array_equal(e.i.notna(),[z['hit'] is not None for z in test['events']])


def run(src,dest):
    assert __debug__ and not dest.exists()
    check_lab(src)
    tables = [read(src/(name+'.csv.gz')) for name in ('days','decisions','alerts','events')]
    tables += [read(src/(name+'.csv')) for name in ('summary','stress','timing')]
    rows = []
    for k in VENUES:
        orig = tape(k)
        for p,lo,hi in segments(k,orig):
            for variant in (['archive','revised'] if p=='older' else ['archive']):
                b = orig if variant=='archive' else reconcile(orig,HERE/'revisions')
                d,z,a,e,s,t,r = [df[(df.venue==k)&(df.variant==variant)&(df.period==p)] for df in tables]
                idx = audit_days(k,b,d,lo,hi,z,r[r.group=='work'])
                np.testing.assert_array_equal(a.i,idx)
                check_ledger(b,lo,hi,a,e,s,t)
                rows.append(dict(venue=k,period=p,variant=variant,days=len(d),actions=len(z),sent=len(a),
                                 events=len(e),stress=len(t),lab_rows=len(d)*D if p=='main' else 0))
                print(k,p,variant,'OK',flush=True)
    pd.DataFrame(rows).to_csv(dest,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
