"""Alternate extraction and tree interpreter, independent ordered-minute and wave checks."""
from bisect import bisect_right
from hashlib import sha256
from scipy.special import expit
from numpy.lib.stride_tricks import sliding_window_view
from leg import (Path,ROOT,PREVIOUS,sys,read,market,verify,json,np,pd,ProcessPoolExecutor)


def eq(a,b):
    np.testing.assert_allclose(a,b,rtol=0,atol=1e-11,equal_nan=True)


def matrix(b,m,j):
    price = m.astype(np.int64)
    x = []
    ends = (b.t.values[j]-b.t.iat[0]+300000)//60000
    c = price[ends-1,3]
    for n in [1,5,15,60]:
        start = ends-n
        op = price[start,0]
        tops = sliding_window_view(price[:,1],n)[start]
        lows = sliding_window_view(price[:,2],n)[start]
        h,l = np.amax(tops,axis=1),np.amin(lows,axis=1)
        x.extend([(c-op)*10000/op,(h-l)*10000/op,(c-l-(h-c))/np.maximum(1,h-l)])
        if n>1:
            prices = sliding_window_view(price[:,3],n)[start]
            diff = abs(prices[:,0]-op)+abs(prices[:,1:]-prices[:,:-1]).sum(1)
            last_high = np.where(tops==h[:,None],np.arange(n),-1).max(axis=1)
            last_low = np.where(lows==l[:,None],np.arange(n),-1).max(axis=1)
            x.extend([(c-op)/np.maximum(1,diff),(last_high-last_low)/n])
    volumes = sliding_window_view(b.volume.values,12)[j-11]
    theta = (b.t.values[j]%86400000)*(2*np.pi)/86400000
    x.extend([b.volume.values[j]/volumes.sum(1),np.sin(theta),np.cos(theta)])
    return np.array(x).T.round(8)


def run_trees(head,x):
    # Partition row indices from the root. No sklearn prediction or new model call.
    a = np.full(len(x),head['base'])
    assert len(head['trees'])==80
    for tree in head['trees']:
        current = [(0,np.arange(len(x)))]
        while current:
            i,idx = current.pop()
            col,level,left,right,value = tree[i]
            if value is None:
                mask = x[idx,col]<=level
                current.extend([(left,idx[mask]),(right,idx[~mask])])
            else:
                a[idx] += value
    return expit(a)


def paths(m,base,shift,bp):
    i = base+shift
    p = m[i,0].astype(np.int64)
    upper = (p*(10000+bp)+9999)//10000
    lower = p*(10000-bp)//10000
    u,d = np.full((2,len(base)),30)
    for offset in range(30):
        hi,lo = m[i+offset,1:3].T
        u[(u==30)&(hi>=upper)] = offset
        d[(d==30)&(lo<=lower)] = offset
    side = np.sign(d-u)
    side[(u==d)&(u!=30)] = 2
    return p,u,d,side


def partition(t,shift,u,d,s):
    groups = np.zeros(len(t),np.int64)
    counts = []
    touch = t+(shift+np.minimum(u,d))*60000
    for sign in (1,-1):
        ordered = np.where(s==sign)[0]
        ordered = ordered[np.argsort(touch[ordered])]
        stamps = touch[ordered].tolist()
        left,count = 0,0
        while left<len(stamps):
            right = bisect_right(stamps,stamps[left]+1800000,lo=left)
            groups[ordered[left:right]] = stamps[left]*sign
            count += 1
            left = right
        counts.append(count)
    return groups,counts


def verify_rows(ledger,ref,j,v,b,m,ends):
    originals = read(PREVIOUS/'strict/decisions.csv.gz')
    old = originals[(originals.venue==ref.venue.iat[0])&(originals.year==ref.year.iat[0])&
                    (originals.clock=='0h')&originals.selected]
    j = j[v[j]]
    t = b.t.values[j]
    ix = dict(zip(j,range(len(j))))
    for delay,shift,bp in [(89,2,20),(15,1,20),(89,2,10),(89,2,30)]:
        a = ledger[(ledger.delay==delay)&(ledger.bp==bp)]
        w = ref[(ref.delay==delay)&(ref.bp==bp)].iloc[0]
        previous = a[a.model=='prior']
        eq(previous[['j','side','t']],old[['j','reach','t']])
        p,u,d,s = paths(m,ends[j],shift,bp)
        wave,totals = partition(t,shift,u,d,s)
        eq([w.priced,w.up,w.down,w.dual,w.quiet,w.rise,w.fall],
           [len(j),sum(s==1),sum(s==-1),sum(s==2),sum(s==0),*totals])
        for r in a.itertuples():
            assert r.t==b.t.iat[r.j]
            if r.j not in ix:
                assert not v[r.j] and r.missing and not (r.right or r.wrong or r.ever or r.end_right)
                continue
            i = ix[r.j]
            assert not r.missing
            eq([r.price,r.up,r.down,r.wait,r.actual,r.wave],[p[i],u[i],d[i],min(u[i],d[i]),s[i],wave[i]])
            end = int(round(b.close.iat[r.j+12]*10000))
            good,bad = (u[i],d[i]) if r.side==1 else (d[i],u[i])
            hit,wrong = good<bad,bad<good
            late = (end-int(p[i]))*r.side>0
            lead = hit and (abs(wave[i])-r.t)//60000-shift>=10
            eq([r.right,r.wrong,r.dual,r.quiet,r.ever,r.late_recovery,r.end_right,r.lost_by_end,
                r.only_end,r.after_wrong,r.lead10,r.end],
               [hit,wrong,good==bad<30,good==bad==30,good<30,bad<good<30,late,hit and not late,
                late and not hit,wrong and late,lead,end])
            trend = 1 if b.close.iat[r.j]>=b.open.iat[r.j] else -1
            hour = 1 if b.close.iat[r.j]>=b.open.iat[r.j-11] else -1
            eq([r.trend5,r.fade5,r.trend60,r.long,r.short],
               [s[i]==trend,s[i]==-trend,s[i]==hour,s[i]==1,s[i]==-1])


