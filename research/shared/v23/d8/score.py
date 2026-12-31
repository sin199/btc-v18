"""Score only versioned D8 votes. Historical proxies, never send a prediction."""
from predict import HERE, H, STEP, tape_for, np, pd
from pricing import prices
from engine import amount
from pathlib import Path
import argparse
import subprocess
import sys
from io import StringIO

MODELS = ('g2','d8','r','m')
SLOT_DAY = 86400000
INCIDENT = int(pd.Timestamp('2026-12-31T16:50+08:00').timestamp()*1000)


def spacing(t, votes, h):
    out = np.zeros(len(votes),bool)
    until = 0
    for k in np.flatnonzero(votes):
        if t[k]>=until:
            until = t[k]+h*60000
            out[k]=True
    return out


def ci(day, change, valid):
    # Calendar-day cluster resampling preserves within-day label overlaps.
    n = np.bincount(day,weights=valid)
    delta = np.bincount(day,weights=change)
    rng = np.random.default_rng(238)
    ids = rng.integers(0,len(n),size=(5000,len(n)))
    return np.quantile(100*delta[ids].sum(axis=1)/n[ids].sum(axis=1),[.025,.975])


def streaks(mask):
    edges = np.flatnonzero(np.diff(np.r_[0,mask,0]))
    size = edges[1::2]-edges[::2]
    return int(size.max(initial=0)),int((size>=3).sum()),int(size[size>=3].sum())


def triple(f):
    out=[]
    for (period,venue,delay),g in f.groupby(['period','venue','delay'],sort=False):
        side = g.pivot(index='t',columns='h',values='actual')
        assert np.all(np.diff(side.index)==STEP)
        for model in MODELS:
            vote = g.pivot(index='t',columns='h',values=model)
            issued = (vote!=0).all(axis=1) & side.notna().all(axis=1)
            all_wrong = issued & ((vote*side)<=0).all(axis=1)
            all_right = issued & ((vote*side)>0).all(axis=1)
            worst,clusters,rows = streaks(all_wrong.to_numpy())
            out.append(dict(period=period,venue=venue,delay=delay,model=model,
                            slots=len(side),all_active=issued.sum(),all_wrong=all_wrong.sum(),
                            all_right=all_right.sum(),longest=worst,runs3=clusters,rows3=rows))
    return pd.DataFrame(out)


def quantify(f, key, days):
    period,venue,h,d = key
    g = f.g2.to_numpy()
    t = f.t.to_numpy()
    y = f.actual.to_numpy()
    available = np.isfinite(y)
    right = y*g>0
    base = available & (g!=0)
    same_grid = spacing(t,g,h)
    for model in MODELS:
        s = f[model].to_numpy()
        on = available & (s!=0)
        hit = y*s>0
        blocked = base & (s==0)
        fixed = hit & ~right
        broken = on & ~hit & right
        assert hit.sum() == right.sum()+fixed.sum()-broken.sum()-(blocked&right).sum()
        keep = on & same_grid
        sparse = on & spacing(t,s,h)
        n = on.sum()
        row = dict(period=period,venue=venue,h=h,delay=d,model=model,slots=len(y),
                   issued=(s!=0).sum(),n=n,hits=hit.sum(),fixed=fixed.sum(),broken=broken.sum(),
                   blocked_wrong=(blocked&~right).sum(),blocked_right=(blocked&right).sum(),
                   coverage=(s!=0).mean(),accuracy=hit.sum()/n,flat=(on & (y==0)).sum(),
                   long_n=(on & (s>0)).sum(),short_n=(on & (s<0)).sum(),
                   up=(on & (y>0)).sum(),down=(on & (y<0)).sum(),
                   up_hits=(hit & (s>0)).sum(),down_hits=(hit & (s<0)).sum(),
                   up_recall=hit[y>0].sum()/(on & (y>0)).sum(),down_recall=hit[y<0].sum()/(on & (y<0)).sum(),
                   spaced_n=sparse.sum(),spaced_hits=(hit & sparse).sum(),
                   paired_spaced_n=keep.sum(),paired_spaced_delta=(hit & keep).sum()-(right & keep).sum())
        if period=='90d':
            day = (t-STEP)//SLOT_DAY
            day -= day[0]
            assert day[-1]==89
            diff = fixed.astype(int)-broken.astype(int)
            if model != 'm':
                row['delta_low_pp'],row['delta_high_pp'] = ci(day,diff,base)
            for bp,fee,slip in [(14,5,2),(30,10,5)]:
                net = amount(f.entry.to_numpy(),f.exit_px.to_numpy(),s,fee,slip) - s*f.fund_bp.to_numpy()
                row['net'+str(bp)] = net[on].mean()
                row['spaced_net'+str(bp)] = net[sparse].mean()
                if bp==14:
                    curve = np.cumsum(np.r_[0.,net[sparse]])
                    row['spaced_dd_bp'] = (np.maximum.accumulate(curve)-curve).max()
            days.append(pd.DataFrame(dict(venue=venue,h=h,delay=d,model=model,
                        utc=pd.to_datetime(t-STEP,unit='ms',utc=True).date,
                        n=on,hits=hit,fixed=fixed,broken=broken,
                        dropped_right=(blocked&right),dropped_wrong=(blocked&~right)))
                        .groupby(['venue','h','delay','model','utc'],as_index=False).sum())
        yield row


