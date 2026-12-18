"""Issue forecasts first, then match events, inspect costs and compare fixed opportunities."""
import argparse
from collections import defaultdict
from pathlib import Path

from market import np,pd,prior,market,baseline,phases,old,D,N,check
from absorption import design,LEVELS
from predict import METHODS,FIXED,GATES,TIMED,CLOCKS,issue,labels
from run import measure,log_method,divide
from sklearn.metrics import average_precision_score,roc_auc_score


def quality(table,k,phase,b,g):
    y = labels(b)
    for d in [0,*g.seg.unique()]:
        z = g if not d else g[g.seg==d]
        for level in CLOCKS:
            for j,task in enumerate(('Event','Early')):
                obs = y[z.i,j]
                p = z[level+task].values
                ok = len(np.unique(obs))==2
                table['quality'].append(dict(venue=k,phase=phase,seg=d,model=level,target=task,n=len(z),
                    positives=obs.sum(),rate=obs.mean(),forecast=p.mean(),brier=((p-obs)**2).mean(),
                    auc=roc_auc_score(obs,p) if ok else np.nan,ap=average_precision_score(obs,p) if ok else np.nan))
        for sample,q in [('grid',z),('fixed',z[z.Neutral!=0])]:
            if not len(q):
                continue
            i = q.i.values
            gross = (b[i+12,4]/b[i+2,1]-1)*1e4
            for model in LEVELS:
                up,down = [q[model+suffix].values for suffix in ('Up','Down')]
                mu = up-down
                expected = q[[model+'Long',model+'Short']].to_numpy()
                side = np.sign(expected[:,0]-expected[:,1])
                ties = side==0
                if sample=='fixed':
                    side = np.where(ties,q.Neutral,side)
                    np.testing.assert_array_equal(side,q[model])
                active = side!=0
                table['payoff'].append(dict(venue=k,phase=phase,seg=d,sample=sample,model=model,n=len(i),
                    pred_up=up.mean(),pred_down=down.mean(),real_up=np.maximum(gross,0).mean(),
                    real_down=np.maximum(-gross,0).mean(),pred_abs=(up+down).mean(),real_abs=abs(gross).mean(),
                    mae=abs(gross-mu).mean(),zero_mae=abs(gross).mean(),rmse=np.sqrt(((gross-mu)**2).mean()),
                    zero_rmse=np.sqrt((gross**2).mean()),ties=ties.sum(),active=active.sum(),
                    delayed=divide((side*gross>0).sum(),active.sum()),
                    expected_net=np.where(active,expected.max(1),0.).mean(),
                    actual_net=np.where(active,old.net(b[i+2,1],b[i+12,4],side),0.).mean()))


def evaluate(table,k,phase,b,g,cash,gap):
    start,end,days = phases(k)[phase]
    universe = [r for r in old.targets(b[:,4],b[:,1],end) if r[0]>=start+12]
    fixed = g[g.Neutral!=0]
    ledgers = {}
    for m in METHODS:
        a,e = measure(b,g,m,universe,cash)
        a.loc[gap[a.i+13]>gap[a.i+2],'funded_bp'] = np.nan
        tag = dict(venue=k,phase=phase,method=m)
        a['stall'] = g.loc[a.i,'stall'].values
        a['cvd'] = g.loc[a.i,'cvd'].values
        a['with_stall'] = np.sign(a.stall)*a.s
        log_method(b,a,e,table,tag,days)
        ledgers[m] = a,e
        for rec,s in zip(table['summary'][-3:],(0,1,-1),strict=True):
            part = a[a.s==s] if s else a
            rec.update(net_positive=(part.net_bp>0).mean(),funded_n=part.funded_bp.count(),
                       early_f1=divide(2*rec['early'],rec['events']+rec['n']))
        for v in (-1,0,1):
            z = a[a.with_stall==v]
            table['stall'].append(dict(**tag,aligned=v,n=len(z),early=z.early.sum(),hits=z.hit.sum(),
                 right=z.right.mean(),delayed=z.delayed.mean(),net_bp=z.net_bp.mean()))
        if m in FIXED:
            np.testing.assert_array_equal(a.i,fixed.i)
        if m not in TIMED:
            assert a.i.isin(fixed.i).all()
            table['opportunities'].append(dict(**tag,original=len(fixed),taken=len(a),
                    per_original=divide(a.net_bp.sum(),len(fixed)),per_taken=a.net_bp.mean(),
                    gross_positive=a.loc[a.gross_bp>0,'gross_bp'].mean(),
                    gross_nonpositive=a.loc[a.gross_bp<=0,'gross_bp'].mean()))
        orig,ref = ledgers['Neutral']
        table['changes'].append(dict(**tag,new=len(set(a.i)-set(orig.i)),removed=len(set(orig.i)-set(a.i)),
            reversed=(a.set_index('i').s*orig.set_index('i').s<0).sum(),
            new_hits=(e.hit&~ref.hit).sum(),lost_hits=(ref.hit&~e.hit).sum(),
            new_early=(e.early&~ref.early).sum(),lost_early=(ref.early&~e.early).sum(),
            net_false=(~a.hit).sum()-(~orig.hit).sum()))
    return ledgers


