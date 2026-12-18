"""Audit delayed inputs, refit without future labels, and independently replay the ledgers."""
from model11 import (np,pd,Path,sys,read,datasets,variables,fold,D,F,N,BANDS,W09)
from verify10 import endpoints
import subprocess


def equiv(a,b):
    np.testing.assert_allclose(a,b,rtol=0,atol=2e-11,equal_nan=True)


def verify_forecasts(k,b,buy,p,f):
    i = p.index.to_numpy()
    np.testing.assert_array_equal(b[i,0]+F,p.t_ms)
    observed = (b[i+12,5]>0)&(b[i+2,5]>0)
    g = np.where(observed,(b[i+12,4]-b[i+2,1])*10000/b[i+2,1],np.nan)
    equiv(g,p.g)
    equiv(np.where(observed,abs(g)>=50-1e-8,np.nan),p.a)
    equiv(.5+.5*np.sign(g),p.d)
    x,m,_,_,_ = variables(k,b,buy)
    for last in (95*D+2,281*D+47,351*D+109):
        now = None if buy is None else buy[:last+1].copy()
        if now is not None:
            now[-1] = np.nan
        xx,mm,_,_,_ = variables(k,b[:last+1],now)
        for name in x:
            np.testing.assert_array_equal(mm[name],m[name][:last+1])
            for u,v in zip(xx[name],x[name]):
                equiv(u[5*D:],v[5*D:last+1])
    # Separate implementation of the quiet filter with moving views.
    views = np.lib.stride_tricks.sliding_window_view
    r = np.diff(np.log(b[:,4]))*1e4
    rv = np.r_[np.full(12,np.nan),np.sqrt(np.mean(views(r,12)**2,axis=1))]
    np.testing.assert_allclose(rv[i],p.rv,rtol=0,atol=2e-8)
    for idx in i[::97]:
        q = np.quantile(rv[idx-11-3*D:idx-11],.25)
        assert abs(q-p.at[idx,'q25'])<2e-8 and (rv[idx]<=q)==p.at[idx,'quiet']
    for log in f.itertuples():
        assert log.last_train_target<log.cal_start and log.last_cal_target<log.test_start
        day,name = log.day,log.model
        sel = p[(i>=day*D)&(i<(day+30)*D)]
        assert len(sel)==log.grid
        np.testing.assert_array_equal(m[name][sel.index],sel[name+'_pa'].notna())
        np.testing.assert_array_equal(m[name][sel.index],sel[name+'_pd'].notna())
        if day!=275:
            continue
        # Construct labels using prices through the final training candle only.
        t = log.cal_start
        train = np.full(len(b),np.nan)
        train[:t-12] = 1e4*(b[12:t,4]/b[2:t-10,1]-1)
        train[:t-12][(b[12:t,5]==0)|(b[2:t-10,5]==0)] = np.nan
        a = np.where(np.isfinite(train),abs(train)>=50-1e-8,np.nan)
        d = .5+.5*np.sign(train)
        redo,record = fold(name,x[name],m[name],a,d,day)
        equiv(record['cut'],log.cut)
        for col in ('pa','pd'):
            equiv(redo[col],sel[name+'_'+col])
    return len(f[f.day==275])


def verify_pair(p,r):
    f = p[(p.index<N)&p.quiet&p.a.notna()&p.Shape_pa.notna()]
    delta = ((f.Vol_pa-f.Shape_pa)*(f.Vol_pa+f.Shape_pa-2*f.a)).to_numpy()
    assert r.n==len(f)
    equiv(delta.mean(),r.gain)
    idx = f.index.to_numpy()//D-95
    rng = np.random.default_rng(191111)
    days = rng.integers(270,size=(10000,39))
    draw = ((days[:,:,None]+np.arange(7))%270).reshape(10000,-1)[:,:270]
    totals = np.bincount(idx,weights=delta,minlength=270)[draw].sum(1)
    ns = np.bincount(idx,minlength=270)[draw].sum(1)
    equiv(np.percentile(totals/ns,[.625,99.375]),[r.low,r.high])


