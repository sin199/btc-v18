"""Check calendars, minimum-sample decisions, monthly sampling and every minute/trade pair."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..files import HERE,require_files,dump,csv,check
from .grades import inputs,match

PRIMARY_MONTHS=[f'{y:04d}-{m:02d}' for y in range(2023,2027) for m in range(1,13)
                if (y,m)>=(2023,12) and (y,m)<=(2026,5)]


def minute_comparison(out):
    independent=pd.read_csv(HERE/'audit/minutes/minute_ledger.csv.gz')
    actual=pd.concat([inputs(False),inputs(True)],ignore_index=True)
    actual=actual[actual.lag.isin([180,360])]
    key=['window','model','lag','t']
    pairs=actual[key+['vote','hit','entry','end']].merge(
        independent[key+['side','hit','entry','end']],on=key,suffixes=('_trade','_minute'),validate='1:1')
    check(len(pairs)==len(actual)==len(independent) and pairs.vote.equals(pairs.side),'clock and side checks')
    pairs['entry_changed']=pairs.entry_trade!=pairs.entry_minute
    pairs['end_changed']=pairs.end_trade!=pairs.end_minute
    pairs['direction_grade_changed']=pairs.hit_trade!=pairs.hit_minute
    pairs['missing_trade']=(pairs.entry_trade==0)|(pairs.end_trade==0)
    pairs['missing_bar']=(pairs.entry_minute==0)|(pairs.end_minute==0)
    changes=pairs[pairs.entry_changed|pairs.end_changed|pairs.missing_trade|pairs.missing_bar]
    flat=pairs.drop_duplicates(['t','lag'])
    csv(changes,out/'reference_exceptions.csv')
    summary=pairs.assign(n=1).groupby(['window','model','lag'])[
        ['n','hit_minute','hit_trade','entry_changed','end_changed','direction_grade_changed',
         'missing_trade','missing_bar']].sum().reset_index()
    csv(summary,out/'reference.csv')
    return dict(model_lag_anchors=len(pairs),unique_pairs=len(flat),grade_changes=int(pairs.direction_grade_changed.sum()),
                entries_changed=int(flat.entry_changed.sum()),ends_changed=int(flat.end_changed.sum()),
                missing_trade=int(flat.missing_trade.sum()),missing_minute=int(flat.missing_bar.sum()))


def interval_check(pace):
    """Use sampled month indices, rebuilding denominators in every replicate."""
    root=HERE/'pace/results' if pace else HERE/'results'
    monthly=pd.read_csv(root/'months.csv.gz')
    intervals=pd.read_csv(root/'intervals.csv',float_precision='round_trip')
    raw=np.random.default_rng(27122615 if pace else 27122614).multinomial(30,[1/30.]*30,size=20000)
    months=np.repeat(np.tile(np.arange(30),20000),raw.ravel()).reshape(20000,30)
    tail=.0125 if pace else .00625
    gaps=[]
    best_controls=['up','down','trend15','fade15','trend1','fade1','press','contra']
    for lag in (180,360):
        scores={}
        observed={}
        for name,g in monthly[(monthly.lag==lag)&(monthly.window=='primary')].groupby('model'):
            a=g.set_index('month').loc[PRIMARY_MONTHS]
            wins=a.right.to_numpy()
            n=a.n.to_numpy()
            scores[name]=wins[months].sum(1)/n[months].sum(1)
            observed[name]=sum(wins)/sum(n)
        for r in intervals[intervals.lag==lag].itertuples():
            reference=[r.against]
            if r.against=='best':
                code='P_' if r.model=='F' else 'R_'
                reference=[code+c for c in best_controls]
            trial=scores[r.model]-np.stack([scores[k] for k in reference]).max(0)
            ordered=sorted(trial)
            def at(p):
                pos=p*(len(ordered)-1)
                i=int(pos)
                return ordered[i]+(ordered[i+1]-ordered[i])*(pos-i)
            low=at(tail)
            high=at(1-tail)
            delta=observed[r.model]-max(observed[k] for k in reference)
            check(observed[r.winner]==max(observed[k] for k in reference),'baseline winner')
            gaps.extend([abs(r.low-low),abs(r.high-high),abs(r.delta-delta)])
            check(r.draws==20000 and abs(r.level-(1-2*tail))<1.e-12,'coverage')
    check(len(gaps)==3*len(intervals) and max(gaps)<1.e-10,'interval verification')
    return dict(intervals=len(intervals),maximum_absolute_error=max(gaps))


def validate_actions(pace):
    root=HERE/'pace/results' if pace else HERE/'results'
    a=pd.read_csv(root/'ledger.csv.gz')
    a=a[a.lag.isin([180,360])]
    if pace:
        changes=pd.read_csv(root/'replaced.csv.gz')
        changes['from_model']='H'
        changes['to_model']=changes.rule
        changes['kind']=changes.action.map({'insert':'in','displace':'out'})
        shared=changes.groupby(['from_model','to_model'])
    else:
        changes=pd.read_csv(HERE/'changes/transitions.csv.gz')
        changes['kind']=changes.action
        shared=changes.groupby(['old','new'])
    checked=0
    for (old,new),g in shared:
        x=a[a.model==old].set_index(['t','lag'])
        y=a[a.model==new].set_index(['t','lag'])
        gone=x.index.difference(y.index)
        inserted=y.index.difference(x.index)
        common=x.index.intersection(y.index)
        for action,dates in [('in',inserted),('out',gone)]:
            active=g[g.kind==action].set_index(['t','lag'])
            check(active.index.sort_values().equals(dates.sort_values()),'displacement')
            if pace:
                match(active.right,(x if action=='out' else y).loc[active.index,'right'],'credit')
        different=x.loc[common,'direction']!=y.loc[common,'direction']
        if pace:
            check(not different.any(),'unexpected reorientation')
        else:
            flip=g[g.kind=='flip'].set_index(['t','lag'])
            check(flip.index.sort_values().equals(common[different].sort_values()),'revised directions')
            sub=g.set_index(['t','lag'])
            for table,field in [(x,'old_hit'),(y,'new_hit')]:
                match(sub[field],table.right.astype(int).reindex(sub.index,fill_value=0),field)
        checked+=len(g)
    check(checked==len(changes),'dropped path')
    return checked


def run(out):
    require_files('RESULTS','CHANGES','PACE_RESULTS','CENSUS')
    out.mkdir()
    results={'minutes':minute_comparison(out),'main':interval_check(False),'pace':interval_check(True),
             'transitions':validate_actions(False),'merged_insertions_or_removals':validate_actions(True)}
    dump(results,out/'checks.json')
    print(results)


if __name__=='__main__':
    run(Path(sys.argv[1]))
