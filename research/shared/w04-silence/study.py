"""Historical W04 replay. Computes silent-window diagnostics only after issuing alerts."""
from collections import defaultdict
import argparse
from pathlib import Path
from signals import (np,pd,prior,old,N,D,W03,HERE,PERIODS,METHODS,SIDES,inputs_check,
                     matrix,bars,reference,issue,labels)
from run import measure,log_method,divide
from sklearn.metrics import average_precision_score,roc_auc_score
from breakout import breakouts,short_audit


def f1(a,e):
    return divide(2*e.early.sum(),len(a)+len(e))


def evaluate(table,k,phase,b,grid,cash,gap):
    start,end,days = PERIODS[phase]
    universe = [t for t in old.targets(b[:,4],b[:,1],end*D) if t[0]>=start*D+12]
    results = {}
    for m in ['Neutral',*METHODS,*[m+'_add' for m in METHODS]]:
        a,e = measure(b,grid,m,universe,cash)
        a.loc[(gap[a.i+13]-gap[a.i+2])>0,'funded_bp'] = np.nan
        a['added'] = a.i.isin(grid.index[grid.Neutral==0])
        tag = dict(venue=k,phase=phase,method=m)
        log_method(b,a,e,table,tag,days if phase!='extra' else [366])
        results[m] = a,e
        for r in table['summary'][-3:]:
            sub = a if r['side']=='all' else a[a.s==(1 if r['side']=='long' else -1)]
            r['n_funded'] = sub.funded_bp.count()
            r['net_positive'] = (sub.net_bp>0).mean()
            r['early_f1'] = divide(2*r['early'],r['n']+r['events'])
    orig,base = results['Neutral']
    eligible = set(grid.index[grid.silent])
    rescue = np.array([any(j in eligible and j<=first-2 for j in window)
                       for _,_,first,window in universe])
    for m in METHODS:
        a,e = results[m]
        extra,add_ev = results[m+'_add']
        assert np.array_equal(a.loc[a.added,'i'],extra.i)
        win = e.early&~base.early
        loss = base.early&~e.early
        false_delta = (~a.hit).sum()-(~orig.hit).sum()
        added = int(win.sum()-loss.sum())
        overlap = pd.DataFrame(dict(e=e.e,d=e.d,base_i=base.i,merged_i=e.i,added_i=add_ev.i,
               silent_possible=rescue,base_hit=base.hit,base_early=base.early,
               merged_hit=e.hit,merged_early=e.early,added_hit=add_ev.hit,added_early=add_ev.early))
        table['overlap'].append(overlap.assign(venue=k,phase=phase,method=m))
        table['changes'].append(dict(venue=k,phase=phase,method=m,
            silent_rows=grid.silent.sum(),additions=len(extra),suppressed=(~orig.i.isin(a.i)).sum(),
            supplemental_false=(~extra.hit).sum(),delta_false=false_delta,
            eligible_misses=(~base.early&rescue).sum(),recovered=(win&~base.hit).sum(),
            upgraded=(win&base.hit).sum(),duplicate=(add_ev.early&base.early).sum(),
            lost_early=loss.sum(),net_early=added,
            new_hits=(e.hit&~base.hit).sum(),lost_hits=(base.hit&~e.hit).sum(),
            false_per_net_early=divide(false_delta,added) if added>0 else np.nan))
    return results


