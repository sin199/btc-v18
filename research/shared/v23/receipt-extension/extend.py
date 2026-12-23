"""Frozen A1/dual continuation and strictly matured receipt decisions."""
from pathlib import Path
import subprocess
import sys

from collect_exchange import COLS, START, END, MINUTE, SLOT, pd, np
HERE = Path(__file__).resolve().parent
RECEIPT = HERE.parent/'receipt-test'
sys.path.insert(0,str(RECEIPT))
from replay import (ledger as prior_ledger, decisions, pin as previous, KEY, read, GZIP, D, H, STEP, WAVE)
from clocks_wave import market, inputs, clocks, tree, weights, direction, rate, PRICE, schedule
from waves import cluster

VENUES = ('okx','bn')
OLD_N = 365*D
BLOCK = 335


def pin(*stages):
    previous('ACTIONS','RESULTS','AUDIT')
    for stage in ('INPUTS','DATA',*stages):
        subprocess.run(['sha256sum','--quiet','-c',stage+'.sha256'],cwd=HERE,check=True)


def ticks_exact(frame):
    p = frame[COLS[1:5]].values*10000
    rounded = np.rint(p)
    np.testing.assert_allclose(p,rounded,atol=1e-6,rtol=0)
    return rounded.astype(np.int64)


def tape(k):
    old, mins, _, _ = market(k,2026)
    z = read(HERE/f'data/{k}-1m.csv.gz')
    next5 = read(HERE/f'data/{k}-5m.csv.gz')
    native = ticks_exact(next5)
    raw = ticks_exact(z)
    b = raw.reshape(-1,5,4)
    aggregate = np.column_stack([b[:,0,0],b[:,:,1].max(1),b[:,:,2].min(1),b[:,-1,3]])
    price_ok = (aggregate==native).all(axis=1)
    volume = z.volume.values.reshape(-1,5)
    vol_ok = np.isclose(volume.sum(1),next5.volume.values,atol=1e-6,rtol=0)
    zero = (volume<=0).any(1) | next5.volume.le(0).to_numpy()
    exclusions = pd.DataFrame(dict(venue=k,t=next5.t+STEP,price_mismatch=~price_ok,
                                   volume_mismatch=~vol_ok,zero=zero))
    good = price_ok & vol_ok & ~zero
    next5['t'] += STEP
    next5.loc[~good,'volume'] = 0
    assert int(old.t.iat[-1])==START and int(next5.t.iat[-1])==END
    full = pd.concat([old,next5],ignore_index=True)
    assert full.t.diff().dropna().eq(STEP).all()
    assert len(old)==OLD_N and len(next5)==6*D
    new_valid = np.lib.stride_tricks.sliding_window_view(good,H+1).all(1)
    ticks = np.vstack([mins,raw])
    return full,ticks,new_valid,exclusions


