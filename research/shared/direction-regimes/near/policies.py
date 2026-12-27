"""Predeclared masks. Matched direction and autonomous timing have separate denominators."""
import numpy as np
import pandas as pd
from near.archive import HERE,check


def contexts():
    f=pd.read_csv(HERE/'locked/core.csv.gz')
    yield 'hour',f[f.phase==0].reset_index(drop=True)
    yield 'quarter',f[f.phase==15].reset_index(drop=True)
    yield 'offset',pd.read_csv(HERE/'locked/selected.csv')


def sign(a):
    return np.sign(a).astype(int).to_numpy()


def groups(name,f):
    is_old=name!='offset'
    controls={k:sign(f[k]) for k in 'PCNY'}
    for key in ('direct','move15','move1'):
        controls[key]=sign(f[key])
        controls['inv_'+key]=-controls[key]
    controls['long_only']=np.ones(len(f),int)
    controls['short_only']=-controls['long_only']
    if is_old:
        controls.update({k:sign(f[k]) for k in 'GAB'})
        yield 'primary',f.valid.eq(1).to_numpy(),controls
        all_g={k:controls[k] for k in 'GAB'}
        all_g.update({k:sign(f[k]) for k in ('two','today','clean')})
        all_g['withhold']=np.where(f.valid,controls['N'],0)
        yield 'all',np.ones(len(f),bool),all_g
        for key,flag in [('missing',f.valid==0),('restored',(f.valid==0)&(f.ok==1)),('offline',f.ok==0)]:
            yield key,flag.to_numpy(),{'G':controls['G'],'two':all_g['two'],'today':all_g['today'],
                                        'clean':all_g['clean']}
        return
    n=f.N_act.eq(1).to_numpy()
    c=f.C_act.eq(1).to_numpy()
    yield 'primary',n,controls
    yield 'C_clock',c,controls
    for tag in ['P','C','N','Y']:
        on=f[tag+'_act'].eq(1).to_numpy()
        check(f.valid[on].eq(1).all(),'selection support')
        comp={k:controls[k] for k in ('P','C','N','Y','direct','inv_move15')}
        yield 'own_'+tag,on,comp
    h=f.H_act.eq(1).to_numpy()
    m=f.P_all_act.eq(1).to_numpy()
    adaptive={'H':sign(f.H),'P':controls['P'],'inv_move15':controls['inv_move15']}
    yield 'own_H',h,adaptive
    yield 'own_P_all',m,adaptive
    yield 'H_backup',h&(f.healthy==0).to_numpy(),adaptive
    yield 'H_clean',h&(f.healthy==1).to_numpy(),adaptive
    for label,which in [('both',c&n),('added',n&~c),('removed',c&~n)]:
        yield label,which,{k:controls[k] for k in ('P','C','N','direct','inv_move15')}
    check((n|c).sum()==(n&~c).sum()+(c&~n).sum()+(n&c).sum(),'partition')
