"""Derive restart states from earlier rows and the dates of the simulated restarts."""
from datetime import datetime,timezone
from pathlib import Path
import json
import sys
import pandas as pd
from premium.files import check,dump
from ..gate import ROOT,verify


def run(out):
    verify('RESTART_RESULTS','LOCK')
    official=pd.read_csv(ROOT/'locked/states.csv.gz')
    fits=json.loads((ROOT/'locked/models.json').read_text())
    locked={(z['panel'],z['block']):z for z in fits}
    trace=pd.read_csv(ROOT/'recovery/results/states.csv.gz').set_index(['mode','t']).sort_index()
    totals=pd.read_csv(ROOT/'recovery/results/totals.csv').set_index(['mode','window'])
    cols='range60 range15 range1 increase15 increase1 abs15 abs1 sin cos weekend'.split()
    rows=list(official.itertuples())
    seen=0
    for mode in ('sent_only','empty','full','every_row'):
        actions=[]
        sums={}
        for i,r in enumerate(rows):
            month=datetime.fromtimestamp(r.t/1000,timezone.utc)
            edge=int(datetime(month.year,month.month,1,tzinfo=timezone.utc).timestamp())*1000
            m=locked[r.panel,r.block]
            def score(a):
                val=m['W'][0]+sum((getattr(a,c)-mu)/sd*b for c,mu,sd,b in
                                   zip(cols,m['mu'],m['sd'],m['W'][1:],strict=True))
                return round(val*100000000)
            active=[a for a in rows[:i] if a.panel==r.panel and r.t-a.t<=120*86400000 and
                     (a.t>=edge or mode in ('full','every_row') or (mode=='sent_only' and a.t in actions))]
            v=score(r)
            low=sum(score(h)<=v for h in active)
            state='send'
            if len(active)>=20 and low*2<len(active):
                state='reject'
            elif actions and r.t-actions[-1]<3600000:
                state='cooldown'
            if state=='send':
                actions.append(r.t)
            z=trace.loc[(mode,r.t)]
            check((len(active),low,state,r.W_state,r.window,r.panel,r.hist,r.W_below,month.strftime('%Y-%m'))==
                  (z.history,z.below,z.reason,z.W_state,z.window,z.panel,z['hist'],z.W_below,z.month),'prefix')
            actual=state=='send'
            expected=r.W_state=='send'
            row=dict(changed_hist=len(active)!=r.hist,changed_reason=state!=r.W_state,send=actual,
                    same_send=actual and expected,extra=actual and not expected,miss=expected and not actual,
                    under20=len(active)<20)
            counts=sums.setdefault(r.window,dict.fromkeys(row,0))
            for k,num in row.items():
                check(bool(z[k])==num,'matching action')
                counts[k]+=int(num)
            seen+=1
        for w,s in sums.items():
            num=sum(q.window==w for q in rows)
            check(totals.loc[(mode,w)].to_dict()==dict(candidates=num,**s),'window summary')
    check(seen==len(trace)==6880 and len(totals)==8,'all recoveries')
    info=dict(clocks=len(rows),states=seen,windows=len(totals),full_restore_mismatches=0)
    dump(info,out)
    print(info)


if __name__=='__main__':
    run(Path(sys.argv[1]))