def bootstrap(table,k,results):
    rows = []
    for key in ['Neutral','Split']:
        a,e = results[key]
        nc = np.bincount(a.i.values//D-275,minlength=90)
        ne = np.bincount(e.e.values//D-275,minlength=90)
        hits = np.bincount(e.e[e.early].values//D-275,minlength=90)
        rows.append(np.column_stack([nc,ne,hits]))
    daily = np.hstack(rows)
    table['daily'].append(pd.DataFrame(daily,columns=[
        'base_n','base_events','base_early','split_n','split_events','split_early'
        ]).assign(venue=k,day=np.arange(275,365)))
    starts = np.random.default_rng(190404).integers(0,90,(10000,13,1))
    draw = ((starts+np.arange(7))%90).reshape(10000,-1)[:,:90]
    a,b,c,d,e,f = daily[draw].sum(1).T
    valid = ((a+b)>0)&((d+e)>0)
    diff = 2*f[valid]/(d+e)[valid]-2*c[valid]/(a+b)[valid]
    lo,hi = np.quantile(diff,[.0125,.9875])
    orig,base = results['Neutral']
    new,merged = results['Split']
    flags = dict(significant=len(diff)>=9900 and lo>0,more_early=merged.early.sum()>base.early.sum(),
                 coverage=merged.hit.sum()>=base.hit.sum(),false_rate=(~new.hit).mean()<=(~orig.hit).mean())
    table['tests'].append(dict(venue=k,base=f1(orig,base),split=f1(new,merged),
                      delta=f1(new,merged)-f1(orig,base),lo=lo,hi=hi,valid=len(diff),
                      **flags,passed=all(flags.values()),positive=new.net_bp.mean()>0))


def assess_forecasts(table,k,phase,b,g):
    event,slots = labels(b)
    pool = g[g.silent]
    for seg in [0,*pool.seg.unique()]:
        z = pool if seg==0 else pool[pool.seg==seg]
        for method,side in [('Event',''),('Vol',''),('VolTree',''),
                            ('Split','L'),('Split','S'),('Direct','L'),('Direct','S')]:
            p = z[method+side].values
            y = event[z.i] if not side else slots[z.i,int(side=='S')]
            two = len(np.unique(y))==2
            table['quality'].append(dict(venue=k,phase=phase,seg=seg,method=method,side=side or 'any',
                n=len(z),events=y.sum(),observed=y.mean(),predicted=p.mean(),brier=np.mean((p-y)**2),
                auc=roc_auc_score(y,p) if two else np.nan,ap=average_precision_score(y,p) if two else np.nan))


def write(out,table):
    out.mkdir(parents=True)
    for name,rows in table.items():
        df = pd.DataFrame(rows) if isinstance(rows[0],dict) else pd.concat(rows,ignore_index=True)
        gz = name in ('predictions','calibration','alerts','events','overlap','breaks')
        df.to_csv(out/(name+('.csv.gz' if gz else '.csv')),index=False,float_format='%.17g',
                  compression={'method':'gzip','mtime':0} if gz else None)


def main(out):
    if out.exists():
        raise FileExistsError('Use a fresh directory')
    inputs_check()
    bank = pd.read_csv(W03/'results/paths.csv.gz')
    table = defaultdict(list)
    for k in ['bn','okx']:
        b = bars(k)
        cash,gap = prior.funding(k,len(b))
        mat = matrix(b)
        ref = reference(k,bank)
        for phase,(start,end,days) in PERIODS.items():
            print(k,phase,flush=True)
            trace,cal,meta = issue(k,b,ref,phase,mat)
            table['folds'].extend(meta)
            table['calibration'].append(cal.assign(venue=k,phase=phase))
            g = trace.loc[trace.i>=start*D].copy()
            if phase=='extra':
                g['seg'] = 366
            grid = g.set_index('i',drop=False)
            grid.index.name = None
            trace = grid.drop(columns='i').reindex(range(start*D,end*D-12))
            trace.index.name = 'i'
            trace['ready'] = trace.Neutral.notna()
            table['predictions'].append(trace.reset_index().assign(venue=k,phase=phase))
            results = evaluate(table,k,phase,b,grid,cash,gap)
            assess_forecasts(table,k,phase,b[:end*D],grid)
            if phase=='main':
                bootstrap(table,k,results)
            if phase!='extra':
                breakouts(table,k,phase,b,grid,cash,gap,mat[0])
        short_audit(table,k,b,mat[0])
    write(out,table)
    print(pd.DataFrame(table['tests']).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args().output)