def forecast(k,b,x):
    a = clocks(b,x)
    ready = np.isfinite(a.values).all(1)
    old = read(WAVE/'calls.csv.gz')
    hist = old[(old.venue==k)&(old.year==2026)]
    j = np.flatnonzero(ready & (b.index>=OLD_N) & (b.index<len(b)-H))
    tree_model = tree(k,2026)
    p = rate(tree_model,a.iloc[j])/tree_model['cuts']
    use = (p.max(1)>=1) & (p[:,0]!=p[:,1])
    j = j[use]
    side = np.sign(p[use,0]-p[use,1]).astype(int)
    if len(j):
        v,_ = direction(weights(k,2026,BLOCK),x[PRICE].values[j],side)
    else:
        v = np.empty(0,int)
    move = np.sign(x.ret12.values[j]).astype(int)
    statuses = schedule(np.r_[hist.j,j],2026,'old')
    assert statuses[:len(hist)]==hist.old.to_list()
    all_alerts = pd.DataFrame(dict(venue=k,year=2026,j=j,t=b.t.values[j],a1=side,dual=v,
                   hour=np.where(move,move,side),week=(j-275*D)//(7*D),state=statuses[len(hist):]))
    return all_alerts


def price_table(k,b,ticks,valid,q):
    f=q.copy().reset_index(drop=True)
    f['complete']=valid[f.j.values-OLD_N]
    f['test']=True
    f['exit_ms']=f.t+60*MINUTE
    rates=read(HERE/'data/funding.csv').query('venue == @k').set_index('stamp')
    close=b.set_index('t').close
    marks=rates.mark.fillna(close.reindex(rates.index))
    assert marks.gt(0).all()
    sample=(f.j.values+1)*5
    f['ref']=ticks[sample-1,3]
    f['end']=ticks[sample+59,3]
    for lag in (1,2,3):
        quote=ticks[sample+lag,0]
        f[f'open{lag}']=quote
        move=(quote-f.ref)*f.dual*10000
        f[f'drift{lag}']=move/f.ref
        f[f'bucket{lag}']=np.where(move>5*f.ref,'chase',np.where(move < -5*f.ref,'adverse','near'))
        future=ticks[sample+59,3]
        f[f'gross{lag}']=np.where(f.complete,(future-quote)*10000/quote,np.nan)
        cash=marks*rates.rate
        ends=f.exit_ms.values
        fees=np.asarray([sum(cash[u] for u in range((t//SLOT+1)*SLOT,e+1,SLOT))
                         for t,e in zip(f.t+lag*MINUTE,ends,strict=True)])
        f[f'fund{lag}']=np.where(f.complete,fees*1e8/quote,np.nan)
        for cost,key in [(7,'fee'),(15,'cost')]:
            f[f'{key}{lag}']=np.where(f.complete,cost*(1+future/quote),np.nan)
        f[f'net{lag}']=f.dual*(f[f'gross{lag}']-f[f'fund{lag}'])-f[f'fee{lag}']
    return f


def gate(k,q):
    previous=read(HERE.parent/'labels-test/results/issues.csv.gz')
    earlier=prior_ledger(k,2026,previous)
    # Prior data for all alerts, including the prior study's initialization portion.
    earlier['test']=False
    assert earlier.t.max()<START
    rows = []
    for i, stamp in enumerate(q.t):
        history = q.iloc[:i]
        matured = history[history.complete & (history.exit_ms < stamp)].assign(test=False)
        pool = pd.concat([earlier,matured,q.iloc[i:i+1]],ignore_index=True)
        assert pool.t.is_monotonic_increasing
        rows.append(decisions(pool))
    if not rows:
        return decisions(earlier)
    return pd.concat(rows,ignore_index=True)


def new_waves(b,ticks,valid,x):
    j = OLD_N
    f = b.iloc[j:].reset_index(drop=True)
    z = x.iloc[j:].reset_index(drop=True)
    m = ticks[j*5:]
    # Existing function accepts a full-market warmup offset, so use its same label primitives here.
    from label import classify
    anchors = np.flatnonzero(valid)
    _, first, side, close, end = classify(m,anchors,0,0)
    agree = (side!=0) & (side==close)
    a = anchors[agree]
    t = f.t.values[a]
    w = pd.DataFrame(dict(j=a+j,t=t,side=side[agree],touch=t+first[agree]*MINUTE,
                          confirm=t+end[agree]*STEP,ready=np.isfinite(z.values[a]).all(1),
                          second15=classify(m,a,1,11)[0],second89=classify(m,a,2,12)[0]))
    w['wave_id']=cluster(w,30)*w.side
    for delay in (15,89):
        w[f'valid{delay}']=(w[f'second{delay}']==w.side)&(w.t+delay*1000<=abs(w.wave_id)-10*MINUTE)
    return w


def run(out):
    pin()
    frames, issues, faults = [], [], []
    out.mkdir(parents=True,exist_ok=False)
    for k in VENUES:
        b,m,v,exclusions = tape(k)
        x = inputs(b)
        c = forecast(k,b,x)
        p = price_table(k,b,m,v,c[c.state=='sent'])
        a = gate(k,p)
        faults.append(exclusions)
        frames.append(c)
        issues.append(a)
        print(k,len(c),len(a),int(a.learn1.sum()),int(a.learn2.sum()),flush=True)
    pd.concat(frames,ignore_index=True).to_csv(out/'candidates.csv',index=False)
    pd.concat(issues,ignore_index=True).to_csv(out/'actions.csv',index=False)
    pd.concat(faults,ignore_index=True).to_csv(out/'crosscheck.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
