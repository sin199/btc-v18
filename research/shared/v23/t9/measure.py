"""Read locked T9 decisions before joining returns. Costs per fixed-notional signal."""
import argparse
from pathlib import Path
import subprocess
from prepare import HERE, STEP, HORIZONS, np, pd, json, load
import io
import sys
from functools import cache
from pricing import prices
from engine import amount

DAY=86400000
SAMPLE=int(pd.Timestamp('2026-12-31T16:50+08:00').timestamp()*1000)
KEY=['period','venue','h','delay']
MODELS=['g2','t9','w']


@cache
def tape_for(venue,period):
    return load(venue,period)


def market(venue,period,t,h,d):
    if period=='90d':
        return prices(venue,t,h,d)
    tape=(pd.read_csv(HERE/'snapshot'/f'{venue}-1m.csv.gz',float_precision='round_trip')
          if period=='extra' else tape_for(venue,period))
    book=tape.set_index('t')
    a=book.reindex(t+d*60000)
    b=book.reindex(t+(d+h)*60000)
    reason=np.select([a.close.isna().to_numpy()|b.close.isna().to_numpy(),
                      (a.volume.to_numpy()==0)|(b.volume.to_numpy()==0)],
                     ['end_of_tape','no_volume'],default='')
    return pd.DataFrame(dict(entry=a.close.to_numpy(),exit_px=b.close.to_numpy(),
                             reason=reason,fund_bp=np.nan))


def attach(g,period,venue,h,d):
    px=market(venue,period,g.t.to_numpy(),h,d)
    out=pd.concat([g.reset_index(drop=True),px],axis=1)
    out['delay']=d
    out['actual']=np.sign(out.exit_px-out.entry).where(out.reason=='')
    out['utc_day']=pd.to_datetime(out.t-STEP,unit='ms',utc=True).dt.strftime('%Y-%m-%d')
    return out


def net(g,name,fee,slip):
    s=g[name].to_numpy()
    fund=g.fund_bp.to_numpy() if g.period.iat[0]=='90d' else 0.
    if g.period.iat[0]=='90d':
        assert np.isfinite(fund[g.actual.notna()]).all()
    profit=amount(g.entry.to_numpy(),g.exit_px.to_numpy(),s,fee,slip)-s*fund
    return np.where(g.actual.notna()&(s!=0),profit,np.nan)


def interval(g,change,denom):
    d=(g.t.to_numpy()-STEP)//DAY
    day=d-d[0]
    if day[-1]<2:
        return np.nan,np.nan
    a=np.bincount(day,weights=change)
    n=np.bincount(day,weights=denom)
    ix=np.random.default_rng(2309).integers(0,len(n),(5000,len(n)))
    return np.quantile(100*a[ix].sum(axis=1)/n[ix].sum(axis=1),[.025,.975])


def sparse(t,side,h):
    mask=np.zeros(len(t),dtype=bool)
    free=0
    for i in np.flatnonzero(side):
        if t[i]>=free:
            mask[i]=True
            free=t[i]+h*60000
    return mask


def mean(x):
    return float(np.mean(x)) if len(x) else np.nan


def measure(g):
    period,venue,h,d=(g[k].iat[0] for k in KEY)
    y=g.actual.to_numpy()
    old=g.g2.to_numpy()
    new=g.t9.to_numpy()
    ok=np.isfinite(y)
    valid=(old!=0)&ok
    conflict=old!=new
    old_hit=y*old>0
    hit=y*new>0
    fixed=hit&~old_hit
    broken=old_hit&~hit
    diff=fixed.astype(int)-broken.astype(int)
    row=dict(period=period,venue=venue,h=h,delay=d,slots=len(g),issued=(old!=0).sum(),
             n=valid.sum(),hits=hit.sum(),fixed=fixed.sum(),broken=broken.sum(),
             net_hits=diff.sum(),changed=(conflict&valid).sum(),
             blocked_wrong=(~old_hit&valid&conflict).sum(),blocked_right=broken.sum(),
             flat=(valid&(y==0)).sum(),includes_funding=int(period=='90d'))
    assert old_hit.sum()+diff.sum()==hit.sum()
    row['ci_low_pp'],row['ci_high_pp']=interval(g,diff,valid)
    first=conflict&~(g.started.where(conflict).duplicated().to_numpy())
    row['first_issued']=first.sum()
    row['first_hits']=(first&hit).sum()
    row['first_net_hits']=diff[first].sum()
    for side,k in [(1,'bull'),(-1,'bear')]:
        row[k+'_fixed']=(fixed&(new==side)).sum()
        row[k+'_broken']=(broken&(new==side)).sum()
    for name in MODELS:
        s=g[name].to_numpy()
        use=(s!=0)&ok
        yes=(s*y>0)
        spaced=sparse(g.t.to_numpy(),s,h)&use
        cost=net(g,name,5,2)
        stress=net(g,name,10,5)
        prefix=name+'_'
        row.update({prefix+k:v for k,v in dict(n=use.sum(),hits=yes.sum(),accuracy=mean(yes[use]),
                   long_n=(use&(s>0)).sum(),short_n=(use&(s<0)).sum(),
                   up_recall=mean(yes[use&(y>0)]),down_recall=mean(yes[use&(y<0)]),
                   coverage=(s!=0).mean(),spaced_n=spaced.sum(),spaced_hits=(spaced&yes).sum(),
                   net14=mean(cost[use]),net30=mean(stress[use]),spaced_net14=mean(cost[spaced])).items()})
        g[prefix+'net14']=cost
        g[prefix+'net30']=stress
    row['spaced_delta']=row['t9_spaced_hits']-row['g2_spaced_hits']
    g['delta']=diff
    g['first']=first.astype(int)
    return row


