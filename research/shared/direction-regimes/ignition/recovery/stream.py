"""Replay only signed-off historical candidates one at a time, hiding market outcomes."""
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from premium.files import check,csv
from near.inputs import MIN,DAY
from ..gate import COLS,ROOT,verify

MODES=('full','sent_only','empty','every_row')


def empty():
    return dict(last=None,seen=None,H=[],P=[])


def resume(state,mode):
    check(mode in MODES,'unknown failure injection')
    back=json.loads(json.dumps(state,allow_nan=False))
    for clock in 'HP':
        if mode=='sent_only':
            back[clock]=[row for row in back[clock] if row[2]]
        if mode=='empty':
            back[clock]=[]
    return back


def step(state,clock,t,now,x,model):
    # Inputs deliberately exclude price outcomes, vote polarity and next candidates.
    check(clock in ('H','P') and model['panel']==clock,'source')
    check(now==t+MIN,'use the published decision minute')
    check(state['seen'] is None or t>state['seen'],'no duplicates or reordering')
    begin=model['block']
    check(begin<=t and model['latest']<=begin-DAY,'training cut')
    z=datetime.fromtimestamp(begin/1000,timezone.utc)
    check(z.month in [6,12] and z.day==1,'model date')
    finish=z.replace(month=(6 if z.month==12 else 12),year=z.year+int(z.month==12))
    check(t<int(finish.timestamp())*1000,'stale model')
    check(len(x)==10 and np.isfinite(x).all(),'complete recorded feature vector')
    for k in ('H','P'):
        state[k]=[r for r in state[k] if r[0]>=t-120*DAY]
    old=state[clock]
    inputs=np.array([v[1] for v in old]+[x])
    raw=(inputs-model['mu'])/model['sd']
    weights=np.array(model['W'])
    scores=np.rint((weights[0]+raw@weights[1:])*1e8).astype('int64')
    count=len(old)
    lower=int((scores[:-1]<=scores[-1]).sum())
    reason='reject'
    if count<20 or lower*2>=count:
        if state['last'] is not None and t-state['last']<60*MIN:
            reason='cooldown'
        else:
            reason='send'
            state['last']=int(t)
    state['seen']=int(t)
    old.append([int(t),list(x),reason=='send'])
    return dict(reason=reason,history=count,below=lower)


def run(out):
    verify('RESTART_SCOPE','RESTART_CODE','LOCK')
    out.mkdir()
    models=json.loads((ROOT/'locked/models.json').read_text())
    data=pd.read_csv(ROOT/'locked/states.csv.gz',usecols=['t','panel','valid',*COLS])
    check(data.valid.eq(1).all() and len(data)==1720,'complete historical features')
    rows=[]
    for mode in MODES:
        mem=empty()
        prior=None
        for r in data.itertuples():
            t=r.t
            month=datetime.fromtimestamp(t/1000,timezone.utc).strftime('%Y-%m')
            if month!=prior or mode=='every_row':
                mem=resume(mem,mode)
            prior=month
            m=max((z for z in models if z['panel']==r.panel and z['block']<=t),key=lambda z:z['block'])
            result=step(mem,r.panel,t,t+MIN,[getattr(r,f) for f in COLS],m)
            rows.append(dict(mode=mode,t=t,month=month,**result))
    ref=pd.read_csv(ROOT/'locked/states.csv.gz',usecols=['t','window','panel','W_state','hist','W_below'])
    report=pd.DataFrame(rows).merge(ref,on='t',validate='many_to_one')
    intended=report[report['mode'].isin(['full','every_row'])]
    check(intended.reason.equals(intended.W_state) and intended.history.equals(intended['hist'])
          and intended.below.equals(intended.W_below),'lossless recovery')
    before=report.W_state.eq('send')
    now=report.reason.eq('send')
    report=report.assign(extra=now&~before,miss=~now&before,same_send=now&before,send=now,
                         changed_reason=report.reason.ne(report.W_state),changed_hist=report.history.ne(report['hist']),
                         under20=report.history.lt(20))
    totals=report.groupby(['window','mode']).agg(candidates=('t','size'),
            **{f:(f,'sum') for f in ['changed_hist','changed_reason','send','same_send','extra','miss','under20']})
    csv(report,out/'states.csv.gz')
    csv(totals.reset_index(),out/'totals.csv')
    print(totals.to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
