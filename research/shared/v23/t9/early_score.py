"""SIDE historical countercheck. Use locked votes only; exclude bad minute endpoints.

python3 -B early_score.py EARLY_CSV_GZ NEW_OUT_DIR
Both venues omit funding because OKX funding is incomplete for this period.
"""
import argparse
from pathlib import Path
from prepare import HERE, archive, D, STEP, HORIZONS, pd, np
from predict import TRAIN, CAL

MINUTE = 60_000
BEGIN, STOP = TRAIN+12, CAL-13
ROOT = HERE.parents[2]


def prices(venue, bars):
    """Return UTC close-indexed minutes. Fail a whole bucket on a reconciliation error."""
    with np.load(ROOT/('minute.npz' if venue=='bn' else 'okx-minute.npz'),
                 allow_pickle=False) as z:
        if venue=='bn':
            c,v,buy=(z[k][TRAIN:CAL] for k in ('c','v','buy'))
            good=np.ones(len(bars),dtype=bool)
        else:
            tape=z['a'][TRAIN-184*D-1:CAL-184*D]
            m=tape[1:]
            count,first,last,o,h,l,c,v,buy=(m[:,:,j] for j in range(9))
            previous=tape[:,:,2].ravel()[4:-1].reshape(-1,5)
            links=(count>0)&(last-first+1==count)&(first==previous+1)
            valid_candle=(l>0)&(l<=np.minimum(o,c))&(np.maximum(o,c)<=h)
            good=(links & valid_candle).all(axis=1)
            for x,k in [(o[:,0],'open'),(h.max(1),'high'),(l.min(1),'low')]:
                good &= x==bars[k].to_numpy()
    assert c.shape==v.shape==buy.shape==(60*D,5)
    good &= (np.isfinite(c)&np.isfinite(v)&(c>0)&(v>0)&(buy>=0)&(buy<=v+1e-8)).all(axis=1)
    good &= ((c>=bars.low.to_numpy()[:,None])&(c<=bars.high.to_numpy()[:,None])).all(axis=1)
    good &= c[:,-1]==bars.close.to_numpy()
    good &= np.isclose(v.sum(1),bars.volume.to_numpy(),rtol=0,atol=1e-8)
    bad=bars.t[~good].tolist()
    if bad != ([] if venue=='bn' else [1785578700000]):
        raise ValueError(f'unexpected unusable five-minute buckets for {venue}: {bad}')
    clock=(bars.t.to_numpy()[:,None]-MINUTE*np.arange(4,-1,-1)).ravel()
    assert (np.diff(clock)==MINUTE).all()
    return pd.Series(np.where(good[:,None],c,np.nan).ravel(),index=clock)


def sparse(t,issued,h):
    """Select before checking prices; missing data never frees a slot."""
    keep=np.zeros(len(t),bool)
    free=0
    for i in np.flatnonzero(issued):
        if t[i]>=free:
            keep[i]=True
            free=t[i]+h*MINUTE
    return keep


def costs(side,p,q,fee,slip):
    # Quote cash flow for one BTC. At sale deduct fees, at purchase add them.
    buy=np.where(side>0,p,q)*(1+slip/1e4)
    sell=np.where(side>0,q,p)*(1-slip/1e4)
    value=(sell*(1-fee/1e4)-buy*(1+fee/1e4))*1e4/p
    return np.where(side!=0,value,np.nan)


def frame(g,fx,h,delay):
    t=g.t.to_numpy()
    old,new=g.g2.to_numpy(),g.t9.to_numpy()
    conflict=old!=new
    first=conflict & ~g.started.where(conflict).duplicated().to_numpy()
    assert (g.started[conflict]>0).all()
    assert np.array_equal(new,np.where(g.state!=0,np.abs(old)*g.state,old))
    assert np.array_equal(g.w,np.where(conflict,0,old))
    board=sparse(t,old!=0,h)
    # A distinct conflict-only grid per original direction.
    spaced=sparse(t,conflict&(old>0),h)|sparse(t,conflict&(old<0),h)
    p=fx.loc[t+delay*MINUTE].to_numpy()
    q=fx.loc[t+(delay+h)*MINUTE].to_numpy()
    reason=np.select([np.isnan(p)&np.isnan(q),np.isnan(p),np.isnan(q)],
                     ['both_unverified','entry_unverified','exit_unverified'],default='')
    y=np.sign(q-p)
    fixed=(new*y>0)&(old*y<=0)
    broken=(old*y>0)&(new*y<=0)
    delta=np.where(np.isfinite(y),fixed.astype(int)-broken.astype(int),np.nan)
    out=g.assign(delay=delay,entry=p,exit_px=q,reason=reason,actual=y,
                 conflict=conflict.astype(int),first=first.astype(int),spaced=spaced.astype(int),
                 board_spaced=board.astype(int),delta=delta)
    for k,s in [('g2',old),('t9',new)]:
        out[k+'_net14']=costs(s,p,q,5,2)
        out[k+'_net30']=costs(s,p,q,10,5)
    return out