def verify_policy(b,events,lo,hi,name,p,f,dec,a,e):
    first,*other = name.split('_')
    second = other[0] if other else first
    cuts = f[f.model==first].set_index('day').cut.to_dict()
    window = p.loc[lo:hi-13]
    ids = window.index.to_numpy()
    np.testing.assert_array_equal(dec.i,ids)
    cut = np.array([cuts[95+30*((i//D-95)//30)] for i in ids])
    raw = (window[first+'_pa']>=cut)&(window[first+'_pd']!=.5)
    sent = {}
    next_i = lo
    for i in ids[raw]:
        if i>=next_i:
            next_i = i+7
            sign = np.sign(window.at[i,second+'_pd']-.5)
            if sign:
                sent[i] = int(sign)
    np.testing.assert_array_equal(dec[name],[sent.get(i,0) for i in ids])
    assert dict(zip(a.i,a.side))==sent and len(a)==len(sent)
    j,s = a.i.to_numpy(int),a.side.to_numpy(int)
    entry,exit_price = b[j+2,1],b[j+12,4]
    equiv(a.entry,entry)
    equiv(a.finish,exit_price)
    np.testing.assert_array_equal(a.correct,s*(exit_price-entry)>0)
    np.testing.assert_array_equal(a.from_signal,s*(exit_price-b[j,4])>0)
    # Signed price change minus execution slippage and fees on both filled amounts.
    fee = 5*(entry*(1+s*.0002)+exit_price*(1-s*.0002))
    pnl = (s*10000*(exit_price-entry)-2*(entry+exit_price)-fee)/entry
    equiv(pnl,a.net_bp)
    assert len(e)==len(events)
    hit = {}
    for row,(end,side,first,choices) in zip(e.itertuples(),events):
        assert (end,side,first,len(choices))==(row.e,row.side,row.first,row.slots)
        valid = [j for j in choices if j<hi-12 and sent.get(j)==side and j not in hit]
        if valid:
            ix = min(valid)
            assert ix==row.i and ((first-ix)*300-15>=600)==row.early
            hit[ix] = end
        else:
            assert pd.isna(row.i)
    assert hit==dict(zip(a.i[a.hit],a.e[a.hit]))
    for tab,idx in [(e,e.e),(a,a.i)]:
        if len(tab):
            utc = pd.to_datetime(tab.utc,utc=True).astype('int64')//10**6
            np.testing.assert_array_equal(utc,b[idx.to_numpy(int),0]+F)


def run(src,dest):
    assert __debug__ and not dest.exists()
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'],cwd=W09,check=True)
    get = lambda n:read(src/(n+'.csv.gz'))
    tables = [get(name) for name in ['predictions','decisions','alerts','events']]
    tables += [read(src/'folds.csv'),read(src/'paired.csv')]
    rows = []
    for k,year,b,buy in datasets():
        p,d,a,e,f,t = [x[(x.venue==k)&(x.year==year)] for x in tables]
        p = p.set_index('i')
        assert p.index.is_unique and p.index.is_monotonic_increasing
        refit = verify_forecasts(k,b,buy,p,f)
        r = t.query("period=='full' & model=='Shape' & ref=='Vol' & target=='a' & group=='quiet'")
        assert len(r)==1
        verify_pair(p,r.iloc[0])
        for period,(start,end) in BANDS.items():
            lo,hi = start*D,end*D
            if hi>len(b):
                continue
            dec = d[d.period==period]
            events = [(i,s,t,[u for u in window if u<hi-12]) for i,s,t,window in endpoints(b,hi)
                      if i>=lo+12]
            for name in dec.columns[4:]:
                if dec[name].isna().all():
                    continue
                sub = lambda tab:tab[(tab.period==period)&(tab.method==name)]
                verify_policy(b,events,lo,hi,name,p,f,dec,sub(a),sub(e))
        row = dict(venue=k,year=year,folds=len(f),refit_models=refit,forecast_rows=len(p),
                   decision_rows=len(d),alerts=len(a),events=len(e),quiet_n=r.iloc[0].n)
        print(row,flush=True)
        rows.append(row)
    pd.DataFrame(rows).to_csv(dest,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