def mark(locked):
    refs = pd.read_csv(HERE.parent/'d6'/'G2.csv').query("sample=='all'").set_index(['period','venue','minutes'])
    for (period,venue,h),g in locked.groupby(['period','venue','h'],sort=False):
        tape,start = tape_for(venue,period)
        ix = np.arange(start,len(tape)-H)
        p = tape.close.to_numpy()[ix]
        q = tape.close.to_numpy()[ix+h//5]
        np.testing.assert_allclose(g.close,p,rtol=0,atol=1e-9)
        if period!='incident':
            ref = refs.loc[('90d' if period=='90d' else 'dec18-28',venue,h)]
            assert ((q-p)*g.g2.to_numpy()>0).sum()==ref.g2_hits
        for d in ((0,2,5) if period=='90d' else (0,)):
            if period=='90d':
                a = prices(venue,g.t.to_numpy(),h,d)
                if not d:
                    np.testing.assert_array_equal(p,a.entry)
                    np.testing.assert_array_equal(q,a.exit_px)
                assert (a.reason!='').sum()==int(d>0 and h==60)
            else:
                a = pd.DataFrame(dict(entry=p,exit_px=q,fund_bp=np.nan,reason=''))
            f = pd.concat([g.reset_index(drop=True),a],axis=1)
            f['delay'] = d
            f['actual'] = np.sign(f.exit_px-f.entry)
            if period=='90d':
                f = f.iloc[H:].reset_index(drop=True)
            yield f


def verify(summary):
    raw = subprocess.check_output([sys.executable,'-B',str(HERE/'recount.py')],text=True)
    actual = pd.read_csv(StringIO(raw))
    keys = ['venue','h','delay','model']
    a = actual.set_index(keys).sort_index()
    b = summary.loc[summary.period=='90d'].set_index(keys).sort_index()
    assert len(b)==len(a)==72 and b.index.equals(a.index)
    for key in a:
        np.testing.assert_allclose(a[key],b[key],rtol=0,atol=5.01e-7 if key.startswith('net') else 0)
    print('Independent count, flips, missed opportunities, funding and both costs matched all 72 rows.')


def run(out):
    subprocess.run(['sha256sum','--quiet','-c','LOCK.sha256'],check=True,cwd=HERE)
    locked = pd.read_csv(HERE/'locked.csv.gz')
    f = pd.concat(mark(locked),ignore_index=True)
    days = []
    stats = pd.DataFrame([r for key,g in f.groupby(['period','venue','h','delay'],sort=False)
                          for r in quantify(g,key,days)])
    verify(stats)
    out.mkdir(parents=True,exist_ok=False)
    stats.to_csv(out/'summary.csv',index=False,float_format='%.8f')
    pd.concat(days).to_csv(out/'daily.csv',index=False)
    tri = triple(f)
    tri.to_csv(out/'triple.csv',index=False)
    burst = f[f.t.between(INCIDENT,INCIDENT+4*STEP)].copy()
    assert len(burst)==30 and (burst.g2==1).all() and (burst.actual==-1).all()
    burst.insert(0,'beijing',pd.to_datetime(burst.t,unit='ms',utc=True).dt.tz_convert('Asia/Shanghai').dt.strftime('%H:%M'))
    burst.to_csv(out/'episode.csv',index=False,float_format='%.8f')
    # One common pricing ledger per slot for all candidates. Side zero means no call.
    f[['period','venue','t','h','delay','entry','exit_px','fund_bp','reason','actual',
       'g2','d8','r','m']].to_csv(out/'paired.csv.gz',index=False,float_format='%.10f',
                                compression={'method':'gzip','mtime':0})
    print(stats.query("period=='90d' and h==30 and delay>0")[[
        'venue','delay','model','n','hits','fixed','broken','blocked_wrong','blocked_right','net14']].to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