def verify_market(k):
    def table(file):
        a = read(ROOT/file)
        return a[a.venue==k]
    h = json.loads((ROOT/'locked'/f'{k}.json').read_text())
    ledger,reference = table('graded/ledger.csv.gz'),table('graded/market.csv')
    training,threshold = table('locked/training.csv'),table('locked/thresholds.csv')
    calls,checksums = table('locked/calls.csv.gz'),table('locked/digests.csv')
    cut = {}
    evidence = []
    for y in [2022,2023,2024,2025,2026,1222]:
        b,m,v,_ = market(k,y)
        t = b.t.values
        ends = (t-t[0]+300000)//60000
        j = np.flatnonzero(v[:len(v)-12])+12
        j = j[j>=79200]
        if y in (2022,2023):
            boundary = 455*288 if y==2023 else len(b)
            ids = j[v[j]&(j<boundary-12)]
            s = paths(m,ends[ids],2,20)[-1]
            r = training[training.year==y].iloc[0]
            eq([r.n,r.up,r.down,r.both,r.flat,r['first'],r.mature],
               [len(ids),sum(s==1),sum(s==-1),sum(s==2),sum(s==0),t[ids[0]],t[ids[-1]+12]])
            if y==2022:
                continue
            j = j[j>=boundary]
            assert t[j[0]]>training.mature.max()
        x = matrix(b,m,j)
        up,dn = [run_trees(h[key],x) for key in ['1','-1']]
        digest = sha256(np.column_stack([t[j],up,dn]).astype('<f8').tobytes()).hexdigest()
        r = checksums[checksums.year==y].iloc[0]
        assert len(j)==r.rows and digest==r.sha256,(k,y,digest,r.sha256)
        side = np.where(up>dn,1,np.where(dn>up,-1,0))
        score = np.where(side==1,up*(up-dn),dn*(dn-up))
        if y==2023:
            for sign in (1,-1):
                z = sorted(score[side==sign])
                cut[sign] = z[(997*(len(z)-1)+999)//1000]
                row = threshold[threshold.side==sign].iloc[0]
                eq([row.threshold,row['count'],row['first'],row['last']],
                   [cut[sign],len(z),t[j[0]],t[j[-1]]])
            evidence.append(dict(venue=k,year=y,rows=len(j),digest=digest,sent=0,graded=0))
            continue
        assert t[j[0]]>threshold['last'].max()
        chosen = []
        blocked_until = 0
        for i,a in enumerate(j):
            if side[i] and score[i]>=cut[side[i]] and t[a]>=blocked_until:
                chosen.append(i)
                next_day = ((t[a]-300000)//86400000+1)*86400000+300000
                blocked_until = max(next_day,t[a]+3600000)
        current = calls[calls.year==y]
        eq(current[['j','t','side','up','down','score']].values,
           np.c_[j,t[j],side,up,dn,score][chosen])
        f = ledger[ledger.year==y]
        for _,q in f[f.model=='leg'].groupby(['delay','bp']):
            eq(q[['j','t','side']].values,current[['j','t','side']].values)
        ref = reference[reference.year==y]
        assert ref.candidates.eq(len(j)).all()
        verify_rows(f,ref,j,v,b,m,ends)
        evidence.append(dict(venue=k,year=y,rows=len(j),digest=digest,sent=len(chosen),graded=len(f)))
        print(k,y,len(j),len(chosen),flush=True)
    return evidence


if __name__=='__main__':
    verify('LOCK','LABELS','RESULTS')
    with ProcessPoolExecutor(2) as pool:
        evidence = list(pool.map(verify_market,['bn','okx']))
    pd.DataFrame(evidence[0]+evidence[1]).to_csv(Path(sys.argv[1]),index=False)
