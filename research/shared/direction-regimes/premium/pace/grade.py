"""Score all supplemental schedules on the same entry and cost basis as H."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..files import HERE,WINDOWS,check,csv,dump,require_files,MIN
from ..grade import summaries, bootstrap, PRIMARY, write_tables
from .select import RULES
from .parent import legacy
from spot.judgment import wave_responses

MODELS=['H','K_R','K_P','U_R','U_P']


def roster(log,h):
    accepted=log[log.reason=='send'].copy()
    old=h.copy()
    old['source']='H'
    old['window']=np.where(old.t<WINDOWS['recent'][0],'primary','recent')
    allrows=pd.concat([accepted[['window','t','direction','source']],old],ignore_index=True)
    # P and R can make different calls on the same t. Membership lives in each rule column.
    f=allrows[['window','t']].drop_duplicates().sort_values('t').reset_index(drop=True)
    f['source']=np.where(f.t.isin(h.t),'H','extra')
    hdir=h.set_index('t').direction
    f['H']=f.t.map(hdir).fillna(0).astype(int)
    for rule in RULES:
        s=accepted[accepted.rule==rule].set_index('t').direction
        check(s.index.is_unique and s.abs().eq(1).all(),'one decision per timestamp')
        f[rule]=f.t.map(s).fillna(0).astype(int)
        check((np.diff(f.t[f[rule]!=0])>=60*MIN).all(),'merged refractory period')
    return f


def policies(f):
    return {name:(f[name].ne(0).to_numpy(),f[name].to_numpy()) for name in MODELS}


def decompose(log,ledger):
    rows=[]
    for (w,d),g in ledger.groupby(['window','lag']):
        h=g[g.model=='H'].set_index('t')
        for r in RULES:
            b=g[g.model==r].set_index('t')
            x=h[~h.index.isin(b.index)]
            y=b[~b.index.isin(h.index)]
            changes=log[(log.window==w)&(log.rule==r)&(log.reason=='cooldown')&(log.source=='H')]
            check(set(x.index)==set(changes.t) and set(changes.blocked_by)<=set(y.index),'missing displacement')
            for action,z in [('insert',y),('displace',x)]:
                for call,row in z.iterrows():
                    by=changes.loc[changes.t==call,'blocked_by'].tolist()
                    rows.append([w,d,r,call,action,by[0] if by else 0,row.direction,row.right*1,row.early*1,row.net_bp])
            check(len(y)-len(x)==len(b)-len(h) and b.right.sum()-h.right.sum()==y.right.sum()-x.right.sum(),
                  'accounting')
    z=pd.DataFrame(rows,columns=['window','lag','rule','t','action','by_t','direction','right','early','net_bp'])
    groups=z.groupby(['window','lag','rule','action']).agg(
        n=('t','size'),right=('right','sum'),early=('early','sum'),mean_net_bp=('net_bp','mean')).reset_index()
    return z,groups


def wave_changes(f,waves):
    rows=[]
    for win,c in f.groupby('window'):
        pulses=waves[waves.window==win]
        y=pulses.side.to_numpy()
        t=c.t.to_numpy()
        methods=policies(c)
        for lag in PRIMARY:
            got={name:wave_responses(t,s,m,lag,pulses) for name,(m,s) in methods.items()}
            for rule in RULES:
                for side in [1,-1]:
                    ok=y==side
                    x=got['H']*side
                    z=got[rule]*side
                    for i in [-1,0,1]:
                        for j in [-1,0,1]:
                            rows.append((win,lag,rule,side,i,j,int(sum(ok&(x==i)&(z==j)))))
    return pd.DataFrame(rows,columns=['window','lag','rule','wave_side','H_match','rule_match','n'])


def judgment(summary,monthly,recall,ci):
    m=monthly.query("window=='primary' and lag==180")
    insufficient=m.assign(low=m.n<20).groupby('model').low.sum()
    r=recall.query("window=='primary' and edge_s==0 and side=='all'").pivot(index='lag',columns='model',values='same')
    a=summary.query("window=='primary' and model=='K_R'")
    checks=dict(fewer_short_months=bool(insufficient.K_R<insufficient.H),
                no_loss_of_matching_waves=bool((r.K_R>=r.H).all()),
                intervals_positive=bool((ci[ci.lag==180].low>0).all()),
                slower_leads=bool((ci[ci.lag==360].delta>0).all()),
                seventy=bool((a.right*10>=a.n*7).all()),
                count=bool((a.n>=np.where(a.side=='all',600,100)).all()))
    return dict(**checks,passed=all(checks.values()),
                short_months={k:int(v) for k,v in insufficient.items()})


def run(out):
    require_files('PACE_LOCK','PACE_CODE','H_CHECK','SCORING','MARKET')
    out.mkdir()
    log=pd.read_csv(HERE/'pace/merged.csv')
    h,old=legacy()
    f=roster(log,h)
    q=pd.read_csv(HERE/'market/quotes.csv.gz',float_precision='round_trip')
    check(not q.t.isin(h.t).any(),'overlapping H and RG14')
    quotes=pd.concat([old,q[q.lag.isin(PRIMARY)]],ignore_index=True)
    waves=pd.read_csv(HERE/'market/waves.csv.gz')
    a,m,r,l=summaries(f,quotes,waves,policies,MODELS,PRIMARY)
    ci=bootstrap(m,[('K_R',['H']),('K_R',['K_P'])],27122615)
    write_tables(out,a,m,r,l,ci)
    z,groups=decompose(log,l)
    csv(z,out/'replaced.csv.gz')
    csv(groups,out/'deltas.csv')
    csv(wave_changes(f,waves),out/'wave_changes.csv')
    result=judgment(a,m,r,ci)
    dump(result,out/'decision.json')
    print(a[a.side=='all'][['window','lag','model','n','right','both','early','net_bp']].to_string(index=False))
    print(result)


if __name__=='__main__':
    run(Path(sys.argv[1]))
