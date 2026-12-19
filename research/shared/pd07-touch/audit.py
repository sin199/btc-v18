"""Independent integer tick scan, refit via BFGS and reconstruct primary inference.
Reuses only the older independent PD-05 array features and W09 event checker.
"""
import sys
import subprocess
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd05-split'))
from verify import np,pd,events,inputs,N,D,expit
from scipy.optimize import minimize
eq = np.testing.assert_array_equal
close = np.testing.assert_allclose


def load(file):
    return pd.read_csv(H/(file+'.csv'),float_precision='round_trip')


def ticks(x):
    t = np.rint(x*10).astype(np.int64)
    close(t,x*10,atol=1e-6,rtol=0)
    return t


def paths(b,sec=15,closing=False):
    # Sequential scan in integer 0.1 USDT ticks. 0.25% = 1/400.
    h,l,c = ticks(b[:,2:5]).T
    size = N-12
    p = c[:size]
    k = np.zeros(size,int)
    sign = np.zeros(size,int)
    end = np.zeros(size,int)
    valid = np.ones(size,bool)
    for n in range(1,13):
        ix = slice(n,n+size)
        valid &= b[ix,5]>0
        high = (c if closing else h)[ix]
        low = (c if closing else l)[ix]
        up = high*400>=401*p
        down = low*400<=399*p
        first = (k==0)&(up|down)
        k[first] = n
        sign[first] = up[first].astype(int)-down[first]
        dz = c[ix]-p
        hit = (end==0)&(abs(dz)*200>=p)
        end[hit] = np.sign(dz[hit])
    states = np.full(size,'early',dtype='<U12')
    states[300*(k-int(not closing))<600+sec] = 'uncertain'
    states[300*k<600+sec] = 'fast'
    states[sign!=end] = 'reversal'
    states[end==0] = 'small'
    states[sign==0] = 'both'
    states[k==0] = 'quiet'
    states[~valid] = 'missing'
    if sec>=90:
        states[:] = 'expired'
    return states,k,sign,end,sign*(states=='early')


def refit(b,g,m,state,y):
    features,ok = inputs(b)
    x = features[:,np.r_[0:12,14:17]]
    worst = 0
    assert len(m)==27
    for d in range(95,365,30):
        boundary = d*D
        j = np.arange(boundary-90*D,boundary-12)
        j = j[ok[j]&(state[j]!='missing')]
        te = g[(g.i>=boundary)&(g.i<boundary+30*D)]
        assert j[-1]+12<te.i.min() and ok[te.i].all()
        mu,sigma = x[j].mean(0),x[j].std(0)
        z = lambda a:np.column_stack([np.ones(len(a)),np.clip((x[a]-mu)/np.where(sigma==0,1,sigma),-5,5)])
        X = z(j)
        scores = {}
        for s,key in [(0,'other'),(1,'up'),(-1,'down')]:
            positive = y[j]==s
            row = m[(m.side==s)&(m.day==d)].iloc[0]
            eq([len(j),positive.sum(),j[-1]+12,boundary],[row.rows,row.pos,row.train_end,row.test_start])
            weights = np.where(positive,.5/positive.sum(),.5/(~positive).sum())
            def objective(beta):
                u = X@beta
                loss = np.dot(weights,np.logaddexp(0,np.where(positive,-u,u)))+.05*np.dot(beta[1:],beta[1:])
                grad = (weights*(expit(u)-positive))@X+np.r_[0,beta[1:]*.1]
                return loss,grad
            fit = minimize(objective,np.zeros(16),method='BFGS',jac=True,options={'gtol':1e-9})
            assert np.max(abs(fit.jac))<1e-7
            close(fit.x,row.loc['bias':].to_numpy(float),atol=2e-6,rtol=0)
            scores[key] = z(te.i.to_numpy())@fit.x
            worst = max(worst,abs(scores[key]-te[key].to_numpy()).max())
        side = np.where(scores['up']==scores['down'],te.original,np.sign(scores['up']-scores['down']))
        eq(side,te.touch)
        eq(side*(np.maximum(scores['up'],scores['down'])>scores['other']),te.gated)
    assert worst<1e-5
    return worst


