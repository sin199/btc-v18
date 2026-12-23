"""Independent chronological tests for setup times, input offsets and outcomes."""
from pathlib import Path
import sys,json
from concurrent.futures import ProcessPoolExecutor
from scipy.special import expit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT.parent/'first-leg'))
from leg import read,market,np,pd,verify
PRICE = 'r5 r15 r60 beyond inside width prior location share minute'.split()
EXTRA = [key+'_'+part for key in ('oi','ratio') for part in ('r15','r60','accel','level')]


def eq(a,b):
    np.testing.assert_allclose(a,b,rtol=0,atol=1e-9,equal_nan=True)


def extract(b,m,v,metrics):
    h,l,c = np.rint(1e4*b[['high','low','close']].fillna(0).values.T).astype(np.int64)
    js = []
    next_allowed = 79200
    for j in range(79200,len(b)-12):
        if j<next_allowed or not v[j-13] or not v[j-12] or c[j-13]<=0:
            continue
        high,low = max(h[j-12:j]),min(l[j-12:j])
        if not low<c[j]<high:
            continue
        if h[j]>high and l[j]>=low:
            direction,edge,point = -1,high,h[j]
        elif l[j]<low and h[j]<=high:
            direction,edge,point = 1,low,l[j]
        else:
            continue
        if 10000*direction*(c[j-13]-point)<20*c[j-13]:
            continue
        next_allowed = j+6
        leg = m[j*5:j*5+5]
        col = 1 if direction<0 else 2
        js.append([j,b.t.iat[j],direction,edge,
                   *[direction*(1-c[j]/c[j-w])*10000 for w in (1,3,12)],
                   *[z*10000/c[j-1] for z in (abs(point-edge),abs(c[j]-edge),h[j]-l[j],high-low)],
                   direction*(2*(c[j]-l[j])/(h[j]-l[j])-1),
                   b.volume.iat[j]/sum(b.volume.values[j-11:j+1]),
                   np.flatnonzero(leg[:,col]==point)[-1]+1])
    q = pd.DataFrame(js,columns=['j','t','side','edge',*PRICE])
    for lag,prefix in [(1,''),(2,'lag_')]:
        idx = q.t.values-lag*300000
        for key in ('oi','ratio'):
            seq = np.vstack([metrics[key].reindex(idx-i*300000).values for i in range(12,-1,-1)])
            now = seq[-1]
            values = [np.log(now/seq[-4]),np.log(now/seq[0]),
                      np.log(now/seq[-4])-np.log(seq[-4]/seq[0])/3,np.log(now/seq[:-1].mean(0))]
            for name,val in zip(('r15','r60','accel','level'),values):
                q[prefix+key+'_'+name] = val
    q['ready'] = ~q.isnull().any(axis=1)
    return q


def inspect_prices(f,b,m,v,delay,fit=False):
    fields = ['p','minutes','right','flat','hit5','hit30','majority','sustained','three',
              'both_sides','first_right','first_wrong','dual','quiet','trend5','fade5','trend60','long','short']
    expected = []
    for r in f.itertuples():
        if not v[r.j]:
            assert not fit and r.missing
            expected.append([0]*len(fields))
            continue
        assert fit or not r.missing
        begin = (r.t+delay*1000+59999)//60000
        idx = begin-int(b.t.iat[0]//60000)+5
        p = int(m[idx,0])
        side = r.side
        closes = m[idx:idx+30,3].astype('int64')
        moves = side*(closes-p)
        minutes = sum(moves>0)
        hit = moves[14]>0
        sustained = hit and minutes>15
        if fit:
            expected.append([hit,sustained])
            continue
        high = (501*p+499)//500
        low = (499*p)//500
        status = 'quiet'
        for bar in m[idx:idx+30]:
            top,bottom = bar[1]>=high,bar[2]<=low
            if top or bottom:
                status = 'dual' if top and bottom else 'right' if bool(top)==(side>0) else 'wrong'
                break
        def trend(n):
            return 1 if int(m[idx-(1 if delay==15 else 2)-1,3])>=int(m[idx-(1 if delay==15 else 2)-n,0]) else -1
        sign = int(np.sign(closes[14]-p))
        expected.append([p,minutes,hit,moves[14]==0,moves[4]>0,moves[29]>0,minutes>15,sustained,
                         min(moves[4],moves[14],moves[29])>0,min(moves)<0<max(moves),
                         *[status==z for z in ('right','wrong','dual','quiet')],
                         sign==trend(5),sign==-trend(5),sign==trend(60),sign==1,sign==-1])
    cols = ['hit','sustained'] if fit else fields
    eq(f[cols].values.astype(float),np.asarray(expected,dtype=float))


def verify_venue(k):
    oi = read(ROOT/'data/metrics.csv.gz').set_index('t')
    def file(name):
        f = read(ROOT/(name+'.csv.gz'))
        return f[f.venue==k]
    fit,cal,calls,ledger = [file(name) for name in ('locked/training','locked/calibration',
                                                    'locked/calls','results/ledger')]
    results = []
    for y in [2022,2023,2024,2025,2026,1222]:
        b,m,v,_ = market(k,y)
        q = extract(b,m,v,oi)
        raw = len(q)
        if y in [2022,2023]:
            cut = 131040 if y==2023 else len(b)
            t = q[(q.j<cut-12)&v[q.j]&q.ready]
            f = fit[fit.year==y]
            inspect_prices(f,b,m,v,89,True)
            if y==2023:
                q = pd.concat([t,q[q.j>=cut]],ignore_index=True)
                f = pd.concat([f,cal],ignore_index=True)
            else:
                q = t
        else:
            f = calls[calls.year==y]
            for d in (15,89):
                g = ledger[(ledger.year==y)&(ledger.delay==d)]
                for key in 'j t side ready price full stale'.split():
                    eq(g[key].values,f[key].values)
                inspect_prices(g,b,m,v,d)
        eq(f[q.columns].values.astype(float),q.values.astype(float))
        results.append(dict(venue=k,year=y,raw=raw,compared=len(q),ready=sum(q.ready)))
        print(k,y,raw,'OK',flush=True)
    return results


if __name__=='__main__':
    verify('LOCK')
    with ProcessPoolExecutor(2) as pool:
        parts = list(pool.map(verify_venue,['bn','okx']))
    pd.DataFrame(parts[0]+parts[1]).to_csv(Path(sys.argv[1]),index=False)
