"""Independent PD-06 checks. No production classifier, labeler, scorer or settlement imports."""
import sys
import subprocess
from pathlib import Path
H = Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd05-split'))
from verify import inputs, events, np, pd, D, N, expit
eq = np.testing.assert_array_equal
close = np.testing.assert_allclose


def read(file):
    return pd.read_csv(H/file,float_precision='round_trip')


def reconstruct(b,step=2,sec=15):
    # Reverse scan, overwrite later touches with earlier ones.
    i = np.arange(N-12)
    base = b[i+step,1]
    pos,neg,cross = [np.full(len(i),99) for _ in range(3)]
    side = np.zeros(len(i),int)
    valid = np.ones(len(i),bool)
    for k in range(12,step-1,-1):
        dx = b[i+k,4]-base
        valid &= b[i+k,5]>0
        pos[dx>=(.0025-1e-12)*base] = k
        neg[-dx>=(.0025-1e-12)*base] = k
        yes = abs(dx)>=(.005-1e-12)*base
        side[yes] = np.sign(dx[yes])
        cross[yes] = k
    lead = np.where(side==1,pos,neg)*300-sec
    target = side*valid*(lead>=600)*(sec<90)
    state = np.where(valid,np.where(side==0,'quiet',np.where(lead<600,'fast','early')),'missing')
    if sec>=90:
        state[:] = 'expired'
    return target,valid,side,state,np.where(side!=0,lead,np.nan),np.where(side!=0,i+cross,-1),((pos-neg)*side>0)


def audit_model(b,g,m,pool,y,valid):
    x,ok = inputs(b)
    x = np.delete(x,[12,13],axis=1)
    worst = 0
    assert len(m)==36 and not m.duplicated(['fold','model','side']).any()
    for d in range(95,365,30):
        h = d*D
        l = h-90*D
        ix = np.arange(l,h-12)
        tr = ix[ok[ix]]
        test = g[(g.i>=h)&(g.i<h+30*D)]
        assert ok[test.i].all() and tr.max()+12<h<=test.i.min()
        prior = np.zeros((N,2))
        for e,s,_,slots in pool:
            if e>=h:
                break
            ids = [i for i in slots if l<=i<h-12 and ok[i]]
            if ids:
                prior[ids,int(s<0)] += 1/len(ids)
        for kind in ['forward','stripped']:
            j = tr[valid[tr]] if kind=='forward' else tr
            a,sd = x[j].mean(0),x[j].std(0)
            sd[sd==0]=1
            z = lambda t:np.column_stack((np.ones(len(t)),np.clip((x[t]-a)/sd,-5,5)))
            X = z(j)
            decisions = []
            for s,col in [(1,'up'),(-1,'down')]:
                r = m[(m.fold==d)&(m.model==kind)&(m.side==s)].iloc[0]
                p = (y[j]==s).astype(float) if kind=='forward' else prior[j,int(s<0)]
                eq([len(j),sum(p>0),j[-1]+12,h],[r.rows,r.positive,r.last_end,r.test_start])
                close(r.iloc[23:53].to_numpy(float),np.r_[a,sd],atol=1e-8)
                beta = r.iloc[7:23].to_numpy(float)
                # Independently verify first-order optimality for strictly convex loss.
                weight = np.where(p>0,p/p.sum(),1/np.sum(p==0))/2
                grad = (weight*(expit(X@beta)-(p>0)))@X + np.r_[0,beta[1:]/10]
                worst = max(worst,np.max(abs(grad)))
                pred = z(test.i.to_numpy())@beta
                close(pred,test[kind+'_'+col],atol=1e-6)
                decisions.append(pred)
            diff = decisions[0]-decisions[1]
            eq(test[kind],np.where(diff!=0,np.sign(diff),test.reverse))
    assert worst<1e-7
    return worst


