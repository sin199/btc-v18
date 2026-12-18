"""Produce public tables. Work files stay in a fresh temporary directory."""
import argparse
from collections import defaultdict
from pathlib import Path
import subprocess
import sys
import tempfile

from grid import (D,END,HERE,N,PERIODS,ROOT,W,market,np,pd,read,rebuild,sent,utc)
from audit09 import SIDES,universe,match,alerts,metrics,stress
from neighbor import models
from timing09 import compare_times,context,controls,changes,group_calls

CANDIDATES = ('V20','Direction','NetOnly','Confirm','NoFlow')


def compare(k,period,base,a,name,resample=False):
    paired = base[['i','side','net_bp']].merge(a[['i','side','net_bp']] if len(a) else
             base.iloc[:0][['i','side','net_bp']],on='i',how='left',suffixes=('_old',''),validate='1:1')
    assert paired.net_bp.count()==len(a)
    skip = paired.side.isna()
    removed = paired.net_bp_old[skip]
    diff = paired.net_bp.fillna(0)-paired.net_bp_old
    report = dict(venue=k,period=period,policy=name,opportunities=len(base),issued=len(a),
                  flipped=sum(paired.side==-paired.side_old),avoided_loss=sum(removed<0),
                  forgone_win=sum(removed>0),old_bp=base.net_bp.mean(),
                  per_opportunity_bp=paired.net_bp.fillna(0).mean(),delta_bp=diff.mean())
    if name=='V20' or resample:
        start,end = PERIODS[period]
        n = (end-start)//D
        rng = np.random.default_rng(190909)
        days = (paired.i-start)//D
        size = np.bincount(days,minlength=n)
        sums = np.bincount(days,weights=diff,minlength=n)
        ids = rng.integers(n,size=(10000,(n+6)//7,1))
        draws = ((ids+np.arange(7))%n).reshape(10000,-1)[:,:n]
        counts = size[draws].sum(1)
        samples = sums[draws].sum(1)[counts>0]/counts[counts>0]
        report['lo'],report['hi'] = np.quantile(samples,[.0125,.9875])
        report['valid'] = len(samples)
    return report


def coverage(k,b,flow,z):
    np.testing.assert_allclose(b[:,:6],flow[:,:6],atol=1e-6,rtol=0)
    ix = np.arange(275*D,N-12)
    missing = np.setdiff1d(ix,z[(z['mode']=='Archive')&(z.period=='main')].i)
    raw = np.zeros(N,bool)
    if k=='bn':
        m,d = [read(ROOT/f) for f in ('micro.csv','depth.csv')]
        for x,cols in [(m,['bid','ask','bid1','ask1']),(d,['bid0','ask0','bid1','ask1'])]:
            raw |= ~np.isfinite(x[cols].to_numpy()).all(axis=1)
    bad = raw[ix]|raw[ix-3]
    np.testing.assert_array_equal(ix[bad],missing)
    usable = np.isfinite(flow[2*D:,-1])
    assert len(usable)==365*D
    return dict(venue=k,latest_year=len(usable),volume_ok=usable.sum(),missing_volume=sum(~usable),
                old_missing=len(missing),raw_gap=sum(raw[ix]),lag_only=sum(~raw[ix]&bad),
                first=utc(missing.min()) if len(missing) else '',last=utc(missing.max()) if len(missing) else '')


def cases(k,period,z,pred):
    data = {m:z[(z.period==period)&(z['mode']==m)].set_index('i') for m in ['Archive','Fill','Clean']}
    for name,frame in data.items():
        for prefix in ('price_',''):
            label = 'Price'+name if prefix else name
            yield label,frame,sent(frame,prefix),prefix,None
    frame = data['Clean']
    adaptive = frame.assign(cut=frame['rolling'])
    yield 'Rolling',adaptive,sent(adaptive),'',None
    anchor = sent(frame)
    for name in CANDIDATES:
        actions = {i:int(pred.at[i,name]) for i in anchor if pred.at[i,name]}
        yield name,frame,actions,'',anchor


def reference(k,period,policy,m,e):
    if period=='tail' or policy not in ('Archive','PriceArchive'):
        return
    side = m['side']
    price = policy.startswith('Price')
    code = 'Price' if price else ('Candidate' if period=='main' else 'Onset')
    if period=='main':
        src = read(W/'results/Onset/summary.csv').query('venue==@k and delay_s==15')
        if not side:
            ref = read(W/'results/Onset/events.csv').query('venue==@k and method==@code')
            for col in ['e','side','first','i']:
                np.testing.assert_equal(e[col].to_numpy(dtype=float,na_value=np.nan),ref[col].to_numpy())
    else:
        src = read(W/'earlier/summary.csv').query('k==@k and seg==0')
    row = src[(src.policy==code)&(src.side==side)].iloc[0]
    for field in ('sent','events','hits','early','unmatched','accuracy','net_bp'):
        np.testing.assert_allclose(m[field],row[field],atol=1e-9,rtol=0)


def evaluate(k,b,z,pred,tables):
    tables['predictions'].append(pred.reset_index().assign(venue=k))
    for period,(start,stop) in PERIODS.items():
        events = universe(b,start,stop)
        baseline,records = None,{}
        for name,g,d,prefix,clock in cases(k,period,z,pred):
            ev,hits,near = match(b,events,g,d,prefix,clock)
            a = alerts(b,d,g,hits,near,prefix)
            key = dict(venue=k,period=period,policy=name)
            for side in SIDES:
                m = metrics(a,ev,side)
                reference(k,period,name,m,ev)
                tables['summary'].append(dict(**key,**m))
            records[name] = (a,ev)
            if name in ('Archive','Fill','Clean','Rolling'):
                tables['limits'].append(context(k,period,name,g,d,a,ev,events))
            if name=='V20' and len(baseline):
                tables['controls'].append(controls(k,period,baseline,a))
            if name=='Clean':
                baseline = a
            if name in CANDIDATES and len(baseline):
                tables['paired'].append(compare(k,period,baseline,a,name))
            tables['events'].append(ev.assign(**key))
            if len(a):
                tables['calls'].append(a.assign(**key))
                tables['attribution'].extend(group_calls(k,period,name,a))
                for row in stress(b,a):
                    tables['stress'].append(dict(**key,**row))
            if name in ('Archive','Clean','V20','PriceClean','Rolling'):
                for seg,part in ev.groupby('seg'):
                    aa = a[a.seg==seg] if len(a) else a
                    for side in SIDES:
                        x = aa if not len(aa) or not side else aa[aa.side==side]
                        y = part if not side else part[part.side==side]
                        tables['segments'].append(dict(**key,seg=seg,side=side,sent=len(x),events=len(y),
                                 hits=y.i.count(),early=y.early.sum(),accuracy=x.correct.mean() if len(x) else np.nan,
                                 net_bp=x.net_bp.mean() if len(x) else np.nan))

        for old,new in [('Archive','Fill'),('Fill','Clean'),('Archive','Clean'),('Clean','Rolling')]:
            tables['changes'].append(changes(k,period,old+'-'+new,records[old],records[new]))
        tables['timing'].append(compare_times(k,period,records['Clean'],records['Rolling']))


def save(out,tables):
    out.mkdir(parents=True)
    for name,rows in tables.items():
        frame = pd.concat(rows,ignore_index=True) if isinstance(rows[0],pd.DataFrame) else pd.DataFrame(rows)
        for col in ('e','i','last_target'):
            if col in frame:
                frame[col] = frame[col].astype('Int64')
        ext = '.csv.gz' if name in ('calls','events') else '.csv'
        frame.to_csv(out/(name+ext),index=False,float_format='%.12g',
                     compression=dict(method='gzip',mtime=0) if ext.endswith('.gz') else None)


def opportunities(z):
    calls = {}
    for period in PERIODS:
        g = z[(z['mode']=='Clean')&(z.period==period)].set_index('i')
        d = sent(g)
        assert calls.keys().isdisjoint(d.keys())
        calls.update(d)
    return dict(sorted(calls.items()))


def run(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Enable assertions and choose a new directory')
    for root,manifest in [(HERE,'INPUTS.sha256'),(ROOT,'CHECKSUMS'),(W,'INPUTS.sha256'),(W,'SHA256SUMS')]:
        subprocess.run(['sha256sum','--quiet','-c',manifest],cwd=root,check=True)
    tables = defaultdict(list)
    with tempfile.TemporaryDirectory() as folder:
        temp = Path(folder)
        subprocess.run([sys.executable,'-B',str(HERE/'flows.py'),str(temp/'flow.npz')],check=True)
        rebuild(temp/'scores')
        tables['folds'].append(read(temp/'scores/folds.csv'))
        with np.load(temp/'flow.npz') as tape:
            for k in ('bn','okx'):
                b,*_ = market(k)
                z = pd.read_pickle(temp/'scores'/(k+'.pkl'))
                tables['coverage'].append(coverage(k,b,tape[k],z))
                pred = models(b,tape[k][:,-1],opportunities(z))
                evaluate(k,b,z,pred,tables)
                print('evaluated',k,flush=True)
    save(out,tables)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    run(p.parse_args().output.resolve())
