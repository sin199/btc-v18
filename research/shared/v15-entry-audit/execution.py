"""Execution paths and one-position replay. All money returns in bp of entry notional."""
import numpy as np
import pandas as pd
from signals import D, START, ORIGIN, STEP, SLOT

HORIZONS = dict(m30=6,m60=12,h4=48,bracket=48,trail=48)


def amount(entry, exit_price, s, fee, slip):
    a = entry*(1+s*slip/10000)
    b = exit_price*(1-s*slip/10000)
    return (10000*s*(b-a)-fee*(a+b))/entry


def fill(path, entry, side, risk, mode):
    # path starts at the actual entry candle and omits the bar opening at expiry.
    if mode in ('m30','m60','h4'):
        return len(path),path[-1,4],'expiry'
    level = entry*(1-side*risk)
    tp = entry*(1+side*2*risk)
    moved = False
    for j, row in enumerate(path):
        o,h,l = row[1:4]
        worst,best = (l,h) if side==1 else (h,l)
        if side*(worst-level) <= 1e-8:
            px = min(level,o) if side==1 else max(level,o)
            return j,px,'moving' if moved else 'stop'
        if mode=='bracket' and side*(best-tp)>=-1e-8:
            return j,tp,'target'
        if mode=='trail' and side*(best-entry)>=entry*risk-1e-8:
            candidate = best-side*risk*entry
            if side*(candidate-level)>0:
                moved,level = True,candidate
    return len(path),path[-1,4],'expiry'


def price(events, tape, rates, risk, mode, delay=1):
    assert delay in (1,2)
    rows = []
    q = HORIZONS[mode]
    settlements = {int(t): (row.rate,row.mark) for t,row in rates.iterrows()}
    for (idx,s),distance in zip(events[['i','side']].itertuples(index=False,name=None),risk,strict=True):
        mark = idx+1
        first, end = mark+delay, mark+q
        assert end<=len(tape)
        path = tape[first:end]
        assert np.all(path[:,5]>0)
        entry = path[0,1]
        j,px,why = fill(path,entry,s,distance,mode)
        exit_bar = first+j
        assert np.isfinite(px) and px>0
        opened = int(tape[first,0])
        closed = ORIGIN+exit_bar*STEP
        due = (opened//SLOT+1)*SLOT
        funding = 0.
        if due<=closed:
            rate,ref = settlements[due]
            if np.isnan(ref):
                ref = tape[(due-ORIGIN)//STEP-1,-1]
            assert np.isfinite(rate+ref) and ref>0
            funding = -s*10000*rate*ref/entry
        gross = s*10000*(px/entry-1)
        net = amount(entry,px,s,5,2)+funding
        stress = amount(entry,px,s,10,5)+funding
        # If a stop is triggered within a 5m candle, the earliest new
        # signal must wait for its close. Its timestamp for funding stays at the open.
        free = end if why=='expiry' else exit_bar+1
        rows.append(dict(i=idx,side=s,day=(idx-START)//D,t=ORIGIN+mark*STEP,
                         entry_t=opened,exit_t=closed,free=free,entry=entry,exit=px,
                         risk=distance,why=why,gross=gross,funding=funding,
                         cost=gross+funding-net,net=net,stress=stress))
    return pd.DataFrame(rows)


def execute(trades,allow):
    eligible = np.asarray(allow,bool)
    assert len(eligible)==len(trades)
    taken = np.zeros(len(trades),dtype=bool)
    avail = -1
    indices = trades.i.to_numpy()
    until = trades.free.to_numpy()
    assert np.all(np.diff(indices)>0)
    for k in np.flatnonzero(eligible):
        if indices[k]+1>=avail:
            taken[k] = True
            avail = until[k]
    return taken


def metrics(trades,taken,allowed):
    x = trades[taken]
    out = dict(signals=len(trades),allowed=int(np.sum(allowed)),n=len(x),
               total=x.net.sum()/10,stress=x.stress.sum()/10,
               per_signal=x.net.sum()/len(trades) if len(trades) else np.nan)
    if not len(x):
        return out
    z = x.net.to_numpy()
    good, bad = z[z>0],z[z<0]
    levels = np.r_[0.,z.cumsum()/10]
    worst = run = 0
    for v in z:
        run = run+1 if v<0 else 0
        worst = max(worst,run)
    byday = x.groupby('day').net.sum()/10
    return dict(**out, long=(x.side>0).sum(), short=(x.side<0).sum(),
                right=(x.gross>0).sum(),wins=len(good),win_pct=len(good)/len(z)*100,
                payoff=-good.mean()/bad.mean() if len(good)*len(bad)>0 else np.nan,
                gross=x.gross.mean(),fee_slip=x.cost.mean(),funding=x.funding.mean(),
                mean=z.mean(),median=np.median(z),worst=min(z),best=max(z),
                drawdown=(np.maximum.accumulate(levels)-levels).max(),loss_run=worst,
                no_best=out['total']-max(byday),days=len(byday))