def audit_intervals(g,tests):
    draws = np.random.default_rng(1912061).integers(270,size=(10000,39))
    counts = np.zeros((10000,270),dtype=np.int16)
    for k in range(270):
        counts[np.arange(10000),(draws[:,k//7]+k%7)%270] += 1
    assert len(tests)==3
    for r in tests.itertuples():
        samples,means = [],[]
        for side in [1,-1]:
            sub = g[g.target==side]
            assert len(sub)>=30
            w = counts[:,sub.i.to_numpy()//D-95]
            delta = (sub.forward.to_numpy()-sub[r.control].to_numpy())*side/2
            means.append(delta.mean())
            samples.append((w@delta)/w.sum(1))
        lo,hi = np.percentile(np.mean(samples,axis=0),[5/24,100-5/24])
        close([lo,hi,np.mean(means)],[r.lo,r.hi,r.delta],atol=1e-12)
        assert r.valid==10000 and r.passed==(lo>0)


def money(b,g,table):
    for r in table.itertuples():
        mask = (g[r.rule]==r.side)|(r.side==0)
        s = g.loc[mask,r.rule].to_numpy()
        i = g.i.to_numpy()[mask]
        entry = i+1+getattr(r,'wait',5)//5
        assert (b[entry,5]>0).all() and (b[i+12,5]>0).all()
        move = b[i+12,4]/b[entry,1]-1
        profit = lambda f,l: (s*move*(10000+f*l/10000)-(2+move)*(f+l)).mean()
        hit = (move*s>0).sum()
        if hasattr(r,'gross'):
            eq([len(s),0,hit],[r.sent,r.missing,r.correct])
            close([profit(0,0),profit(5,2),profit(10,5)],[r.gross,r.net,r.stress],atol=1e-8)
        else:
            eq([len(s),sum(g.target[mask]==r.side)],[r.n,r.early])
            close([profit(5,2),hit/len(s)],[r.net,r.expiry],atol=1e-8)


def main():
    assert __debug__
    for file in ('INPUTS','FORECASTS','RESULTS','QUOTA','../pd03-clock/INPUTS'):
        path = H/(file+'.sha256')
        subprocess.run(['sha256sum','--quiet','-c',path.name],cwd=path.parent,check=True)
    first = read('../w11-expansion/inputs/earlier.csv.gz')
    audit = []
    for (v,t),g in read('results/review.csv').groupby(['venue','start']):
        def take(key):
            a = read(key+'.csv')
            return a[(a.venue==v)&(a.start==t)]
        if t=='2024-12-16':
            b = first[first.venue==v][list('tohlcv')].to_numpy()
        else:
            b = np.fromfile(H/'../..'/('binance.bin' if v=='bn' else 'okx.bin'),'<f8').reshape(N,-1)
        eq(np.diff(b[:,0]),300000)
        i = g.i.to_numpy()
        assert np.all(np.diff(i)>0)
        eq(b[i+1,0],g.decision_ms)
        frozen = take('forecasts/calls')
        eq(frozen[['i','forward','stripped','raw','split']],g[['i','forward','stripped','raw','split']])
        eq(take('../pd05-split/results/decisions')[['i','original','reverse','split']],g[['i','original','reverse','split']])
        y,valid,s,state,lead,cross,opposite = reconstruct(b)
        for col,arr in zip(['target','first_side','state','lead_s','crossing','opposite_first'],
                           [y,s,state,lead,cross,opposite]):
            eq(g[col].to_numpy(),arr[i])
        pool = list(events(b))
        err = audit_model(b,g,take('forecasts/models'),pool,y,valid)
        audit_intervals(g,take('results/tests'))
        for (wait,delay),rows in take('results/outcomes').groupby(['wait','delay']):
            target = reconstruct(b,1+wait//5,delay)[0][i]
            for r in rows.itertuples():
                eq([sum(target==g[r.rule]),sum(target!=0)],[r.correct,r.early])
                for side,key in [(1,'up'),(-1,'down')]:
                    eq(sum((target==side)&(g[r.rule]!=side)),getattr(r,key+'_missed'))
        for r in take('results/legacy').itertuples():
            eligible = [(e,s,slots) for e,s,_,slots in pool if e>=95*D+12]
            unused = dict(zip(i,g[r.rule]))
            picked = []
            for e,s,slots in eligible:
                j = min((j for j in slots if unused.get(j)==s),default=None)
                if j is not None:
                    picked.append(unused.pop(j))
            eq([len(eligible),picked.count(1),picked.count(-1)],[r.events,r.up_early,r.down_early])
        q = take('quota/ledger')
        eq(q[['i','split','forward','target']],g[['i','split','forward','target']])
        allowance = (g.split<0).cumsum().to_numpy()
        # Running maximum of unmet cumulative requests counts permanently denied shorts.
        requests = (g.forward<0).cumsum().to_numpy()
        used = requests-np.maximum.accumulate(np.maximum(requests-allowance,0))
        eq(q.balance,allowance-used)
        g = g.assign(limited=1-2*np.diff(used,prepend=0))
        eq(g.limited,q.limited)
        money(b,g,take('results/costs'))
        money(b,g,take('quota/summary'))
        for r in take('quota/frequency').itertuples():
            u = g[(g.i>=r.fold*D)&(g.i<(r.fold+30)*D)]
            p = sum(u.forward<0)/len(u)
            close([p*sum(u.target<0),(1-p)*sum(u.target>0)],[r.down_expected,r.up_expected])
        audit.append(dict(venue=v,start=t,n=len(i),fits=36,max_gradient=err,intervals=3,
                          signals_checked=len(i),cost_groups=len(take('results/costs')),status='PASS'))
    assert sum(r['n'] for r in audit)==1021
    with open(sys.argv[1],'x') as f:
        pd.DataFrame(audit).to_csv(f,index=False)


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    main()
