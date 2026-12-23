"""Independent features, fit equations, calibration, routing, outcomes and paired checks."""
from hashlib import sha256
from zipfile import ZipFile
from collections import defaultdict
from numpy.lib.stride_tricks import sliding_window_view
from freeze_breadth import HERE, WAVE, Path, sys, json, np, pd, GROUPS, D, H, STEP, read, market, check
sys.path.insert(0,str(HERE.parent/'payoff'))
from audit_payoff import labels, events, prices
from audit_timing import eq


def raw_files(cache):
    raw = defaultdict(list)
    for r in read(HERE/'sources.csv').itertuples():
        f = cache/r.url.split('/')[-1]
        assert sha256(f.read_bytes()).hexdigest()==r.verified_sha256
        assert Path(str(f)+'.CHECKSUM').read_text().split()==[r.verified_sha256,f.name]
        with ZipFile(f) as z, z.open(z.namelist()[0]) as src:
            chunk = np.loadtxt(src,delimiter=',',usecols=(0,4,5,9),comments='open_time')
        assert len(chunk)==r.rows and r.invalid==0
        assert (chunk[:,3]<=chunk[:,2]).all() and (chunk[:,3]>=0).all()
        raw[r.symbol].append(chunk)
    assert set(raw)=={'ETHUSDT','SOLUSDT','XRPUSDT'}
    return [np.vstack(rows) for rows in raw.values()]


def features(b,raw):
    p = b.close.to_numpy().copy()
    p[b.volume<=0] = np.nan
    n = len(p)
    sub = np.full((n,3,3),np.nan)
    for i,data in enumerate(raw):
        j = ((data[:,0]+STEP-b.t.iat[0])/STEP).astype(int)
        mask = (j>=0)&(j<n)
        np.testing.assert_array_equal(b.t.values[j[mask]],data[mask,0]+STEP)
        sub[j[mask],i] = data[mask,1:]
    arr = np.full((n,12),np.nan)
    ext = np.full_like(arr,np.nan)
    for i,w in enumerate([1,3,12,48]):
        last = p[w:]
        low = sliding_window_view(b.low.values,w)[1:].min(axis=1)
        high = sliding_window_view(b.high.values,w)[1:].max(axis=1)
        with np.errstate(divide='ignore',invalid='ignore'):
            ret = last/p[:-w]-1
            pos = np.where(high==low,.5,(last-low)/(high-low))
            arr[w:,3*i:3*i+3] = np.column_stack([ret,pos,(high-low)/last])
            if w==1:
                continue
            windows = sliding_window_view(sub,w+1,axis=0)
            gain = windows[:,:,0,-1]/windows[:,:,0,0]-1
            mid = np.sort(gain,axis=1)[:,1]
            qty = windows[:,:,1:,1:].sum(axis=-1)
            flow = qty[:,:,1]*2/qty[:,:,0]-1
        features = np.c_[np.sort(flow,axis=1)[:,1],mid,np.sign(gain).sum(1)/3,mid-ret]
        features[~(np.isfinite(windows).all((1,2,3))&np.isfinite(flow).all(1))] = np.nan
        ext[w:,4*(i-1):4*i] = features
    return arr,np.c_[arr,np.roll(ext,1,axis=0)],np.c_[arr,np.roll(ext,2,axis=0)]


def confirm_fit(x,model,train,ticks,b):
    c = np.array(model['center'])
    scale = np.array(model['scale'])
    z = x[train]
    eq(c,z.mean(axis=0))
    eq(scale,z.std(axis=0))
    z = np.clip((z-c)/scale,-5,5)
    start = ticks[5*train+7,0].astype(np.int64)
    end = np.rint(b.close.values[train+12]*10000).astype(np.int64)
    worst = 0.
    for i,s in enumerate([1,-1]):
        target = (end-start)*s*5000>7*start
        assert sum(target)==model['counts'][i]
        coef = np.array(model['coef'][i])
        errors = 1/(1+np.exp(-z@coef-model['bias'][i]))-target
        norm = np.abs(np.r_[errors@z+100*coef,sum(errors)]).max()/len(z)
        assert norm<1e-6,norm
        worst = max(worst,norm)
    return worst


def scores(x,ids,model):
    z = np.clip((x[ids]-model['center'])/model['scale'],-5,5)
    votes = [1/(1+np.exp(-(z@w+a))) for w,a in zip(model['coef'],model['bias'],strict=True)]
    return votes[0]-votes[1]


