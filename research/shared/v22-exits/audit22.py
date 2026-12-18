"""Second implementation: scalar forward traversal, fee algebra, forward truncation and table checks."""
from pathlib import Path
import sys
from source22 import (np,pd,read,history,signed,AUDIT,F,T,START,END,CUT,N,LEFT,D,SHARED)

FIXED = [5,15,30,55,60,120]
POLICIES = ['h'+str(n) for n in FIXED]+['bracket','reverse','combo']


def cash(x,y,s):
    r = y/x
    return s*10000*(r-1)-7*(1+r)-.001*s*(1-r)


def trade(b,d,i,side,risk):
    j = i+2
    x = b[j,1]
    lo,hi = x*(1-side*risk/10000),x*(1+side*risk/5000)
    cutoff = j+11
    bound = None
    rev = cutoff
    run = 0
    first = None
    for idx in range(j,cutoff):
        _,op,h,l,c = b[idx,:5]
        if first is None and cash(x,c,side)>0:
            first = idx+2
        if not bound:
            lose = l<=lo if side>0 else h>=lo
            win = h>=hi if side>0 else l<=hi
            if side*(op-hi)>=0:
                bound = (idx+1,hi,2,False)
            elif side*(op-lo)<=0:
                bound = (idx+1,op,1,False)
            elif lose or win:
                bound = (idx+1,lo if lose else hi,1 if lose else 2,lose and win)
        run = run+1 if d[idx]==-side else 0
        if run==2 and idx+2<rev:
            rev = idx+2
    expiry = (cutoff,b[cutoff-1,4],0,False)
    only = (rev,b[rev,1],3,False) if rev<cutoff else expiry
    bracket = bound or expiry
    both = bracket if bracket[0]<=rev else only
    if both[2]==3:
        if side*(both[1]-hi)>=0:
            both = (rev,hi,2,False)
        elif side*(both[1]-lo)<=0:
            both = (rev,both[1],1,False)
    bank = [b[j+n//5-1,4] for n in FIXED]+[bracket[1],only[1],both[1]]
    realize = b[first,1] if first and first<cutoff else expiry[1]
    return [cash(x,y,side) for y in bank],both,cash(x,realize,side)


def check_paths(tab,b,d):
    j = tab.i.to_numpy(int)
    side = tab.side.to_numpy(int)
    a = b[j+2,1]
    np.testing.assert_array_equal(a,tab.entry)
    risk = np.zeros(len(j))
    for n in range(14):
        bars = b[j-n]
        risk += np.maximum(bars[:,2]-bars[:,3],np.maximum(abs(bars[:,2]-b[j-n-1,4]),
                                                          abs(bars[:,3]-b[j-n-1,4])))
    risk = np.maximum(14,risk*2e4/(14*b[j,4]))
    np.testing.assert_allclose(risk,tab.risk_bp,atol=6e-9,rtol=0)
    px = b[j[:,None]+np.arange(2,13),2:4]
    move = 1e4*side[:,None,None]*(px/a[:,None,None]-1)
    np.testing.assert_allclose(move.max((1,2)),tab.mfe55,atol=6e-9,rtol=0)
    np.testing.assert_allclose(-move.min((1,2)),tab.mae55,atol=6e-9,rtol=0)
    costs,code,after = [],[],[]
    for i,s,r in zip(j.tolist(),side.tolist(),risk.tolist(),strict=True):
        money,exit_row,delayed = trade(b,d,i,s,r)
        costs.append(money)
        code.append(exit_row)
        after.append(delayed)
    np.testing.assert_allclose(code,tab[['end','finish','why','ambiguous']],atol=1e-8,rtol=0)
    diff = np.abs(np.array(costs)-tab[POLICIES].to_numpy())
    assert np.max(diff)<6e-9
    return np.asarray(after),diff.max()


def bounds(day,prior,current,count):
    rng = np.random.default_rng(2201)
    # Frequency weights per whole UTC day, including days with no alerts.
    starts = rng.integers(count,size=(10000,(count+6)//7))
    freq = np.zeros((10000,count))
    for i in range(count):
        freq[np.arange(10000),(starts[:,i//7]+i%7)%count] += 1
    def total(x):
        return freq@np.bincount(day,weights=x,minlength=count)
    n = total(np.ones(len(day)))
    return np.concatenate([np.quantile(total(x)/n,[.00625,.99375]) for x in
                           [prior,current,current-prior]])


def truncated(p,b):
    for bars,offset,ends in [(np.vstack([p,b[:LEFT]]),len(p),[START+7,5*D+23,LEFT]),
                              (b,0,[LEFT+7,CUT+41,N-25,END-1])]:
        complete = signed(bars)
        for stop in ends:
            j = stop+offset
            prefix = signed(bars[:j])
            np.testing.assert_allclose(prefix[-288:],complete[j-288:j],atol=1e-12,rtol=0)


def check(src,follow,out):
    assert __debug__
    checks = []
    fold = read(src/'folds.csv')
    assert (fold.last_label<fold.start-30*D).all() and fold.ties.sum()==0
    metrics = read(src/'metrics.csv')
    ci = read(src/'paired.csv')
    followup = read(follow/'realization.csv')
    for k in ['bn','okx']:
        p,b,_ = history(k)
        truncated(p,b)
        d = np.zeros(len(b),int)
        known = read(AUDIT/'results/gates.csv').query('venue==@k')
        d[END:] = known.direction.to_numpy()[END-N:len(b)-N]
        for stream in ['D1','alert']:
            tab = read(src/f'{k}-{stream}.csv.gz')
            ix = tab.i.to_numpy(int)
            if stream=='D1':
                np.testing.assert_array_equal(ix,np.arange(START,END))
                d[ix] = tab.side
                np.testing.assert_array_equal(d[N:],known.direction.iloc[:len(b)-N])
                legacy = read(AUDIT/'results/rows.csv').query('venue==@k')
                np.testing.assert_allclose(legacy.net.iloc[:END-N],tab.h55.iloc[-(END-N):],rtol=0,atol=6e-9)
            else:
                legacy = read(SHARED/'w09-diagnosis/results/calls.csv.gz')
                legacy = legacy.query("venue==@k and policy=='Clean'").sort_values('i')
                np.testing.assert_array_equal(legacy[['i','side']],tab[['i','side']])
                np.testing.assert_allclose(legacy.net_bp,tab.h55,rtol=0,atol=1e-7)
            after,max_error = check_paths(tab,b,d)
            m = ix>=CUT
            count = 92 if stream=='D1' else 90
            rebuilt = bounds((ix[m]-CUT)//D,tab.h55.to_numpy()[m],tab.combo.to_numpy()[m],count)
            cols = ['base_lo','base_hi','combo_lo','combo_hi','change_lo','change_hi']
            reported = ci.query('venue==@k and stream==@stream')[cols].to_numpy()[0]
            np.testing.assert_allclose(rebuilt,reported,rtol=0,atol=6e-9)
            lines = metrics.query('venue==@k and stream==@stream')
            for r in lines.itertuples():
                mask = {'all':np.ones(len(ix),bool),'recent':m,'early':~m}[r.period]
                if r.side:
                    mask = mask&(tab.side.to_numpy()==r.side)
                values = tab[r.rule].to_numpy()[mask]
                assert len(values)==r.n and int((values>0).sum())==r.wins
                assert abs(values.mean()-r.net_bp)<6e-9
            for r in followup.query('venue==@k and stream==@stream and orientation==1').itertuples():
                mask = {'all':np.ones(len(ix),bool),'recent':m,'early':~m}[r.period]
                assert abs(after[mask].mean()-r.new_bp)<1e-9
                assert int(((tab.h55<=0)&(after>0)&mask).sum())==r.rescued
                assert int(((tab.h55>0)&(after<=0)&mask).sum())==r.lost_winner
            checks.append(dict(venue=k,stream=stream,rows=len(ix),exits=len(ix)*len(POLICIES),
                error_bp=max_error,metric_rows=len(lines),ci_limits=len(rebuilt),realizations=len(after)))
            print(checks[-1],flush=True)
    out.mkdir(parents=True)
    pd.DataFrame(checks).to_csv(out/'checks.csv',index=False,float_format='%.12f')


if __name__=='__main__':
    check(*map(Path,sys.argv[1:]))
