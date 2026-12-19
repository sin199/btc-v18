"""Independent raw array recomputation and EW-01 event/receipt cross-check."""
from pathlib import Path
import sys
import subprocess
import datetime as dt
from zoneinfo import ZoneInfo
H = Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd05-split'))
from verify import np,pd,inputs,N,D
import ew01 as ew
eq = np.testing.assert_array_equal
close = np.testing.assert_allclose
LO = 95*D


def read(file):
    return pd.read_csv(H/(file+'.csv'),float_precision='round_trip')


def reselect(b,g,m):
    # Independent trailing features and direct prior-day slice medians.
    x,ready = inputs(b)
    x = np.delete(x,[12,13],axis=1)
    c = b[:,4]
    r = np.r_[0,np.log(c[1:]/c[:-1])**2]
    bad = np.r_[0,np.cumsum(b[:,5]<=0)]
    score = np.full(N,np.nan)
    clock = np.full(N,np.nan)
    ids = np.arange(D,N-12)
    def sums(n):
        return np.convolve(r,np.ones(n),'full')[:N]
    daily,hour,late = sums(D),sums(12),sums(9)
    v = (bad[ids+13]==bad[ids-D])&(daily[ids]>0)
    j = ids[v]
    score[j] = np.sqrt(late[j+12]/daily[j])
    old = np.full(N,np.nan)
    old[j] = np.sqrt(24*hour[j+12]/daily[j])
    # historical Clock can use the final 12 rows for lagged ratios only in future days
    planned = {'NY':[],'Week':[],'Pool':[],'Clock1':[]}
    zone = ZoneInfo('America/New_York')
    for d in range(65,365):
        a = d*D
        hist = np.arange(a-56*D,a,7*D)[:,None]+np.arange(D)
        z = old[hist]
        t = np.arange(a,a+D)
        clock[t] = np.where((np.isfinite(z).sum(0)>=6)&(bad[t+1]==bad[t-12]),
                            np.sqrt(hour[t])*np.nanmedian(z,axis=0),np.nan)
        if d<95:
            continue
        for name,step in [('Week',7),('Pool',1)]:
            past = np.stack([score[a-k*D:a-k*D+276] for k in range(step,57,step)])
            med = np.nanmedian(past,axis=0)
            med[np.isnan(past).sum(0)>len(past)//4] = -1
            assert med.max()>0
            idx = a+np.argmax(med)
            if ready[idx]:
                planned[name].append(idx)
        date = dt.datetime.fromtimestamp(b[a,0]/1000,dt.timezone.utc).date()
        at = dt.datetime.combine(date,dt.time(9,10),tzinfo=zone)
        idx = int((at.timestamp()*1000-b[0,0])/ew.F)-1
        if ready[idx]:
            planned['NY'].append(idx)
        cut = np.nanpercentile(clock[a-30*D:a],98)
        for idx in range(a,a+276):
            if ready[idx] and clock[idx]>=cut and c[idx]!=c[idx-12]:
                planned['Clock1'].append(idx)
                break
    capacity = np.cumsum(np.isin(np.arange(N),planned['Clock1']))
    demand = np.cumsum(np.isin(np.arange(N),planned['Week']))
    used = demand-np.maximum.accumulate(np.maximum(0,demand-capacity))
    planned['WeekCap'] = np.flatnonzero(np.diff(used,prepend=0))
    for key,expected in planned.items():
        eq(expected,g[g.policy==key].i)
    eq(b[g.i+1,0],g.decision_ms)
    eq(np.sign(c[g.i]-c[g.i-12]),g.trend)
    eq(-g.trend,g.reverse)
    for d in range(95,365,30):
        tr = np.arange((d-90)*D,d*D-12)
        tr = tr[ready[tr]&(bad[tr+13]==bad[tr+1])]
        test = g[g.day.between(d,d+29)]
        assert tr[-1]+12<test.i.min()
        a,sd = x[tr].mean(0),x[tr].std(0)
        Z = np.column_stack([np.ones(len(test)),np.clip((x[test.i]-a)/np.where(sd==0,1,sd),-5,5)])
        models = m[m.day==d].set_index('side').loc[[1,-1],'bias':].to_numpy(float)
        up,down = (Z@models.T).T
        close(np.c_[up,down],test[['up','down']],atol=1e-6)
        eq(np.where(up==down,test.trend,np.sign(up-down)),test.touch)


def inference(events,book,tests):
    base = np.random.default_rng(191208).integers(270,size=(10000,39))
    w = np.zeros((10000,270),np.int16)
    for j in range(270):
        w[np.arange(10000),(base[:,j//7]+j%7)%270] += 1
    def distribution(rule):
        pool = events[events.policy==rule]
        def project(series):
            return w@np.bincount(series.to_numpy()//D-95,minlength=270)
        calls = book[book.policy==rule].i
        hits = pool.e[pool.matched>=0]
        return 2*project(hits)/(project(calls)+project(pool.e)),2*len(hits)/(len(pool)+len(calls))
    boot,point = distribution('Week')
    for r in tests.itertuples():
        ref,score = distribution(r.control)
        low,high = np.percentile(boot-ref,[5/24,100-5/24])
        close([point-score,low,high],[r.delta,r.lo,r.hi],atol=1e-12)


def verify_costs(g,b,table):
    for r in table.itertuples():
        part = g[(g.policy==r.policy)&(g[r.rule]!=0)]
        if r.side:
            part = part[part[r.rule]==r.side]
        i = part.i.to_numpy()
        s = part[r.rule].to_numpy()
        j = i+1+r.lag//5
        valid = (b[j,5]>0)&(b[i+12,5]>0)
        move = b[i+12,4]/b[j,1]-1
        pnl = lambda f,l:(s*move*(10000+f*l/10000)-(2+move)*(f+l))[valid].mean()
        eq([len(s),sum(~valid),sum((s*move>0)&valid)],[r.n,r.missing,r.correct])
        close([pnl(0,0),pnl(5,2),pnl(10,5)],[r.gross,r.net,r.stress],atol=1e-8)


def main(out):
    if out.exists() or not __debug__:
        raise RuntimeError('Use assertions and new file')
    for k in ['INPUTS','FROZEN','RESULTS','../pd03-clock/INPUTS']:
        f = H/(k+'.sha256')
        subprocess.run(['sha256sum','-c','--quiet',f.name],cwd=f.parent,check=True)
    early = pd.read_csv(H/'../w11-expansion/inputs/earlier.csv.gz',float_precision='round_trip')
    minutes = ew.minute_groups(read('../pd07-touch/inputs/minutes').to_dict('records'))
    rows = []
    for (v,t),g in read('results/ledger').groupby(['venue','start']):
        def take(file):
            a = read(file)
            return a[(a.venue==v)&(a.start==t)]
        if t=='2024-12-16':
            b = early[early.venue==v][list('tohlcv')].to_numpy()
        else:
            file = 'binance.bin' if v=='bn' else 'okx.bin'
            b = np.fromfile(H/'../..'/file,'<f8').reshape(N,-1)[:,:6]
        eq(np.diff(b[:,0]),ew.F)
        reselect(b,g,take('../pd07-touch/frozen/models'))
        bars = {int(r[0]):dict(zip('ohlcv',map(float,r[1:]))) for r in b}
        old = take('../pd07-touch/refined/review')
        eq(old.i,g[g.policy=='ClockFull'].i)
        for r in old.itertuples():
            j = int(b[r.i,0])
            p = ew.path(bars,v,j,minutes)
            state = ew.classify(p,j+ew.F+15000,ew.Policy())
            assert state==r.refined and (p['first_side'] if state=='early' else 0)==r.target
        origin = int(b[0,0])
        pool,unknown = ew.event_pool(bars,v,int(b[LO,0]),origin+N*ew.F,{})
        market = take('results/market')
        verify_costs(g,b,take('results/costs'))
        inference(market,g,take('results/tests'))
        full = {e['t']:e for e in pool}
        seq = take('results/timing')
        for sec in [15,0,89,90]:
            config = ew.Policy(delay_ms=sec*1000)
            slots = {e['t']:[j for j in range(e['t']-12*ew.F,e['t']-ew.F,ew.F)
                     if j<origin+(N-12)*ew.F and ew.edge(e,j,j+ew.F+sec*1000,bars,config)=='confirmed'] for e in pool}
            for row in seq[seq.delay==sec].itertuples():
                sub = g[g.policy==row.policy]
                alerts = set(map(int,sub.decision_ms-ew.F))
                graph = {k:alerts.intersection(s) for k,s in slots.items()}
                pairs = ew.greedy(graph)
                eq([len(alerts),len(pool),len(unknown),sum(bool(x) for x in slots.values()),len(pairs)],
                   [row.alerts,row.events,row.gaps,row.feasible,row.hits])
                statuses = []
                for r in sub.itertuples():
                    j = r.decision_ms-ew.F
                    path = ew.path(bars,v,j)
                    state = ew.classify(path,r.decision_ms+sec*1000,config)
                    statuses.append(state)
                    if sec==15:
                        assert state==r.state and (path['first_side'] if state=='early' else 0)==r.y
                for state in ('early','uncertain','fast','expired','both','reversal','quiet','missing','small'):
                    eq(statuses.count(state),getattr(row,state))
                if sec==15:
                    part = market[market.policy==row.policy]
                    eq(part.e,[(k-origin)//ew.F for k in slots])
                    eq(part.slots,[len(s) for s in slots.values()])
                    eq(part.matched,[(pairs[k]-origin)//ew.F if k in pairs else -1 for k in slots])
                    assigned = {j:full[k]['side'] for k,j in pairs.items()}
                    eq(sub.event_y,[assigned.get(j-ew.F,0) for j in sub.decision_ms])
        for r in take('results/directions').itertuples():
            sub = g[g.policy==r.policy]
            target = sub.event_y if r.mode=='market' else sub.y
            n = sum(e['side']==r.side for e in pool) if r.mode=='market' else sum(target==r.side)
            hit = sum((sub[r.rule]==r.side)&(target==r.side))
            eq([hit,n-hit],[r.right,r.missed])
        rows.append(dict(venue=v,start=t,previous=len(old),confirmed=sum(old.target!=0),events=len(pool),
                         unknown=len(unknown),calls=len(g),contrasts=3,status='PASS'))
        print(rows[-1],flush=True)
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
