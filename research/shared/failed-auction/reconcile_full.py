"""Replay X and I on constituent timestamps. Keep the strict rule and the bar-verified analysis apart."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from prints import Tape
from market import MIN, ROOT, START, read
from events import ZIP
from freeze import cooled
from trapped import from_block, measure

KEYS=['open','high','low','close','volume','buy']
TAGS=('RX','RI','BX','BI')


class Individual(Tape):
    def __init__(self, folder):
        self.folder=Path(folder)
        self.index=pd.read_csv(ROOT/'fill_sources.csv').set_index('day')
        assert self.index.index.is_unique and len(self.index)==365


def delta(ticks,target):
    if len(ticks)==0:
        return dict(empty=1,conflict=1,**dict.fromkeys(KEYS,0))
    diff=from_block(ticks)-target
    return dict(empty=0,conflict=int(diff.any()),**dict(zip(KEYS,diff)))


def compare(tape,target,t):
    chunks=[tape.minute(tm) for tm in range(t-5*MIN,t,MIN)]
    nonempty=[x for x in chunks if len(x)]
    # Empty aggregate window at 2026-10-27 00:08 UTC. Keep all six
    # differences flagged as unavailable. There are no IDs to test.
    if not nonempty:
        missing=dict(empty=1,conflict=1,**dict.fromkeys(KEYS,0))
        status=dict(bars_bad=5,missing=5,whole_bad=1,id_gaps=0,id_skips=0,
                    first_id=-1,last_id=-1,**{k+'_diffs':0 for k in KEYS})
        return status,chunks,[missing.copy() for _ in range(6)]
    full=np.concatenate(nonempty)
    assert (np.diff(full[:,0])>0).all() and (np.diff(full[:,1])>=0).all()
    assert full[0,1]>=t-5*MIN and full[-1,1]<t
    per=[delta(q,m) for q,m in zip(chunks,target)]
    whole=[target[0,0],target[:,1].max(),target[:,2].min(),target[-1,3],
           target[:,4].sum(),target[:,5].sum()]
    diff=delta(full,whole)
    result=dict(bars_bad=sum(x['conflict'] for x in per),missing=sum(x['empty'] for x in per),
                whole_bad=diff['conflict'],id_gaps=(np.diff(full[:,0])!=1).sum(),
                id_skips=full[-1,0]-full[0,0]+1-len(full),first_id=full[0,0],last_id=full[-1,0])
    result.update({k+'_diffs':sum(int(z[k]!=0) for z in per) for k in KEYS})
    return result, chunks, per+[diff]


def records(target,agg,tape,p):
    minute_rows=[]
    decisions=[]
    units=np.rint(p[:,[1,2,3,4,5,7]]*[100,100,100,100,1e6,1e6]).astype('int64')
    for r in target.itertuples():
        i=(r.t-START)//MIN
        q=units[i-5:i]
        desc=dict(t=r.t,side=-r.s,level_cents=r.level_cents)
        for col,kind in [(agg,'agg'),(tape,'raw')]:
            status,blocks,checks=compare(col,q,r.t)
            minute_rows.extend(dict(t=r.t,source=kind,bar=j,**z) for j,z in enumerate(checks,1))
            desc.update({kind+'_'+k:v for k,v in status.items()})
        approved=int(status['bars_bad']==0)
        strict=int(approved and status['id_gaps']==0)
        desc.update(raw_valid=approved,raw_strict=strict,
                    agg_valid=int(desc['agg_bars_bad']==0 and desc['agg_id_gaps']==0))
        fields=measure(blocks,int(r.s),int(r.level_cents),int(q[-1,3])) if approved else {}
        for key in ['early_total','early_out','early_active','early_cash','last_total','last_out','close_cents']:
            desc[key]=fields.get(key,-1)
        for letter in ('X','I'):
            desc['B'+letter+'_ok']=fields.get(letter+'_ok',0)
            desc['R'+letter+'_ok']=strict*fields.get(letter+'_ok',0)
        decisions.append(desc)
    data=pd.DataFrame(decisions)
    assert data.isna().sum().sum()==0
    for tag in TAGS:
        data[tag]=cooled(data.t.values,data[tag+'_ok'].values)
    return data, pd.DataFrame(minute_rows)


def run(cache,aggregates,raw,folder):
    data,detail=records(pd.read_csv(ROOT/'anchor/target.csv'),Tape(aggregates),Individual(raw),
                        read(cache,'perp'))
    orig=pd.read_csv(ROOT/'outside.csv')
    np.testing.assert_array_equal(data.agg_valid,orig.reason.eq('valid'))
    sam=data[(data.raw_valid==1)&(data.agg_valid==1)]
    for source in ('agg','raw'):
        one=detail[(detail.source==source)&(detail.bar<=5)]
        per=one.groupby('t',sort=True).conflict.sum()
        np.testing.assert_array_equal(per,data[source+'_bars_bad'])
    assert np.array_equal(data.t,orig.t)
    combined=data[['t','side','agg_valid','raw_strict','raw_valid']].copy()
    for tag in TAGS:
        original=tag[-1]
        combined[tag]=np.select([(data[tag]==1)&(orig[original]==1),
                                 (data[tag]==1)&(orig[original]==0),
                                 (data[tag]==0)&(orig[original]==1)],
                                ['both','new','old'],default='none')
        combined[tag+'_cause']=np.select([
            (data[tag]==1)&(orig[original]==1),
            (data[tag]==1)&(data.agg_valid==0),
            (data[tag]==1)&(orig[original+'_ok']==1),
            (data[tag]==1),
            (orig[original]==1)&(data[tag+'_ok']==1),
            (orig[original]==1)&(data.raw_valid==0),
            (orig[original]==1)&(data.raw_strict==0)&tag.startswith('R'),
            (orig[original]==1)],
            ['same','recovered','released_cooldown','new_condition','occupied_cooldown','bar_drop',
             'id_drop','changed_condition'],default='none')
    folder.mkdir(exist_ok=False)
    data.to_csv(folder/'lock.csv.gz',index=False,compression=ZIP)
    detail.to_csv(folder/'differences.csv.gz',index=False,compression=ZIP)
    combined.to_csv(folder/'switch.csv',index=False)
    combined.groupby(['agg_valid','raw_strict','raw_valid']).size().rename('n').to_csv(folder/'validity.csv')
    fields=['empty','conflict']+KEYS
    flags=detail.copy()
    for k in fields:
        flags[k]=flags[k].ne(0).astype(int)
    flags.groupby(['source','bar'])[fields].sum().to_csv(folder/'fields.csv')
    print('Both archives reproduce inputs',len(sam))
    print(data.groupby('side')[['agg_valid','raw_valid','raw_strict',*TAGS]].sum().to_string())
    print(combined.BX_cause.value_counts().to_string())


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