def summarize(f,side):
    changed=(f.g2.to_numpy()==side)&(f.conflict.to_numpy()==1)
    valid=np.isfinite(f.actual.to_numpy())
    row=dict(period='early',venue=f.venue.iat[0],h=f.h.iat[0],delay=f.delay.iat[0],
             from_g2=side,to_t9=-side,slots=len(f),unpriced=int((~valid).sum()),
             includes_funding=0)
    # Include all 60 UTC open-days, even days with zero conflicts. Net counts,
    # not percentage-point changes, are the estimand for this side audit.
    day=(f.t.to_numpy()-STEP)//86_400_000
    day=day-day[0]
    assert day[-1]==59
    boot=np.random.default_rng(2309).integers(0,60,(5000,60))
    for mask,prefix in [(changed,''),(changed&f['first'].eq(1),'first_'),
                        (changed&f.spaced.eq(1),'spaced_'),
                        (changed&f.board_spaced.eq(1),'board_spaced_')]:
        ok=np.asarray(mask)&valid
        x=f.loc[ok]
        delta=int(x.delta.sum())
        fixed=int(x.delta.eq(1).sum())
        broken=int(x.delta.eq(-1).sum())
        flat=int(x.actual.eq(0).sum())
        assert fixed+broken+flat==len(x) and delta==fixed-broken
        day_count=np.bincount(day[ok],weights=x.delta.to_numpy(),minlength=60)
        low,high=np.quantile(day_count[boot].sum(1),[.025,.975])
        values=dict(issued=int(mask.sum()),n=len(x),fixed=fixed,broken=broken,flat=flat,
                    net_hits=delta,ci_low=low,ci_high=high,
                    g2_net14=x.g2_net14.mean(),t9_net14=x.t9_net14.mean(),
                    g2_net30=x.g2_net30.mean(),t9_net30=x.t9_net30.mean())
        row.update({prefix+k:v for k,v in values.items()})
    return row


def run(source,out):
    locked=pd.read_csv(source)
    assert len(locked)==6*(STOP-BEGIN) and locked.period.eq('early').all()
    assert locked[['g2','t9','state','w']].isin([-1,0,1]).all().all()
    tables,rows=[],[]
    for venue in ('bn','okx'):
        bars=archive(venue,CAL).iloc[TRAIN:]
        fx=prices(venue,bars)
        for h in HORIZONS:
            g=locked.loc[(locked.venue==venue)&(locked.h==h)].sort_values('t').reset_index(drop=True)
            np.testing.assert_array_equal(g.t,bars.t.iloc[12:-13])
            for d in (0,2,5):
                f=frame(g,fx,h,d)
                pair=[summarize(f,side) for side in (1,-1)]
                assert sum(r['net_hits'] for r in pair)==f.delta.sum()
                rows.extend(pair)
                tables.append(f)
    summary=pd.DataFrame(rows)
    ledger=pd.concat(tables,ignore_index=True)
    assert len(summary)==36 and len(ledger)==3*len(locked)
    out.mkdir(parents=True,exist_ok=False)
    summary.to_csv(out/'early_summary.csv',index=False,float_format='%.8f')
    ledger.to_csv(out/'early_ledger.csv.gz',index=False,float_format='%.8f',
                  compression={'method':'gzip','mtime':0,'compresslevel':5})
    print(summary.loc[summary.h==30,['venue','delay','from_g2','issued','n','fixed','broken',
          'net_hits','ci_low','ci_high','first_net_hits','spaced_net_hits',
          'board_spaced_net_hits','t9_net14','t9_net30']].round(4).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    run(args.source,args.out)