def audit_minute(b,g,subset,minutes,refined):
    eq(subset.i,g.i[g.state.isin(['both','uncertain'])])
    result = dict(zip(g.i,g.state))
    for r in subset.itertuples():
        a = g[g.i==r.i].iloc[0]
        ms = int(b[r.i+a.bar,0])
        bars = minutes[minutes.bar_ms==ms]
        eq(bars.t,np.arange(ms,ms+300000,60000))
        prices = ticks(bars[['o','h','l','c']].to_numpy())
        eq([prices[0,0],max(prices[:,1]),min(prices[:,2]),prices[-1,3]],ticks(b[r.i+a.bar,1:5]))
        p = ticks(b[r.i,4])
        up = next((j for j,z in enumerate(prices[:,1]) if z*400>=401*p),5)
        down = next((j for j,z in enumerate(prices[:,2]) if z*400<=399*p),5)
        k = min(up,down)
        assert k<5
        lead = (a.bar-1)*300+k*60-15
        s = int(np.sign(down-up))
        eq([lead,lead+60,s],[r.lower,r.upper,r.first])
        if s==0:
            state = 'both'
        elif not a.expansion:
            state = 'small'
        elif s!=a.expansion:
            state = 'reversal'
        elif lead>=600:
            state = 'early'
        else:
            state = 'uncertain' if lead>=540 else 'fast'
        assert state==r.status
        result[r.i] = state
    eq(g.i,refined.i)
    eq(refined.refined,g.i.map(result))
    eq(refined.target,g.expansion*(refined.refined=='early'))


def economics(b,g,table,legacy):
    for r in table.itertuples():
        a = g[g[r.rule]!=0] if not r.side else g[g[r.rule]==r.side]
        i = a.i.to_numpy()
        side = a[r.rule].to_numpy()
        entry = i+1+r.wait//5
        assert min(b[entry,5])>0 and min(b[i+12,5])>0
        ret = (b[i+12,4]-b[entry,1])/b[entry,1]
        eq([r.n,r.missing,r.right],[len(ret),0,(side*ret>0).sum()])
        profit = lambda f,s:(side*ret*(10000+f*s/10000)-(2+ret)*(f+s)).mean()
        close([profit(0,0),profit(5,2),profit(10,5)],[r.gross,r.net,r.stress],atol=1e-8)
    pool = [e for e in events(b) if e[0]>=95*D+12]
    for r in legacy.itertuples():
        sent = dict(zip(g.i,g[r.rule]))
        picked = []
        for e,s,f,slots in pool:
            for j in slots:
                if sent.get(j)==s:
                    picked.append(sent.pop(j))
                    break
        eq([len(pool),picked.count(1),picked.count(-1),len(pool)-len(picked)],
           [r.events,r.up_early,r.down_early,r.missed_early])


