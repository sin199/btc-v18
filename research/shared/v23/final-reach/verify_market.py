"""Second path. Share pinned data readers only, never the new fitting, selection or grading code."""
import csv,gzip,json
from hashlib import sha256
from io import StringIO
from zipfile import ZipFile
from concurrent.futures import ProcessPoolExecutor
from reach_data import (read,market,flow_data,check,EXTRA,CASES,HERE,TAIL,LEVEL,old,
                        np,pd,Path,sys)
from audit_paths import prior,eq,independent_clock,verify_inputs


def check_extra(k,b,m,qty):
    prices = {}
    rates = {}
    for folder in EXTRA:
        src = read(folder/'data/sources.csv')
        ref = read(folder/'data/funding.csv')
        ref = ref[ref.venue==k].set_index('stamp')
        for f in src[src.venue==k].itertuples():
            file = folder/'data/raw'/f.file
            if file.suffix=='.zip':
                assert sha256(file.read_bytes()).hexdigest()==f.sha256==f.official
                with ZipFile(file) as z:
                    rows = list(csv.reader(StringIO(z.read(z.namelist()[0]).decode())))[1:]
            else:
                body = gzip.decompress(file.read_bytes())
                assert sha256(body).hexdigest()==f.sha256
                obj = json.loads(body)
                rows = obj if k=='bn' else obj['data']
            for r in rows:
                if f.kind=='funding':
                    stamp = round(int(r['fundingTime'])/28800000)*28800000
                    if stamp not in ref.index:
                        continue
                    rate = float(r['fundingRate' if k=='bn' else 'realizedRate'])
                    mark = float(r['markPrice']) if k=='bn' else b.close[b.t==stamp].item()
                    eq([rate,int(r['fundingTime'])],ref.loc[stamp,['rate','time_ms']].to_numpy(dtype=float))
                    if k=='bn':
                        eq(mark,ref.loc[stamp,'mark'])
                    if stamp in rates:
                        eq(rates[stamp],rate*mark)
                    rates[stamp] = rate*mark
                    continue
                t = int(r[0])
                if not 1797379200000<=t<1797984000000:
                    continue
                assert k=='bn' or r[8]=='1'
                prices[(t,int(f.kind[0]))] = [*[round(10000*float(p)) for p in r[1:5]],
                                              float(r[5 if k=='bn' else 6]),float(r[9]) if k=='bn' else 0]
    assert len(rates)==22 and len(prices)==12096
    one,five = [np.array([prices[t,n] for t in range(1797379200000,1797984000000,n*60000)])
                for n in [1,5]]
    eq(one[:,:4],m[-10080:])
    eq(five[:,:4],np.rint(1e4*b[['open','high','low','close']].values[-2016:]))
    eq(five[:,4],b.volume.values[-2016:])
    eq(five[:,4:],one[:,4:].reshape(-1,5,2).sum(1))
    if k=='bn':
        eq(five[:,4:],qty[-2016:])
    return rates


def verify_features(a,b,qty):
    c = np.rint(10000*b.close.values)
    h,l = np.rint(10000*b[['high','low']].values.T)
    computed = []
    for r in a.itertuples():
        j = r.j
        stop = j+1
        levels = (h if r.u==1 else -l)[stop-288:stop].reshape(24,12).max(1)
        initial = c[j-288:j:12]
        excursion = (levels-initial*r.u).clip(min=0)*10000/initial
        gap = 10000*abs(r.level-c[j])/c[j]
        info = [np.count_nonzero(excursion>=gap)/24,np.log(1+gap/(1+np.median(excursion))),np.log(1+gap)]
        for right in (j,j-1):
            def signed(part):
                total,buy = part.sum(0)
                return (buy-(total-buy))*r.u/total
            recent = signed(qty[right-3:right])
            info.extend([recent,recent-signed(qty[right-12:right-3])])
        computed.append(info)
    eq(a['fraction scaled loggap flow change lag_flow lag_change'.split()].values,computed)
    eq(a.ready,np.isfinite(computed).all(1))


def state(m,r,off):
    start = (r.j+1)*5
    x = m[start:start+60].astype('int64')
    p = int(x[off,0])
    move = (int(x[-1,3])-p)*r.u
    touched = next((i for i,bar in enumerate(x) if
                    (bar[1]>=r.level if r.u==1 else bar[2]<=r.level)),60)
    if touched<off:
        code = 0
    elif touched==60:
        code = 1
    elif 2000*move>=3*p and all((x[i,3]-r.level)*r.u>0 for i in (54,59)):
        code = 2
    else:
        code = 3
    return code,int(np.sign(move)),touched==60 and 2000*move<=-3*p


