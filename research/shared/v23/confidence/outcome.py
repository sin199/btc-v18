"""Costed conditional paths. Inputs never go back to the direction scorer."""
from c1_model import np, pd, STEP, H, EPS, SYMBOL, V23
from core import scores, select, features
import json


def fee_bp(side, entry, exit_price, cost=7.):
    return (10000*side*(exit_price-entry)-cost*(entry+exit_price))/entry


def simulate(side, reference, stop, future, opening=None):
    """Future contains exactly the T to T+60 bars in OHLC order."""
    m = np.asarray(future, float)
    if (m.shape != (H,4) or side not in (-1,1) or not np.isfinite(m).all() or
        not np.isfinite([stop,reference]).all() or min(stop,reference,m.min())<=0 or
        (m[:,1] < np.maximum(m[:,0],m[:,3])).any() or
        (m[:,2] > np.minimum(m[:,0],m[:,3])).any() or
        side*(reference-stop) < reference*.0015-EPS or
        side*(reference-stop) > reference*.0045+EPS):
        raise ValueError('invalid plan or incomplete future')
    bad, good = (2,1) if side==1 else (1,2)
    entry = m[1,0] if opening is None else float(opening)
    if not np.isfinite(entry) or entry<=0:
        raise ValueError("invalid entry quote")
    def cancelled(why):
        return dict(status=why,opening=entry)
    if side*(m[0,bad]-stop)<=EPS:
        return cancelled("wait_stop")
    if side*(entry-stop)<=EPS:
        return cancelled("open_stop")
    if abs(entry-reference)>.0015*reference+EPS:
        return cancelled("deviation")
    target = entry*(1+side*.0045)
    reason,px,offset="expiry",m[-1,3],60
    for i,r in enumerate(m[1:],1):
        p=entry if i==1 else r[0]
        if side*(p-stop)<=EPS:
            reason,px,offset="gap_stop",p,i*5
        elif side*(p-target)>=-EPS:
            reason,px,offset="gap_target",target,i*5
        elif side*(r[bad]-stop)<=EPS:
            reason,px,offset="stop",stop,(i+1)*5
        elif side*(r[good]-target)>=-EPS:
            reason,px,offset="target",target,(i+1)*5
        else:
            continue
        break
    # For direction after the fill, ignore the take profit/stop exit.
    after30 = side*(m[6,3]-entry)>0
    return dict(status='filled',opening=entry,exit=px,exit_minutes=offset,reason=reason,
        target=target,first_target=reason.endswith('target'),hit30=bool(after30),
        gross=fee_bp(side,entry,px,0),net=fee_bp(side,entry,px),
        stress=fee_bp(side,entry,px,15),net_win=bool(fee_bp(side,entry,px)>0))


def old_calls(venue, b, table):
    """The old early model is legal only after its own calibration cutoff."""
    old=json.loads((V23/'supervised'/'frozen'/f'{venue}.json').read_text())
    if int(table.t.min())<=old['calibration_end']:
        raise ValueError('the historical entry baseline would see the future')
    start=int(table.idx.iloc[0])
    all_indices=np.arange(start,len(b)-H)
    z=features(b).values[all_indices]
    s,*_=scores(old,z)
    issued,_=select(s,old['cuts'],b.t.values[all_indices])
    return issued[table.idx.to_numpy()-start]


def plans(b, tab, method, gate, prior=None):
    """Enumerate all issued cases, including cancellations. T+5 open is bar i+2."""
    if prior is None:
        side=np.where(tab[f'{method}_{gate}'].values==4,tab['g2_30'].values,0)
    else:
        side=prior
    data=b[['open','high','low','close']].values
    rows=[]
    for k in np.flatnonzero(side):
        r=tab.iloc[k]
        i=int(r.idx)
        if int(b.t.iat[i])!=int(r.t) or float(b.close.iat[i])!=float(r.ref):
            raise ValueError('misaligned decision data')
        s=int(side[k])
        stop=r.stop_up if s==1 else r.stop_down
        row=dict(t=int(r.t),side=s,reference=r.ref,stop=stop,forecast_hit=bool(s==r.y_30))
        row.update(simulate(s,r.ref,stop,data[i+1:i+13]))
        rows.append(row)
    keys=['t','side','reference','stop','forecast_hit','status','opening','exit',
        'exit_minutes','reason','target','first_target','hit30','gross','net','stress','net_win']
    return pd.DataFrame(rows,columns=keys)


def metrics(paths):
    p=paths[paths.status=='filled']
    v=p.net.to_numpy(float)
    def mean(k):
        return float(p[k].mean()) if len(p) else None
    pf=float(v[v>0].sum()/-v[v<0].sum()) if (v<0).any() else None
    return dict(issues=len(paths),wait_stop=int((paths.status=='wait_stop').sum()),
        open_stop=int((paths.status=='open_stop').sum()),deviation=int((paths.status=='deviation').sum()),
        fills=len(p),long=int((p.side==1).sum()),short=int((p.side==-1).sum()),
        forecast_hits=int(paths.forecast_hit.sum()),after_entry_hits=int(p.hit30.sum()),
        targets=int(p.first_target.sum()),wins=int(p.net_win.sum()),gross=mean('gross'),
        net=mean('net'),stress=mean('stress'),pf=pf)
