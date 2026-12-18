"""Post-result diagnostics. Retain all frozen forecasts, original signs and thresholds."""
import argparse
from pathlib import Path
from collections import defaultdict
from market import np,pd,read_csv,old,D,check
from predict import GATES,TIMED
from study import write


def concentration(t,k,m,a,g):
    day = a.i.values//D-275
    net = a.net_bp.values
    totals = np.bincount(day,weights=net,minlength=90)
    counts = np.bincount(day,minlength=90)
    starts = np.random.default_rng(190507).integers(90,size=(10000,13,1))
    block = ((starts+np.arange(7))%90).reshape(10000,91)[:,:90]
    n = counts[block].sum(1)
    mu = totals[block].sum(1)[n>0]/n[n>0]
    lo,hi = np.quantile(mu,[.0125,.9875])
    deleted = []
    for j in range(84):
        remain = net[(day<j)|(day>=j+7)]
        deleted.append(remain.mean() if len(remain) else np.nan)
        t['leave_week'].append(dict(venue=k,method=m,omit_start=275+j,n=len(remain),mean=deleted[-1]))
    ranked = np.sort(net)
    trim = int(np.ceil(.01*len(a)))
    long,short = (old.net(a.entry,a.finish,s) for s in (1,-1))
    col = 'Impact' if m=='TimeNet' else m.replace('Gate','').replace('Time','')
    scores = g.loc[a.i,[col+'Long',col+'Short']].to_numpy()
    np.testing.assert_allclose(np.where(a.s>0,long,short),net,atol=1e-8)
    np.testing.assert_array_equal(np.sign(scores[:,0]-scores[:,1]),a.s)
    t['robustness'].append(dict(venue=k,method=m,n=len(a),pred=scores.max(1).mean(),actual=net.mean(),
        right=a.right.mean(),delayed=a.delayed.mean(),positive=sum(net>0),negative=sum(net<0),
        mean_win=net[net>0].mean(),mean_loss=net[net<0].mean(),long=long.mean(),short=short.mean(),
        random=(long+short).mean()/2,lo=lo,hi=hi,valid=len(mu),best=ranked[-1],
        omit_best=ranked[:-1].mean(),trim=trim,omit_top_pct=ranked[:-trim].mean(),
        min_week=np.nanmin(deleted),max_week=np.nanmax(deleted)))


def filters(table,k,phase,m,g,all_calls,taken):
    if not len(all_calls):
        assert not len(taken)
        return
    x = all_calls.copy()
    x['keep'] = x.i.isin(taken.i)
    col = m.removesuffix('Gate')
    expected = g.loc[x.i,[col+'Long',col+'Short']].max(axis=1).values
    np.testing.assert_array_equal(expected>0,x.keep)
    np.testing.assert_array_equal(x.loc[x.keep,'i'],taken.i)
    np.testing.assert_array_equal(x.loc[x.keep,'s'],taken.s)
    np.testing.assert_allclose(x.loc[x.keep,'net_bp'],taken.net_bp)
    group = ['seg','s','high']
    x['reference'] = x.groupby(group).net_bp.transform('mean')
    observed = x.loc[x.keep,'net_bp'].sum()
    matched = x.loc[x.keep,'reference'].sum()
    table['selection'].append(dict(venue=k,phase=phase,method=m,n=len(x),kept=x.keep.sum(),
        kept_pred=expected[x.keep].mean(),kept_net=taken.net_bp.mean(),
        skipped_pred=expected[~x.keep].mean(),skipped_net=x.loc[~x.keep,'net_bp'].mean(),
        no_filter=x.net_bp.mean(),per_call=observed/len(x),stratified=matched/len(x),
        over_matched=(observed-matched)/len(x)))
    for (d,s,h),z in x.groupby(group):
        table['strata'].append(dict(venue=k,phase=phase,method=m,seg=d,side=s,high=h,n=len(z),
                   kept=sum(z.keep),observed=z.loc[z.keep,'net_bp'].sum(),expected=sum(z.keep)*z.net_bp.mean()))


def switches(table,k,pairs):
    masks = dict(all=np.ones(len(pairs),bool),first=pairs.day<320,last=pairs.day>=320)
    for d in (275,305,335):
        masks[str(d)] = pairs.day.between(d,d+29)
    for label,mask in masks.items():
        diff = pairs.loc[mask,'diff']
        changed = diff[pairs.loc[mask,'changed']]
        table['switches'].append(dict(venue=k,period=label,n=len(diff),changed=len(changed),
                     improved=sum(changed>0),worse=sum(changed<0),gain=changed[changed>0].mean(),
                     loss=changed[changed<0].mean(),per_switch=changed.mean(),per_original=diff.mean()))


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    check()
    decisions,alerts = [read_csv(folder/(n+'.csv.gz')) for n in ('decisions','alerts')]
    pairs = read_csv(folder/'paired.csv')
    table = defaultdict(list)
    for k in ('bn','okx'):
        switches(table,k,pairs[pairs.venue==k])
        for phase,g in decisions[(decisions.venue==k)&decisions.ready].groupby('phase'):
            grid = g.set_index('i')
            a = alerts[(alerts.venue==k)&(alerts.phase==phase)]
            for m in GATES+TIMED:
                subset = a[a.method==m]
                if phase=='main':
                    concentration(table,k,m,subset,grid)
                if m in GATES:
                    filters(table,k,phase,m,grid,a[a.method==m.removesuffix('Gate')],subset)
    write(out,table)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    main(args.folder,args.output)
