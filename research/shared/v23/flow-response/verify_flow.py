"""Re-read raw spot, independently index the features and audit frozen fits, actions and labels."""
from importlib.util import spec_from_file_location, module_from_spec
from zipfile import ZipFile
from io import BytesIO
from forecast_response import (
    HERE, REV, D, STEP, RULES, CASES, Path, get_market, sys, np, pd, json, sha256,
    read, verify, ProcessPoolExecutor, get_context,
)

spec = spec_from_file_location('reversal_audit', REV/'audit.py')
prior = module_from_spec(spec)
spec.loader.exec_module(prior)
eq = prior.eq


def spot_archives(cache):
    parts = []
    for row in read(HERE/'spot.csv').itertuples():
        file = cache/row.url.split('/')[-1]
        assert sha256(file.read_bytes()).hexdigest() == row.official_sha256
        assert Path(str(file)+'.CHECKSUM').read_text().split() == [row.official_sha256,file.name]
        with ZipFile(file) as archive:
            buf = archive.read(file.stem+'.csv')
        data = np.loadtxt(BytesIO(buf), delimiter=',', usecols=(0,1,2,3,4,5,6,9),
                          skiprows=int(not buf[:1].isdigit()))
        t,o,h,l,c,v,end,buy = data.T
        date = file.stem[11:]
        start = pd.Timestamp(date,tz='UTC')
        mult = 1000 if start.year >= 2025 else 1
        size = D*(start.days_in_month if len(date)==7 else 1)
        grid = start.value//10**6 + STEP*np.arange(size)
        assert len(t)==row.rows and size-len(t)==row.missing
        assert (np.diff(t)>0).all() and np.isin(t,grid*mult).all()
        assert ((l>0)&(l<=np.minimum(o,c))&(np.maximum(o,c)<=h)).all()
        bad = end-t != STEP*mult-1
        assert sum(bad)==row.bad_close
        bad |= (v<=0)|(buy<0)|(buy>v)
        assert sum(bad)==row.invalid
        index = t.astype('int64')//mult+STEP
        parts.append(pd.DataFrame(np.c_[o,h,l,c,v,buy][~bad],index=index[~bad],
                                  columns=['open','high','low','close','volume','buy']))
    return pd.concat(parts,verify_integrity=True)


def matrix(local,core,side,data,lag):
    j = np.flatnonzero(side)
    s = side[j]
    advances,pressure,extra = [],[],[]
    giveback = np.maximum(0,s*(local[j]/local[j-lag]-1))
    for market in ['spot','perp']:
        f = data[market]
        for ages in [np.arange(3),np.arange(3,12)]:
            t = j[:,None]-lag-ages
            width = f.high.values[t].max(1)-f.low.values[t].min(1)
            change = f.close.values[t[:,0]]-f.open.values[t[:,-1]]
            advances.append(-s*np.divide(change,width,out=np.zeros_like(width),where=width!=0))
            buy = f.buy.values[t].sum(1)
            volume = f.volume.values[t].sum(1)
            pressure.append(-s*(2*buy-volume)/volume)
        a,z = advances[-2:]
        p,q = pressure[-2:]
        extra.extend([np.maximum(p,0)*(1-a),np.maximum(0,p-q)*np.maximum(0,z-a),np.maximum(p,0)*giveback])
    extra.append(np.maximum(0,np.minimum(pressure[0],pressure[2]))*(2-advances[0]-advances[2])/2)
    out = np.full((len(side),26),np.nan)
    out[j] = np.column_stack([core[j],*advances,*pressure,*extra])
    return out


def probability(h,x):
    if 'const' in h:
        return np.full(len(x),h['const'])
    z = np.clip((x-h['center'])/h['scale'],-5,5)
    return 1/(1+np.exp(-(z@h['coef']+h['bias'])))


def gradient(h,a,y):
    sd = a.std(0)
    eq(a.mean(0),h['center'])
    eq(np.where(sd==0,1,sd),h['scale'])
    if 'const' in h:
        assert y.min()==y.max() and h['const']==(sum(y)+1)/(len(y)+2)
        return 0.
    z = np.clip((a-h['center'])/h['scale'],-5,5)
    residual = probability(h,a)-y
    error = np.max(np.abs(np.r_[residual@z+100*np.array(h['coef']),residual.sum()]))/len(y)
    assert error<1e-6, error
    return error


def quantile(p):
    return np.interp(.995*(len(p)-1),np.arange(len(p)),np.sort(p))