def members(mask):
    pos=np.flatnonzero(np.diff(np.r_[0,mask,0]))
    lengths=pos[1::2]-pos[::2]
    keep=np.zeros(len(mask),bool)
    for i,n in zip(pos[::2],lengths,strict=True):
        if n>=3:
            keep[i:i+n]=True
    return keep,int(lengths.max(initial=0))


def runs(f):
    for (period,venue,d),g in f.groupby(['period','venue','delay'],sort=False):
        y=g.pivot(index='t',columns='h',values='actual')
        assert (np.diff(y.index)==STEP).all()
        row=dict(period=period,venue=venue,delay=d)
        masks={}
        for name in MODELS:
            s=g.pivot(index='t',columns='h',values=name)
            issued=(s!=0).all(axis=1)&y.notna().all(axis=1)
            wrong=issued&((s*y)<=0).all(axis=1)
            right=issued&((s*y)>0).all(axis=1)
            clustered,longest=members(wrong.to_numpy())
            masks[name]=(wrong.to_numpy(),right.to_numpy(),clustered)
            for k,n in [('active',issued.sum()),('all_wrong',wrong.sum()),('all_right',right.sum()),
                        ('longest',longest),('rows3',clustered.sum())]:
                row[k+'_'+name]=n
        a,b,c=masks['g2']
        x,y,z=masks['t9']
        row.update(removed_rows=(c&~z).sum(),new_rows=(~c&z).sum(),lost_all_right=(b&~y).sum(),
                   repaired_to_all_right=(a&y).sum(),all_right_to_all_wrong=(b&x).sum())
        yield row


def yearly():
    events=pd.read_csv(HERE/'events.csv.gz')
    events=events[events.period.isin(['prior','year'])].rename(columns={'start':'t','side':'t9'})
    tables,summary=[],[]
    for (period,v),g in events.groupby(['period','venue']):
        for h in HORIZONS:
            for d in (0,5):
                f=attach(g.assign(h=h),period,v,h,d)
                f['net14']=net(f,'t9',5,2)
                f['net30']=net(f,'t9',10,5)
                ok=f.actual.notna()
                right=f.t9*f.actual>0
                summary.append(dict(period=period,venue=v,h=h,delay=d,events=len(f),n=ok.sum(),
                                    hits=right.sum(),accuracy=right[ok].mean(),
                                    net14=f.net14.mean(),net30=f.net30.mean()))
                tables.append(f)
    return pd.concat(tables,ignore_index=True),pd.DataFrame(summary)


def receipts(f):
    raw=json.loads((HERE.parent/'supervised/diagnosis-1231/receipts.json').read_text())
    for receipt in raw:
        t=receipt['origin']['t']//STEP*STEP
        for px in receipt['settled']:
            r=f[(f.t==t)&(f.venue=='okx')&(f.h==px['minutes'])&(f.delay==0)].iloc[0]
            assert r.g2==1
            a,b=float(receipt['origin']['px']),float(px['end']['px'])
            yield dict(issued=receipt['issued'],h=px['minutes'],entry=a,exit_px=b,
                       g2_real=r.g2,t9_hypothetical=r.t9,g2_hit=int(r.g2*(b-a)>0),t9_hit=int(r.t9*(b-a)>0))


def run(out):
    subprocess.run(['sha256sum','--quiet','-c','LOCK.sha256'],cwd=HERE,check=True)
    locked=pd.read_csv(HERE/'locked.csv.gz')
    tables,rows=[],[]
    for (period,v,h),g in locked.groupby(['period','venue','h'],sort=False):
        for d in ((0,5) if period=='recent' else (0,2,5)):
            f=attach(g,period,v,h,d)
            rows.append(measure(f))
            tables.append(f)
    f=pd.concat(tables,ignore_index=True)
    s=pd.DataFrame(rows)
    tri=pd.DataFrame(runs(f))
    audit=pd.read_csv(io.BytesIO(subprocess.check_output(
        [sys.executable,'-B',str(HERE/'recount.py')]))).set_index(KEY)
    checked=s.merge(tri,on=['period','venue','delay'],validate='many_to_one').set_index(KEY)
    pd.testing.assert_frame_equal(checked[audit.columns].sort_index(),audit.sort_index(),check_dtype=False)
    assert len(audit)==48
    print('48 venue/horizon/delay counts verified')
    evt,annual=yearly()
    r=pd.DataFrame(receipts(f))
    episode=f[(f.delay==0)&f.t.between(SAMPLE,SAMPLE+4*STEP)].copy()
    assert len(episode)==30 and (episode.g2==1).all() and (episode.actual==-1).all()
    episode.insert(0,'beijing',pd.to_datetime(episode.t,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%H:%M'))
    month=f[(f.period=='90d')&(f.g2!=0)].assign(month=lambda z:z.utc_day.str[:7])
    m=month.groupby(['month','venue','h','delay'],as_index=False).agg(
        issued=('t','size'),net_hits=('delta','sum'),g2_net14=('g2_net14','mean'),t9_net14=('t9_net14','mean'))
    out.mkdir(exist_ok=False,parents=True)
    for name,frame in [('summary',s),('runs',tri),('episode',episode),('receipts',r),('monthly',m),('annual',annual)]:
        frame.to_csv(out/(name+'.csv'),index=False,float_format='%.8f')
    for name,frame in [('event_prices',evt),('ledger',f)]:
        frame.to_csv(out/(name+'.csv.gz'),index=False,float_format='%.8f',
                     compression={'method':'gzip','mtime':0,'compresslevel':5})
    print(s.query('h==30 and delay>0')[['period','venue','delay','fixed','broken','net_hits','spaced_delta','t9_net14','g2_net14']].round(4).to_string(index=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out',type=Path)
    run(parser.parse_args().out)
