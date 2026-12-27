"""Decompose net correct calls into insertions, displacements and direction changes."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from .files import HERE, require_files, csv, check, MIN
from .grade import PRIMARY


def evaluate(ledgers,candidates,pairs):
    allrows=[]
    for (window,lag),items in ledgers[ledgers.lag.isin(PRIMARY)].groupby(['window','lag']):
        detail={}
        for model,g in items.groupby('model'):
            detail[model]={r.t:r for r in g.itertuples()}
        for reference,name in pairs:
            first,new=detail[reference],detail[name]
            for t in sorted(set(first)|set(new)):
                old=first.get(t)
                after=new.get(t)
                prior=old.direction if old else 0
                proposed=after.direction if after else 0
                option=candidates.get(t)
                if not old:
                    kind='in'
                    prior_block=int(option.P_blocked_by) if reference=='P' and option else 0
                    why='old_cooldown' if prior_block else 'new_clock'
                    source=after.origin
                elif not after:
                    kind='out'
                    prior_block=int(getattr(option,name+'_blocked_by',0)) if option else 0
                    why='new_cooldown' if prior_block else 'excluded'
                    source=old.origin
                else:
                    kind='flip' if prior!=proposed else 'unchanged'
                    prior_block=0
                    why=kind
                    source=after.origin
                flags=[]
                for side in [old,after]:
                    flags.extend([int(bool(side and side.right)),int(bool(side and side.early))])
                allrows.append((window,lag,reference,name,t,kind,why,prior_block,source,prior,proposed,*flags))
    table=pd.DataFrame(allrows,columns=['window','lag','old','new','t','action','reason','blocked_by',
                                       'source','before','after','old_hit','old_early','new_hit','new_early'])
    table['count_delta']=(table.after!=0)*1-(table.before!=0)*1
    table['right_delta']=table.new_hit-table.old_hit
    table['early_delta']=table.new_early-table.old_early
    table['wrong_delta']=table.count_delta-table.right_delta
    table['up_to_down']=((table.before>0)&(table.after<0)).astype(int)
    table['down_to_up']=((table.before<0)&(table.after>0)).astype(int)
    table['cases']=1
    for key,g in table.groupby(['window','lag','old','new']):
        win,lag,old,new=key
        q=ledgers[(ledgers.window==win)&(ledgers.lag==lag)]
        a=q[q.model==old]
        b=q[q.model==new]
        check(len(b)-len(a)==g.count_delta.sum() and b.right.sum()-a.right.sum()==g.right_delta.sum()
              and b.early.sum()-a.early.sum()==g.early_delta.sum(),'attribution '+str(key))
    cols=['window','lag','old','new','action','reason']
    sums=table.groupby(cols)[['cases','old_hit','new_hit','old_early','new_early','count_delta','right_delta',
                              'early_delta','wrong_delta','up_to_down','down_to_up']].sum().reset_index()
    return sums,table


def blocked(candidates,ledger):
    # This is an audit of decisions. Never reconstruct unobserved outcomes for rejected anchors.
    f=candidates[candidates.P_act==-1][['window','t','P','D','P_blocked_by','V_act','R_act','M_act','L_act']].copy()
    q=ledger[(ledger.model=='R')&ledger.t.isin(f.t)&ledger.lag.isin(PRIMARY)]
    check(q.t.nunique()==sum(f.R_act==1),'missing replacements')
    check((f.t-f.P_blocked_by<60*MIN).all() and f.P_blocked_by.isin(
        candidates.loc[candidates.P_act==1,'t']).all(),'cooldown source')
    for lag in PRIMARY:
        g=q.loc[q.lag==lag].set_index('t')
        f['selected_right_'+str(lag)]=f.t.map(g.right)
    f['R_instead']=f.R_act.eq(1)
    return f


def run(out):
    require_files('RESULTS','LOCK')
    out.mkdir()
    candidates=pd.read_csv(HERE/'locked/actions.csv.gz')
    chosen={r.t:r for r in pd.read_csv(HERE/'locked/selected.csv').itertuples()}
    ledger=pd.read_csv(HERE/'results/ledger.csv.gz')
    pairs=[('P',k) for k in ['F','C_at_P','V','R','M','L']]+[('P_at_R','R'),('M','R'),('R','L')]
    s,r=evaluate(ledger,chosen,pairs)
    b=blocked(candidates,ledger)
    csv(s,out/'changes.csv')
    csv(r,out/'transitions.csv.gz')
    csv(b,out/'cooldown.csv')
    print(s[(s.window=='primary')&(s.lag==180)&s.old.eq('P')&s.new.isin(['F','R','V'])][
        ['new','action','reason','cases','old_hit','new_hit','right_delta','wrong_delta']].to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
