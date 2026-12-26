"""Event-time recheck of every delay. No imports from the primary sensitivity implementation."""
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from spot.verify_score import close

HERE = Path(__file__).resolve().parent
S = HERE.parent
R = HERE/'results'
D = np.arange(180,361)


def prices(cache, loc, f, span):
    times = (f.index if span==2220 else pd.read_csv(loc/'locked/inputs.csv').t)
    expected = pd.read_csv(loc/'rollup.csv').query("kind=='perp'").set_index('date')
    need = defaultdict(list)
    for t in times:
        for start in range(t//1000//86400,(t//1000+span-1)//86400+1):
            date = str(datetime.fromtimestamp(86400*start,timezone.utc).date())
            a,b = max(t//1000,86400*start),min(t//1000+span,86400*(start+1))
            need[date].append((t,a,b))
    assert sorted(need)==list(expected.index)
    band = defaultdict(list)
    for day, parts in need.items():
        block = np.load(cache/('perp-'+day+'.npy'),allow_pickle=False)
        assert sha256(block.tobytes()).hexdigest()==expected.at[day,'array_sha256']
        offset = 0
        for t,a,b in parts:
            if t in f.index:
                data = block[offset:offset+b-a]
                # Each active second supplies its first actual execution; no synthetic fill.
                band[t].append(data[:,[0,1,9,10,11,12]])
            offset += b-a
        assert offset==len(block)
    assert sorted(band)==list(f.index)
    refs = defaultdict(list)
    for t in sorted(band):
        ix = np.concatenate(band[t])
        for c,label in [(0,'any'),(2,'buy'),(4,'sell')]:
            tape = ix[ix[:,c]!=0,c:c+2]
            time = tape[:,0]
            assert (np.diff(time)>0).all()
            for side,lag in [('in',0),('out',1800)]:
                wanted = t+1000*(D+lag)
                j = np.searchsorted(time,wanted)
                near = np.minimum(len(time)-1,j)
                price = np.where((j<len(time)) & (time[near]<wanted+10000),tape[near,1],0)
                refs[side+'_'+label].append(price)
    return {k:np.array(arr,dtype='<i8') for k,arr in refs.items()}


def families(f):
    s = np.sign(f.G.values)
    out = {k:(np.sign(f[k].values),np.ones(len(f),bool)) for k in ('G','A','B')}
    mask = (s<0)&(f.B.values>0)&(f.usable.values==1)
    out['F'] = s,mask
    if 'F' in f:
        np.testing.assert_array_equal(mask,f.F)
        out['short_rest'] = s,(s<0)&(f.usable.values==1)&~mask
    else:
        for k in ['G','A','B']:
            out[k+'_on_B'] = out[k][0],f.B_keep.values>0
    return out


def delays(t,waves):
    result = {}
    for shift in [0,59]:
        a = np.zeros((len(t),181),int)
        for w in waves.itertuples():
            boundary = w.touch//1000+shift
            # 300 <= touch - T - lag <= 1800.
            j = np.searchsorted(t//1000,boundary-2160)
            if j==len(t):
                continue
            delta = boundary-t[j]//1000
            valid = (D>=delta-1800)&(D<=delta-300)
            assert not a[j,valid].any()
            a[j,valid] = w.side
        result[shift]=a
    return result


def audit(cache, name, waves):
    arm = pd.read_csv(S/('quality' if name=='hour' else 'transfer')/'locked/decisions.csv').set_index('t')
    h = name=='hour'
    source = S/('prints' if h else 'transfer')
    p = prices(cache,source,arm,2170 if h else 2220)
    notice = delays(arm.index.values,waves)
    q = pd.read_csv(source/'results'/('quote.csv.gz' if h else 'quotes.csv.gz'))
    fee = q[q.lag==180].set_index('t').loc[arm.index,'funding_usdt'].values
    ref = pd.read_csv(R/'digests.csv')
    for row in ref[ref.clock==name].itertuples():
        assert p[row.field].shape==(row.rows,row.columns)
        assert sha256(p[row.field].tobytes()).hexdigest()==row.sha256
    rows = pd.read_csv(R/'rows.csv.gz')
    trace = pd.read_csv(R/'trace.csv.gz')
    summary = pd.read_csv(R/'summary.csv')
    counted = 0
    for k,(side,mask) in families(arm).items():
        t = arm.index.values[mask]
        s = side[mask,None]
        for method in ('any','side'):
            def select(frame):
                return frame[(frame.clock==name)&(frame.reference==method)&(frame.model==k)]
            l,r,z = map(select,(rows,trace,summary))
            np.testing.assert_array_equal(l.t,t)
            np.testing.assert_array_equal(l.sign,s.ravel())
            np.testing.assert_array_equal(r.lag,D)
            a = p['in_any'][mask] if method=='any' else np.where(s>0,p['in_buy'][mask],p['in_sell'][mask])
            b = p['out_any'][mask] if method=='any' else np.where(s>0,p['out_sell'][mask],p['out_buy'][mask])
            valid = (a>0) & (b>0) & (s!=0)
            np.testing.assert_array_equal(l.missing,(~valid).sum(1))
            np.testing.assert_array_equal(r.missing,(~valid).sum(0))
            win = valid & (np.sign(b-a)==s)
            denom = np.where(valid,a,np.nan)
            net = (s*(b-a)*10000 - 1.e6*s*fee[mask,None] - 7*(a+b))/denom
            stress = net-8*(a+b)/denom
            np.testing.assert_array_equal(l.correct_seconds,win.sum(1))
            np.testing.assert_array_equal(l.right180,win[:,0])
            np.testing.assert_array_equal(l.right360,win[:,-1])
            np.testing.assert_array_equal(l.transitions,np.count_nonzero(np.diff(win.astype(int),axis=1),axis=1))
            close(l.mean_net_bp,np.nanmean(net,axis=1))
            close(r.net_bp,np.nanmean(net,axis=0))
            close(r.stress_bp,np.nanmean(stress,axis=0))
            np.testing.assert_array_equal(r.right,win.sum(0))
            assert (r.n==len(s)).all()
            for delay,seen in notice.items():
                predicted = s*seen[mask]
                yes,no = (predicted==1).sum(0),(predicted==-1).sum(0)
                np.testing.assert_array_equal(yes,r['aligned'+str(delay)])
                np.testing.assert_array_equal(no,r['opposite'+str(delay)])
                np.testing.assert_array_equal(len(waves)-yes-no,r['miss'+str(delay)])
            for item in z.itertuples():
                direction = {'all':0,'long':1,'short':-1}[item.side]
                m = s.ravel()==direction if direction else np.ones(len(s),bool)
                n = int(sum(m))
                score = win[m]
                steps = score.sum(1)
                success = score.sum(0)
                end = score[:,0].astype(int)+score[:,-1]
                assert n==item.n and item.missing==int((~valid[m]).sum())
                assert (item.first,item.last,item.all_lags,item.endpoints,item.both_but_fail,
                        item.neither_but_hit,item.never,item.mixed,item.worst,item.best) == (
                    success[0],success[-1],sum(steps==181),sum(end==2),sum((end==2)&(steps<181)),
                    sum((end==0)&(steps>0)),sum(steps==0),sum((steps>0)&(steps<181)),min(success),max(success))
                ideal = np.partition(steps,n-480)[n-480:].mean()/181 if n>=480 else np.nan
                close([item.per_month,item.average,item.net_bp,item.stress_bp,item.oracle480],
                      [n/24,success.mean()/n,np.nanmean(net[m]),np.nanmean(stress[m]),ideal])
                counted+=1
    assert (summary.clock==name).sum()==counted
    return dict(alerts=len(arm),price_pairs=3*181*len(arm),seconds_per_alert=181,
                detail=int((rows.clock==name).sum()),trace_rows=int((trace.clock==name).sum()),groups=counted)


def run(cache1,cache2,out):
    if not __debug__:
        raise RuntimeError('assertions disabled')
    for k in ['JITTER_CODE','JITTER_RESULTS']:
        for line in (S/(k+'.sha256')).read_text().splitlines():
            h,path = line.split()
            assert sha256((S/path).read_bytes()).hexdigest()==h
    waves = pd.read_csv(S.parent/'observed/primary_waves.csv.gz').query('touch>=1733011200000')
    assert len(waves)==10314
    result = {'hour':audit(cache1,'hour',waves),'quarter':audit(cache2,'quarter',waves)}
    with out.open('x') as f:
        json.dump(result,f,indent=2,sort_keys=True)
        f.write('\n')
    print(result)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
