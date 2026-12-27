"""Merge already issued base-clock histories in real time. No rewinding when a better alert appears."""
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from ..files import PARENT, HERE, check, csv, require_files, DAY, MIN, WINDOWS
from near.archive import fingerprint

OLD=PARENT/'delivery/selection.csv'
H_SHA='c2d7127f17a23fdac4dcf21fd9743d28391ad712fc87264da2b8d99d68dee613'
START=WINDOWS['primary'][0]
RULES=['K_R','K_P','U_R','U_P']


@dataclass
class Fill:
    """Single-owner historical state. Every event is a proposal from one unmodified clock."""
    capped: bool
    start: int=START
    now: int=0
    emitted: deque=field(default_factory=deque)

    def consider(self,t,base):
        check(t>=self.start and t>self.now,'chronology')
        self.now=t
        while self.emitted and self.emitted[0]<t-30*DAY:
            self.emitted.popleft()
        n=len(self.emitted)
        if n and t-self.emitted[-1]<60*MIN:
            return n,'cooldown',self.emitted[-1]
        if self.capped and not base:
            if t-self.start<30*DAY:
                return n,'warmup',0
            if n>=20:
                return n,'sufficient',0
        self.emitted.append(t)
        return n,'send',0


def proposals():
    require_files('LOCK','PACE_PLAN')
    check(fingerprint(OLD)==H_SHA,'H')
    original=pd.read_csv(OLD)
    h=original.loc[original.screen==1,['t','direction']].copy()
    h['source']='H'
    check(len(h)==737 and h.direction.abs().eq(1).all(),'historical subset')
    f=pd.read_csv(HERE/'locked/selected.csv')
    parts=[h]
    for src,sc in [('P','P'),('R','D')]:
        mask=(f.t>=START)&(f[src+'_act']==1)
        parts.append(pd.DataFrame(dict(t=f.t[mask],direction=np.sign(f.loc[mask,sc]).astype(int),source=src)))
    events=pd.concat(parts,ignore_index=True)
    check(events.t.min()>=START and events.t.max()<WINDOWS['recent'][1],'dates')
    for _,g in events.groupby('source'):
        check((np.diff(g.t)>=60*MIN).all(),'base clock distance')
    return events


def merge(events,rule):
    kind,src=rule.split('_')
    timer=Fill(kind=='K')
    part=events[events.source.isin(['H',src])].sort_values('t')
    result=[]
    for row in part.itertuples():
        n,why,by=timer.consider(row.t,row.source=='H')
        win='primary' if row.t<WINDOWS['recent'][0] else 'recent'
        result.append((win,rule,row.t,row.source,row.direction,n,why,by))
    return pd.DataFrame(result,columns=['window','rule','t','source','direction','prior30','reason','blocked_by'])


def freeze(path):
    events=proposals()
    rows=pd.concat([merge(events,rule) for rule in RULES],ignore_index=True)
    csv(rows,path)
    print(pd.crosstab([rows.window,rows.rule,rows.source],rows.reason).to_string())


if __name__=='__main__':
    freeze(Path(sys.argv[1]))
