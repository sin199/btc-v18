"""Independent checks for all W13 executions and the four primary confidence intervals."""
import gzip
import hashlib
import json
from source13 import (np,pd,read,sys,Path,D,F,DAY,HERE,W10,W12,flows,inputs,periods,
                      VENUES,NY,stamp,flow_sha)
from models.absorb.model import predict
sys.path.insert(0,str(W10))
from verify10 import endpoints


def close(a,b):
    np.testing.assert_allclose(a,b,atol=1e-8,rtol=0,equal_nan=True)


def check_lab(src):
    folder = HERE/'lab'
    raw = gzip.decompress((folder/'decisions.jsonl.gz').read_bytes())
    r = json.loads((folder/'registration.json').read_text())
    v = json.loads((folder/'result.json').read_text())
    for record,key in [(r,'registration_id'),(v,'result_id')]:
        content = {k:item for k,item in record.items() if k!=key}
        msg = json.dumps(content,sort_keys=True,separators=(',',':'),ensure_ascii=False)+'\n'
        assert record[key]==hashlib.sha256(msg.encode()).hexdigest()
    assert hashlib.sha256(raw).hexdigest()==v['decisions_sha']
    assert r['registration_id']==v['registration_id'] and r['spec']['mode']=='historical'
    ds = pd.DataFrame([json.loads(line) for line in raw.splitlines()])
    assert (ds.registration_id==r['registration_id']).all()
    z = read(src/'decisions.csv.gz')
    a = read(src/'alerts.csv.gz')
    e = read(src/'events.csv.gz')
    for k in VENUES:
        h = ds[ds.venue==k]
        ref = z[(z.venue==k)&(z.period=='recent')].set_index('t').loc[h.t]
        np.testing.assert_array_equal(h.t,stamp('2026-09-17')+np.arange(90*D)*F)
        np.testing.assert_array_equal(h.side,ref.Absorb)
        np.testing.assert_array_equal(h.status=='ready',ref.ready)
        part = lambda df:df[(df.venue==k)&(df.period=='lab90')&(df.method=='Absorb')]
        aa,ee = part(a),part(e)
        lab = v['venues'][k]
        al = pd.DataFrame(lab['alerts'])
        close(aa.T_ms,al.t+F)
        for key,col in [('net_bp','net_bp'),('correct','delayed_right'),('from_signal','right'),
                        ('entry','entry'),('finish','finish'),('funded_bp','funded_bp')]:
            close(aa[key],al[col])
        np.testing.assert_array_equal(pd.to_datetime(ee.utc,utc=True).astype('int64')//10**6,
                                      [ev['t']+F for ev in lab['events']])
        np.testing.assert_array_equal(ee.i.notna(),[ev['hit'] is not None for ev in lab['events']])