def primary(table,k,phases_out):
    def ledger(phase,name):
        return phases_out[phase][name][0]
    f,a = (ledger('main',m) for m in ('Flow','Impact'))
    np.testing.assert_array_equal(a.i,f.i)
    earlier = ledger('earlier','Impact').net_bp.mean()-ledger('earlier','Flow').net_bp.mean()
    info = pd.DataFrame(dict(i=a.i,day=a.i//D,flow=f.s,impact=a.s,flow_net=f.net_bp,impact_net=a.net_bp,
                   diff=a.net_bp-f.net_bp,changed=f.s!=a.s)).assign(venue=k)
    table['paired'].append(info)
    daily = info.groupby('day')['diff'].agg(['sum','size']).reindex(range(275,365),fill_value=0)
    starts = np.random.default_rng(190506).integers(0,90,(10000,13,1))
    ix = ((starts+np.arange(7))%90).reshape(10000,-1)[:,:90]
    total,n = daily.values[ix].sum(1).T
    delta = total[n>0]/n[n>0]
    lo,hi = np.quantile(delta,[.0125,.9875])
    gain = len(delta)>=9900 and lo>0 and earlier>0
    positive = a.net_bp.mean()>max(0,ledger('main','Price').net_bp.mean(),ledger('main','Neutral').net_bp.mean())
    table['tests'].append(dict(venue=k,n=len(a),changed=info.changed.sum(),improved=(info['diff']>0).sum(),
             flow=f.net_bp.mean(),impact=a.net_bp.mean(),delta=info['diff'].mean(),lo=lo,hi=hi,valid=len(delta),
             earlier=earlier,gain=gain,positive=positive,historical_pass=gain and positive))


def write(folder,table):
    folder.mkdir(parents=True)
    for name,rows in table.items():
        gz = name in ('decisions','calibration','alerts','events')
        df = pd.DataFrame(rows) if isinstance(rows[0],dict) else pd.concat(rows,ignore_index=True)
        df.to_csv(folder/(name+('.csv.gz' if gz else '.csv')),index=False,float_format='%.17g',
            compression=dict(method='gzip',mtime=0,compresslevel=4) if gz else None)


def main(out):
    if out.exists():
        raise FileExistsError(out)
    check()
    table = defaultdict(list)
    for k in ('bn','okx'):
        b,tape,issues,coverage = market(k)
        if len(issues):
            table['issues'].append(issues)
        table['coverage'].extend(coverage)
        base = baseline(k)
        X,meta,columns = design(b,tape)
        cash,gap = prior.funding(k,N+2*D)
        ledgers = {}
        for phase,(start,end,days) in phases(k).items():
            g,cal,folds = issue(k,phase,b,X,meta,base)
            print(k,phase,len(g),'ready',flush=True)
            table['folds'].extend(folds)
            table['calibration'].append(cal[['seg','i',*[m+'Early' for m in CLOCKS]]].assign(venue=k,phase=phase))
            trace = g.drop(columns='i').reindex(range(start,end-12))
            trace.index.name = 'i'
            trace['ready'] = trace.Neutral.notna()
            table['decisions'].append(trace.reset_index().assign(venue=k,phase=phase))
            quality(table,k,phase,b[:end],g)
            ledgers[phase] = evaluate(table,k,phase,b,g,cash,gap)
        primary(table,k,ledgers)
    for j,col in enumerate(columns):
        table['features'].append(dict(name=col,first=next(m for m in CLOCKS if j<X[m].shape[1])))
    write(out,table)
    print(pd.DataFrame(table['tests']).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    main(parser.parse_args().output)