def verify_prices(k,y,b,m,v,x,f,w,rates):
    prior.labels(b,m,v,x,w)
    wave = {j:stamp for stamp,group in prior.partition(w,30).items() for j in group}
    available = {}
    for a in w.itertuples():
        assert wave[a.j]==a.wave
        for d,off in [(15,1),(89,2)]:
            ok = (abs(a.wave)-a.t>=(10+off)*60000 and getattr(a,'second'+str(d))==a.side)
            assert ok==getattr(a,'valid'+str(d))
            if ok and a.ready:
                available[a.j,d] = a.side
    closes = dict(zip(b.t,np.rint(b.close*1e4)))
    for a in f.itertuples():
        assert a.complete==v[a.j] and wave.get(a.j,0)==a.wave
        for d,off in [(15,1),(89,2)]:
            def at(key):
                return getattr(a,key+str(d))
            if not a.complete:
                assert at('code')==-1 and not at('reversal') and np.isnan(at('longGross'))
                continue
            code,_,reversal = state(m,a,off)
            assert at('code')==code and at('reversal')==reversal
            t = a.t+off*60000
            p = int(m[(t-b.t.iat[0]+300000)//60000,0])
            marks = [closes[a.t+i*60000] for i in (30,45,60)]
            end = marks[-1]
            assert a.exit==end and at('entry')==p
            fund = sum(value for stamp,value in rates.items() if t<stamp<=a.t+3600000)
            pos = 1 if min(marks)>p else -1 if max(marks)<p else 0
            eq([at(tag) for tag in ['longGross','longFund','units','earlySide','heldSide']],
               [1e4*(end/p-1),1e8*fund/p,(end+p)/p,available.get((a.j,d),0),pos])


def case(pair):
    k,y = pair
    def group(path):
        g = read(path)
        return g[(g.venue==k)&(g.year==y)].reset_index(drop=True)
    b,m,v,x = market(k,y)
    qty = flow_data(y,b)
    fit = y in (2022,2023)
    a = group(HERE/'locked'/('fit.csv.gz' if fit else 'calls.csv.gz'))
    n = len(a)
    if fit:
        cal = group(HERE/'locked/cal.csv.gz')
        assert y==2023 or cal.empty
        assert y!=2023 or ((a.j+12<455*288).all() and (cal.j>=455*288).all())
        eq(a[['code','sign','reversal']].values.astype(float),[state(m,r,2) for r in a.itertuples()])
        a = pd.concat([a,cal],ignore_index=True).sort_values(['a','j'])
        eq(a.weight,1/a.groupby('t').t.transform('size'))
        q = group(LEVEL/'locked/training.csv.gz')
    else:
        q = a if y==TAIL else group(LEVEL/'locked/calls.csv.gz')
    for clock in (['fit'] if fit else ['0h'] if y==TAIL else ['0h','12h']):
        expected = independent_clock(b,x,v,y,clock)
        if y==2023:
            expected = expected[(expected[:,1]+12<455*288)|(expected[:,1]>=455*288)]
        eq(a.loc[a.clock==clock,['a','j','u','level','shape']].values,expected)
    if y!=TAIL:
        if y==2023:
            q = q[(q.j+12<455*288)|(q.j>=455*288)].sort_values(['a','j'])
        cols = 't density r5 r60 r240 location rv share efficiency'.split()
        eq(q[cols].values,a[cols].values)
    else:
        j,u,line = a.j.values,a.u.values,a.level.values
        hi,lo,c = np.rint(1e4*b[['high','low','close']].values.T)
        q = a.assign(gap=1e4*abs(c[j]-line)/line,previous=1e4*abs(c[a.a-1]-line)/line,
                     width=[1e4*(max(hi[i-288:i])-min(lo[i-288:i]))/z for i,z in zip(a.a,line)],
                     age=[i-1-np.where((hi if s==1 else lo)[:i]==z)[0][-1] for i,s,z in zip(a.a,u,line)])
    verify_inputs(q,b,m,False)
    verify_features(a,b,qty)
    waves = missing = 0
    if not fit:
        rates = check_extra(k,b,m,qty) if y==TAIL else prior.cash(k,y,b)
        w = group(HERE/'round1/extra_waves.csv.gz' if y==TAIL else old.WAVE/'results/members.csv.gz')
        f = group(HERE/'round1/ledger.csv.gz')
        pd.testing.assert_frame_equal(f[a.columns],a,check_exact=False,rtol=0,atol=1.e-13)
        verify_prices(k,y,b,m,v,x,f,w,rates)
        waves,missing = len(w),sum(~f.complete)
    row = dict(venue=k,year=y,fit=n if fit else 0,cal=len(a)-n,calls=0 if fit else n,
               times=a.t.nunique(),minutes=len(m),wave_members=waves,missing=missing)
    print(row,flush=True)
    return row


if __name__=='__main__':
    check('FORECAST','STRICT','ROUND1','ROUND2')
    with ProcessPoolExecutor(2) as pool:
        rows = list(pool.map(case,CASES))
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    pd.DataFrame(rows).to_csv(out/'markets.csv',index=False)
