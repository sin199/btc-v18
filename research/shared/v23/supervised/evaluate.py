"""Held-back labels are read only here after both venue locks have been verified."""
import argparse
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from core import CAL, END, H, STEP, D, SIDES, SYMBOL, HERE, EPS, baseline, select, plan, archive
from predict import load, score_rows
from labels import outcomes

sys.path.insert(0,str(HERE.parent))
from engine import FEES, STRESS, funding_cache, fees_with_funding, read_market


def evaluate(k,m):
    b=archive(k,END)
    old,rates=read_market(k)
    np.testing.assert_array_equal(b.values,old[b.columns].values)
    settlements=funding_cache(old,rates)
    ix=np.arange(CAL,END-H)
    times=b.t.values[ix]
    scores,p,q=score_rows(m,b,CAL,END-H)
    predictions={}
    for name,values,cuts in [('V23',scores,m['cuts']),('hour',baseline(b)[ix],m['baseline_cuts'])]:
        sent,reason=select(values,cuts,times)
        predictions[name]=sent,reason,values,cuts
    # No target array is used to construct the two signal calendars.
    y=outcomes(b)
    rows=[]
    for name,(sent,reason,values,cuts) in predictions.items():
        for j in np.flatnonzero(sent):
            i,s=int(ix[j]),int(sent[j])
            col=SIDES.index(s)
            t=int(times[j])
            c=b.close.iat[i]
            axis=pd.Timestamp(t-STEP,unit='ms',tz='UTC')
            early=bool(y['direction'][i]==s)
            side=y[s]
            hit=bool(side['win'][i])
            lead=int(y['step'][i])*5 if early else np.nan
            path=b.close.values[i+1:i+13]
            reached=np.flatnonzero(s*(path-c)>=c*.0025-EPS)
            first25=5*(int(reached[0])+1) if len(reached) else np.nan
            r=dict(venue=k,method=name,i=i,t=t,utc_day=str(axis.date()),month=axis.strftime('%Y-%m'),
                   beijing=pd.Timestamp(t,unit='ms',tz='UTC').tz_convert('Asia/Shanghai').isoformat(),
                   **plan(c,side['stop'][i],s),score=values[j,col],threshold=cuts[col],
                   early_prob=p[j,2-2*col] if name=='V23' else np.nan,
                   conditional_prob=q[j,col] if name=='V23' else np.nan,
                   entry_t=t+STEP,expiry=t+H*STEP,first35_side=y['first'][i],first35_bar=y['step'][i],
                   early=early,lead_min=lead,lead_if_15s=lead-.25,first25_min=first25,
                   status=side['why'][i],filled=bool(side['valid'][i]),target_first=hit,
                   joint=early and hit,strict_joint=bool(early and hit and first25-.25>=10))
            if r['filled']:
                price=b.open.iat[i+2]
                def net(exit_t,px,sign=s,fees=FEES):
                    return fees_with_funding(price,[(exit_t,px,1.,'exit')],sign,t+STEP,settlements,fees)[0]
                reason=side['reason'][i]
                exit_t=t+int(side['offset'][i])*STEP
                exit_px=side['exit'][i]
                r.update(entry=price,goal=price*(1+s*.0045),exit_t=exit_t,exit_reason=reason,
                         exit_price=exit_px,bracket=net(exit_t,exit_px),
                         stress=net(exit_t,exit_px,fees=STRESS))
                # These are independent fixed-horizon diagnostics, including after a stop.
                mark=[net(t+h*STEP,path[h-1]) for h in range(2,H+1)]
                for minutes in (30,45,60):
                    h=minutes//5
                    change=path[h-1]-price
                    r[f'right{minutes}']=int(s*change>0)
                    r[f'long{minutes}']=int(change>0)
                    r[f'short{minutes}']=int(change<0)
                    r[f'net{minutes}']=mark[h-2]
                    r[f'best{minutes}']=max(mark[:h-1])
                    r[f'worst{minutes}']=min(mark[:h-1])
            rows.append(r)
    return pd.DataFrame(rows)


def summarize(g):
    live=g[g.filled]
    counts=['early','filled','target_first','joint','strict_joint']
    out=dict(signals=len(g),days=g.utc_day.nunique(),**{c:int(g[c].sum()) for c in counts},
             joint_rate=g.joint.mean(),median_early_minutes=g.lead_min.median() if g.early.any() else np.nan,
             bracket_bp=live.bracket.mean(),stress_bp=live.stress.mean(),
             wait_stop=(g.status=='wait_stop').sum(),open_stop=(g.status=='open_stop').sum(),
             deviation=(g.status=='deviation').sum())
    for h in (30,45,60):
        for key in ['right','long','short','net','best','worst']:
            out[key+str(h)]=live[key+str(h)].mean()
    return out


def table(df,monthly):
    keys=['venue','method']+(['month'] if monthly else [])
    rows=[]
    for k,g in df.groupby(keys,sort=False):
        for s in (0,1,-1):
            part=g if not s else g[g.side==s]
            rows.append({**dict(zip(keys,k)), 'side':s,**summarize(part)})
    return pd.DataFrame(rows)


def run(out):
    models={k:load(k) for k in SYMBOL}
    df=pd.concat([evaluate(k,model) for k,model in models.items()],ignore_index=True)
    out.mkdir(parents=True,exist_ok=False)
    report=table(df,False)
    for name,x in [('calls',df),('summary',report),('monthly',table(df,True))]:
        x.to_csv(out/(name+'.csv'),index=False)
    print(report.iloc[:,:12].to_string(index=False))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('out',type=Path)
    run(ap.parse_args().out)