def check_case(case):
    k,y = case
    def group(path):
        df = read(path)
        return df[(df.venue==k)&(df.year==y)].reset_index(drop=True)
    b,m,v,x,ext = get_market(k,y,SPOT)
    core,s = prior.design(b,x)
    a,late = [matrix(b.close.values,core,s,ext,z) for z in [1,2]]
    valid = np.isfinite(a).all(1)&np.isfinite(late).all(1)
    close = np.rint(b.close.values*10000)
    low,high = (np.rint(b[key].values*10000) for key in ['low','high'])
    pool = group(HERE/'predictions/pool.csv.gz')
    calls = group(HERE/'predictions/calls.csv.gz')
    log = group(HERE/'predictions/blocks.csv')
    errors = [0.]
    for row in log.itertuples():
        d,r = row.day,row.side
        h = json.loads((HERE/'predictions/models'/f'{k}-{y}-{d}.json').read_text())[str(r)]
        start,split,stop = (d-275)*D,(d-60)*D,d*D
        all_j = np.flatnonzero(s==r)
        j = all_j[valid[all_j]]
        tr = j[(j>=start)&(j<split-12)]
        tr = tr[v[tr]]
        cal = j[(j>=split)&(j<stop-12)]
        eligible = all_j[(all_j>=stop)&(all_j<stop+30*D)&(all_j<len(s)-12)]
        test = eligible[valid[eligible]]
        assert row.all_candidates==len(eligible) and row.eligible==len(test)
        q = pool[(pool.day==d)&(pool.side==r)]
        eq(test,q.j)
        eq(b.t.values[test],q.t)
        span = test[:,None]-[0,1,2]
        width = high[span].max(1)-low[span].min(1)
        eq(width*10000>=15*close[test],q.wide15)
        movement = abs(close[test-3]-close[test-12])*10000
        eq(np.sum(movement[:,None]>=close[test-12,None]*[50,100],1),q.size45)
        eq((a[test,15]>0)&(a[test,17]>0)&(a[test,11]<=0)&(a[test,13]<=0),q.stall)
        assert row.n==h['n']==len(tr) and row.cal==h['cal']==len(cal)
        assert row.active==h['active']==(len(tr)>=100 and len(cal)>=50)
        target = r*(close[tr+12]-m[tr*5+7,0])>0
        assert h['right']==target.sum()
        assert h['digest']==sha256(np.column_stack([tr,target]).astype('<i4').tobytes()).hexdigest()
        sub = calls[(calls.day==d)&(calls.side==r)]
        if not row.active:
            assert sub.empty
            continue
        cuts = [quantile(a[cal,0])]
        eq(cuts[0],h['hour'])
        scores = [a[test,0]]
        for name,n in [('price',15),('raw',19),('response',26)]:
            g = h[name]
            errors.append(gradient(g,a[tr,:n],target))
            cuts.append(quantile(probability(g,a[cal,:n])))
            eq(cuts[-1],g['cut'])
            scores.append(probability(g,a[test,:n]))
        scores.append(probability(h['response'],late[test]))
        scores = np.column_stack(scores)
        gates = scores>=[*cuts,cuts[-1]]
        keep = gates.any(1)
        eq(test[keep],sub.j)
        eq(scores[keep],sub[[name+'_score' for name in RULES]])
        eq(gates[keep],sub[[name+'_raw' for name in RULES]])
        eq(gates.sum(0),[getattr(row,name) for name in RULES])
    assert len(pool)==log.eligible.sum() and pool.t.is_monotonic_increasing and pool.t.is_unique
    pd.testing.assert_frame_equal(pool[pool.t.isin(calls.t)].reset_index(drop=True),calls[pool.columns])
    for name in RULES:
        last = -86400000
        for row in calls.itertuples():
            flag = 'none'
            if getattr(row,name+'_raw'):
                if row.t-last<3600000:
                    flag = 'cooldown'
                elif (row.t-1)//86400000==(last-1)//86400000:
                    flag = 'daily'
                else:
                    last = row.t
                    masked = y in (2024,2025) and any(edge*D-12<=row.j<edge*D for edge in [365,455])
                    flag = 'boundary' if masked else 'sent'
            assert flag==getattr(row,name)
    grades = read(HERE/'results/pool_grade.csv.gz')
    p = grades[(grades.venue==k)&grades.t.isin(pool.t)]
    j = pool.j.values
    eq(p.t,pool.t)
    eq(p.complete,v[j])
    eq(p.correct89,v[j]&(pool.side.values*(close[j+12]-m[j*5+7,0])>0))
    f = group(HERE/'results/ledger.csv.gz')
    sent = calls[calls[RULES].eq('sent').any(axis=1)].reset_index(drop=True)
    pd.testing.assert_frame_equal(sent,f[calls.columns])
    w = group(REV/'results/early_windows.csv.gz' if y<2022 else prior.WAVE/'results/members.csv.gz')
    prior.labels(b,m,v,x,w)
    prior.verify_ledger(k,y,m,b,v,f,w)
    print(k,y,len(f),len(w),max(errors),flush=True)
    return dict(venue=k,year=y,blocks=len(log)//2,fits=len(errors)-1,pool=len(p),incomplete=int(sum(~p.complete)),
                alerts=len(f),unpriced=int(sum(~f.complete)),members=len(w),max_gradient=max(errors))


if __name__=='__main__':
    verify('ACTIONS','RESULTS')
    SPOT = spot_archives(Path(sys.argv[1]))
    with ProcessPoolExecutor(2,mp_context=get_context('fork')) as pool:
        pd.DataFrame(list(pool.map(check_case,CASES))).to_csv(Path(sys.argv[2]),index=False)