def check_signal(k,b,buy,lo,hi,lag,d,dense):
    # Independently generate the weekday clock using local calendar dates.
    first = pd.Timestamp(int(b[lo,0]),unit='ms').date()
    dates = pd.date_range(first,periods=(hi-lo)//D)
    days = dates[dates.weekday<5]
    expected = sorted(int(t.tz_localize(NY).timestamp()*1000)
                      for h in [9,10] for t in days+pd.Timedelta(hours=h,minutes=15))
    assert expected==list(d.T_ms)
    actions = np.zeros(hi-lo,dtype=int)
    for r in d.itertuples():
        i = r.i
        assert b[i,0]+F==r.T_ms and r.cut_ms==r.T_ms-lag*F
        window = range(i-lag-12,i-lag+1)
        first,last = min(window),max(window)
        cvd = sum(buy[j] for j in window if j!=first)*2-sum(b[j,5] for j in window if j!=first)
        close(cvd,r.cvd_btc)
        ret = 10000*(b[last,4]/b[first,4]-1)
        close(ret,r.ret_bp)
        ready = np.isfinite(cvd) and np.all(b[first:i+1,5]>0)
        assert r.ready==ready
        price = int(np.sign(ret)) if ready and abs(ret)>=14-1e-8 else 0
        action = price if abs(cvd)>1e-8 and price*cvd<0 else 0
        agree = price if abs(cvd)>1e-8 and price*cvd>0 else 0
        assert (price,action,agree,-action)==(r.Price,r.Absorb,r.Agree,r.Flip)
        if pd.notna(r.oi_ms):
            assert r.oi_ms<=r.T_ms<r.oi_ms+48*F
        if lag!=1:
            continue
        history = [dict(t=int(b[j,0]),v=float(b[j,5]),c=float(b[j,4]),
                        buy=float(buy[j]) if np.isfinite(buy[j]) else None) for j in range(i-13,i+1)]
        req = dict(t=history[-1]['t'],close_ms=r.T_ms,asof_ms=r.T_ms,venue=k,history={k:history})
        answer = predict(req)
        assert answer['side']==action and (answer['status']=='ready')==ready
        # Neither the final bar's price nor the taker split at T may affect direction.
        history[-1].update(buy=None,c=1.)
        assert predict(req)==answer
        history[-2]['buy'] = None
        assert predict(req)['status']=='missing'
        actions[i-lo] = action
    if lag==1 and len(dense):
        np.testing.assert_array_equal(dense.t,b[lo:hi,0])
        np.testing.assert_array_equal(dense.Absorb,actions)


def check_ledger(b,expected,d,a,e,stress,method):
    choices = {r.i:getattr(r,method) for r in d.itertuples() if getattr(r,method)}
    assert choices==dict(zip(a.i,a.side))
    assert len(e)==len(expected)
    used = {}
    for row,(end,sign,first,slots) in zip(e.itertuples(),expected):
        assert (end,sign,first,len(slots))==(row.e,row.side,row.first,row.slots)
        j = next((j for j in slots if j not in used and choices.get(j)==sign),None)
        if j is None:
            assert pd.isna(row.i)
        else:
            assert j==row.i and (first-j>=3)==row.early
            used[j] = end
    assert used==dict(zip(a.i[a.hit],a.e[a.hit]))
    for side in [0,1,-1]:
        z = a if side==0 else a[a.side==side]
        j,s = z.i.to_numpy(int),z.side.to_numpy(int)
        for r in stress[stress.side==side].itertuples():
            i = j+1+r.delay//5
            x,y = b[i,1],b[j+12,4]
            ok = (b[i,5]>0)&(b[j+12,5]>0)
            assert r.priced==sum(ok)
            drag = r.slip*(x+y)+r.fee*((x+y)+s*r.slip*(x-y)/1e4)
            pnl = (s*10000*(y-x)-drag)/x
            if ok.any():
                close(r.net_bp,pnl[ok].mean())
            if (r.delay,r.fee,r.slip)==(5,5,2):
                close(z.net_bp,np.where(ok,pnl,np.nan))
                close(z.correct,np.where(ok,s*(y-x)>0,np.nan))


def check_paired(a,d,lo,hi,r):
    # Independent resampling by calendar index. Build each stratum from rows, not cached means.
    n = (hi-lo)//D
    xt = np.zeros((n,8,4))
    keep = set(d.i[d.Absorb!=0])
    for x in a.itertuples():
        if not x.priced:
            continue
        j = (x.i-lo)//D
        g = (x.hour-9)*4+int(x.side==1)*2+int(abs(x.ret_bp)>=50-1e-8)
        xt[j,g,:2] += (1,x.net_bp)
        if x.i in keep:
            xt[j,g,2:] += (1,x.net_bp)
    def score(v):
        count,price,sent,net = np.moveaxis(v,-1,0)
        ref = (price/np.maximum(1,count)*sent).sum(axis=-1)
        amount = sent.sum(axis=-1)
        total = net.sum(axis=-1)
        return np.stack([total/amount,(total-ref)/amount],axis=-1)
    close(score(xt.sum(0)),[r.net_bp,r.gain_bp])
    if n==365:
        rng = np.random.default_rng(191313)
        draws = []
        for _ in range(100):
            starts = rng.integers(365,size=(100,53,1))
            days = ((starts+np.arange(7))%365).reshape(100,-1)[:,:365]
            draws.append(score(xt[days].sum(1)))
        ci = np.percentile(np.concatenate(draws),[.625,99.375],axis=0)
        close(ci,[[r.net_low,r.gain_low],[r.net_high,r.gain_high]])


def run(src,dest):
    assert __debug__ and not dest.exists()
    check_lab(src)
    tables = [read(src/(name+'.csv.gz')) for name in ['slots','decisions','alerts','events']]
    tables += [read(src/(name+'.csv')) for name in ['stress','tests']]
    records = []
    flow = flows()
    for k in VENUES:
        assert flow_sha(flow[k])==read(src/'sources.csv').set_index('venue').at[k,'sha256']
        b,buy = inputs(k,flow[k])
        for p,lo,hi in periods(k,b):
            events = [(i,s,f,[u for u in slots if u<hi-12]) for i,s,f,slots in endpoints(b,hi) if i>=lo+12]
            for lag in ([1] if p=='lab90' else [1,2]):
                d,z,a,e,t,r = [x[(x.venue==k)&(x.period==p)&(x.lag_min==lag*5)] for x in tables]
                check_signal(k,b,buy,lo,hi,lag,d,z)
                for name in ['Price','Absorb','Agree','Flip']:
                    sub = lambda x:x[x.method==name]
                    check_ledger(b,events,d,sub(a),sub(e),sub(t),name)
                check_paired(a[a.method=='Price'],d,lo,hi,r.iloc[0])
                records.append(dict(venue=k,period=p,lag_min=lag*5,slots=len(d),decisions=len(z),
                                    alerts=len(a),events=len(e),cost_tests=len(t),lab_rows=hi-lo if p=='lab90' else 0))
                print(k,p,lag,'checked',flush=True)
    pd.DataFrame(records).to_csv(dest,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