def intervals(book):
    draws = np.random.default_rng(191207).integers(270,size=(10000,39))
    days = np.zeros((10000,270),int)
    for k in range(270):
        days[np.arange(10000),(draws[:,k//7]+k%7)%270] += 1
    tests = load('results/intervals')
    assert len(tests)==6
    for r in tests.itertuples():
        a = book[(book.start==r.start)&(book.y!=0)]
        w = a.groupby('decision_ms').size()
        sims,point = [],[]
        for s in [1,-1]:
            u = a[a.y==s]
            wt = 1/u.decision_ms.map(w).to_numpy()
            eq(u.decision_ms.nunique(),r.up_times if s==1 else r.down_times)
            delta = s*(u.touch-u[r.control]).to_numpy()/2
            weights = days[:,u.i.to_numpy()//288-95]*wt
            with np.errstate(invalid='ignore'):
                sims.append(weights@delta/weights.sum(1))
            point.append(wt@delta/wt.sum())
        dist = (sims[0]+sims[1])/2
        good = dist[np.isfinite(dist)]
        eq(len(good),r.valid)
        lo,hi = np.percentile(good,[5/12,100-5/12])
        close([np.mean(point),lo,hi],[r.delta,r.lo,r.hi],atol=1e-11)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and select a new output')
    for f in ['INPUTS','FROZEN','RESULTS','CANDLES','MINUTE','RATE','../pd03-clock/INPUTS']:
        file = H/(f+'.sha256')
        subprocess.run(['sha256sum','-c','--quiet',file.name],cwd=file.parent,check=True)
    prior = load('../pd06-forward/forecasts/calls')
    book = load('results/ledger')
    old = pd.read_csv(H/'../w11-expansion/inputs/earlier.csv.gz',float_precision='round_trip')
    mins = load('inputs/minutes')
    assert len(mins)==595
    checks = []
    for (v,t),g in book.groupby(['venue','start']):
        def take(file):
            a = load(file) if isinstance(file,str) else file
            return a[(a.venue==v)&(a.start==t)]
        if t=='2024-12-16':
            b = old[old.venue==v][list('tohlcv')].to_numpy()
        else:
            name = 'binance.bin' if v=='bn' else 'okx.bin'
            b = np.fromfile(H/'../..'/name,'<f8').reshape(N,-1)
        i = g.i.to_numpy()
        eq(np.diff(b[:,0]),300000)
        eq(g.decision_ms,b[i,0]+300000)
        eq(g.original,np.sign(b[i,4]-b[i-12,4]))
        cols = ['i','launch','forward','original','reverse','split']
        eq(g[cols],take(prior)[cols])
        eq(g[cols+['touch','gated']],take('frozen/calls')[cols+['touch','gated']])
        states,k,s,end,y = paths(b)
        for key,array in zip(['state','bar','side','expansion','y'],[states,k,s,end,y]):
            eq(g[key],array[i])
        err = refit(b,g,take('frozen/models'),states,y)
        minute = take('refined/details')
        u = take('refined/review')
        audit_minute(b,g,minute,mins[mins.venue==v],u)
        economics(b,g,take('results/costs'),take('results/legacy'))
        targets = {(sec,'bound'):paths(b,sec)[-1][i] for sec in [0,15,89,90]}
        targets[15,'close'] = paths(b,15,True)[-1][i]
        targets[15,'late'] = np.where(states[i]=='uncertain',s[i],y[i])
        for r in take('results/directions').itertuples():
            true = targets[r.sec,r.method]==r.side
            sign = g[r.rule].to_numpy()*int(r.sec<90)
            eq([sum(true),sum(sign==r.side),sum(true&(sign==r.side)),sum(true&(sign==0))],
               [r.events,r.sent,r.right,r.silent])
        for r in take('refined/summary').itertuples():
            eq([sum(u.target==r.side),sum((u.target==r.side)&(g[r.rule].to_numpy()==r.side))],[r.events,r.right])
        for r in take('frequency/rates').itertuples():
            h = u[(u.i>=r.day*288)&(u.i<(r.day+30)*288)]
            close(r.expected,sum(h.target==r.side)*sum(h[r.rule]==r.side)/len(h))
        checks.append(dict(venue=v,start=t,rows=len(i),models=27,max_score_error=err,
                           minute_windows=len(minute),early=sum(y[i]!=0),refined=sum(u.target!=0),status='pass'))
    intervals(book)
    u = load('refined/review')
    for r in load('frequency/clock').itertuples():
        a = u[(u.start==r.start)&(u.target!=0)]
        weight = a.decision_ms.map(a.decision_ms.value_counts())
        close(((a.target==a[r.rule])/weight).sum(),r.hits)
    pd.DataFrame(checks).to_csv(out,index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