def routing(k,y,b,m,valid,inputs,raw,q):
    arrays = features(b,raw)
    warm = np.isfinite(inputs.values).all(axis=1)
    ready = warm & np.isfinite(arrays[1]).all(axis=1)
    hardest = 0
    state = defaultdict(set)
    last = defaultdict(lambda: -D)
    listed = {r.j:r for r in q.itertuples()}
    names = ['btc','breadth','stale']
    for d in range(275,len(b)//D,30):
        path = HERE/'predictions/models'/f'{k}-{y}-{d}.json'
        rec = json.loads(path.read_text())
        stop = d*D
        split = stop-60*D
        mask = np.arange(len(b))
        train = np.flatnonzero(ready[:-H]&valid&(mask[:-H]>=stop-275*D)&(mask[:-H]+H<split))
        cal = np.flatnonzero(ready & (mask>=split) & (mask+H<stop))
        assert [len(train),train[-1],len(cal),cal[-1]]==[rec['block'][field] for field in
                    ('n_train','last_train','n_cal','last_cal')]
        ix = np.flatnonzero(warm&(mask>=stop)&(mask<stop+30*D)&(mask+H<len(b)))
        for name,x in zip(names,arrays,strict=True):
            model = rec['models'][name if name!='stale' else 'breadth']
            if name!='stale':
                hardest=max(hardest,confirm_fit(x,model,train,m,b))
                v = np.sort(scores(x,cal,model))
                idx = .9995*(len(v)-1)
                low = int(idx)
                cuts = [r[low]+(idx-low)*(r[low+1]-r[low]) for r in (v,-v[::-1])]
                eq(cuts,model['threshold'])
            raw_score = scores(x,ix,model)
            if name=='btc':
                raw_score[~ready[ix]] = np.nan
            plus,minus = model['threshold']
            sign = np.where((raw_score>0)&(raw_score>=plus),1,
                   np.where((raw_score<0)&(-raw_score>=minus),-1,0))
            selected = [row for row in listed.values() if row.day==d]
            np.testing.assert_array_equal(ix[sign!=0],[r.j for r in selected if getattr(r,name+'_raw')])
            jj = np.searchsorted(ix,[row.j for row in selected])
            eq(raw_score[jj],[getattr(r,name+'_score') for r in selected])
            for row,side in zip(selected,sign[jj],strict=True):
                assert row.t==b.t.iat[row.j] and getattr(row,name+'_raw')==side
                assert row.hour==np.sign(b.close.iat[row.j]-b.close.iat[row.j-12])
                day = (row.t-1)//86400000
                status = 'none'
                if side:
                    if row.j<last[name]+12:
                        status = 'cooldown'
                    elif day in state[name]:
                        status = 'daily'
                    else:
                        last[name]=row.j
                        state[name].add(day)
                        status='boundary' if y in (2024,2025) and any(
                            edge-12<=row.j<edge for edge in (365*D,455*D)) else 'sent'
                assert status==getattr(row,name)
    return hardest


def verify(cache,out):
    check('ACTIONS','RESULTS')
    raw = raw_files(cache)
    calls = read(HERE/'predictions/actions.csv.gz')
    ledger = read(HERE/'results/ledger.csv.gz')
    w = read(WAVE/'results/waves.csv.gz')
    m = read(WAVE/'results/members.csv.gz')
    base = read(WAVE/'calls.csv.gz').query("old=='sent'")
    rows = []
    for k,y in GROUPS:
        def select(f):
            return f[(f.venue==k)&(f.year==y)].reset_index(drop=True)
        b,ticks,v,x = market(k,y)
        a,f,members,waves,old = map(select,[calls,ledger,m,w,base])
        eq(a.j[a.old!=0],old.j)
        eq(a.old[a.old!=0],old.dual)
        mask = (a.old!=0)|(a.btc=='sent')|(a.breadth=='sent')|(a.stale=='sent')
        pd.testing.assert_frame_equal(a[mask].reset_index(drop=True),f[a.columns])
        diff = routing(k,y,b,ticks,v,x,raw,a)
        prices(k,y,b,ticks,v,f)
        labels(b,ticks,v,x,members)
        events(f,waves,members)
        rows.append(dict(venue=k,year=y,candidates=len(a),priced=len(f),unknown=int(sum(~f.complete)),
                         windows=len(members),waves=len(waves),max_gradient=diff))
        print(rows[-1],flush=True)
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    verify(Path(sys.argv[1]),Path(sys.argv[2]))
