"""Independent arithmetic from locked calls to per-side costs, timing and wave misses.

No signal policy, quote or scoring module is imported. Prices in the market table
are separately checked against downloaded trade seconds by audit_paths.
"""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
MODELS=['P','J','Q','trend15','fade15','trend1','fade1','up','down']
SIDES={'all':0,'long':1,'short':-1}


def demand(expr,what):
    if not expr:
        raise ValueError(what)


def verify(got,expected,label):
    np.testing.assert_allclose(got,expected,atol=2.e-8,rtol=0,equal_nan=True,err_msg=str(label))


def calls(root,key):
    """Construct each policy's timestamp and direction from the frozen columns."""
    if root==HERE:
        c,scope,arm=key
        offset=c=='offset'
        if not offset:
            f=pd.read_csv(root/'locked/core.csv.gz')
            f=f[f.phase==(0 if c=='hour' else 15)]
            cond={'primary':f.valid==1,'all':f.t>0,'missing':f.valid==0,
                  'restored':(f.valid==0)&(f.ok==1),'offline':f.ok==0}[scope]
        else:
            f=pd.read_csv(root/'locked/selected.csv')
            n=f.N_act==1
            a=f.C_act==1
            h=f.H_act==1
            cond=(f[scope[4:]+'_act']==1 if scope.startswith('own_') else
                  {'primary':n,'C_clock':a,'both':n&a,'added':n&~a,'removed':a&~n,
                   'H_clean':h&(f.healthy==1),'H_backup':h&(f.healthy==0)}[scope])
        g=f[cond].set_index('t')
        if arm in ('long_only','short_only'):
            vector=np.full(len(g),1 if arm=='long_only' else -1)
        elif arm=='withhold':
            vector=np.sign(g.N)*g.valid
        elif arm.startswith('inv_'):
            vector=-np.sign(g[arm[4:]])
        else:
            vector=np.sign(g[arm])
    else:
        arm=key[0]
        table=pd.read_csv(root/'locked/selected.csv')
        g=table[table['Q_act' if arm=='Q' else 'P_act']==1].set_index('t')
        vector={'P':np.sign(g.P),'Q':np.sign(g.P),'J':g.renew,'up':np.ones(len(g)),
                'down':-np.ones(len(g)),'trend15':g.move15,'trend1':g.move1,
                'fade15':-g.move15,'fade1':-g.move1}[arm]
    return g.index.to_numpy(),np.array(vector,dtype='int64')


def economics(q,s,ref):
    any_print=ref=='any'
    raw=q.entry.to_numpy()
    last=q.end.to_numpy()
    if any_print:
        a,b=raw,last
    else:
        a=np.where(s<0,q.start_sell,q.start_buy)
        b=np.where(s<0,q.finish_buy,q.finish_sell)
    sent=s!=0
    empty=(a==0)|(b==0)
    ok=sent&~empty
    correct=ok&((np.sign(b-a)==s))
    paid=np.where(ok,a,np.nan)
    gross=10000*s*(b-a)/paid
    funding=s*q.funding_usdt.to_numpy()*1.e6/paid
    net=gross-funding-7*(a+b)/paid
    high=gross-funding-15*(a+b)/paid
    stats=dict(right=correct,priced=ok,missing=empty if any_print else (empty&sent),
               flat=(a==b)&(~empty if any_print else ok),abstain=~sent,positive=net>0,
               net_bp=net,gross_bp=gross,funding_bp=funding,stress_bp=high)
    if not any_print:
        ms=np.where(s>0,q.start_buy_ms,q.start_sell_ms)
        exit_ms=np.where(s>0,q.finish_sell_ms,q.finish_buy_ms)
        gap=np.where(s>0,q.start_buy_jump+q.finish_sell_jump,q.start_sell_jump+q.finish_buy_jump)
        at=q.t.to_numpy()+q.lag.to_numpy()*1000
        stats.update(entry_other=ok&(a!=raw),end_other=ok&(b!=last),gap_reference=sent&(gap>0),
                     wait1s=ok&((ms>=at+1000)|(exit_ms>=at+1801000)))
    else:
        pre=q.pre_sec.to_numpy()
        hit=q.hit_sec.to_numpy()
        first=q.side.to_numpy()
        ready=ok&(pre<0)
        later=ready&(hit>=300)&(hit<1800)
        stats.update(unknown=~ok,previous=ok&(pre>=0),untouched=ready&(hit<0),too_fast=ready&(hit>=0)&(hit<300),
                     early=later&(first==s)&correct,opposite=later&(first==-s),tied=later&(first==0),
                     reversed=later&(first==s)&~correct)
    return stats


def market(wave,send,s,shift):
    # For each nonzero call find the first possible trigger. Cooldowns on both clocks are >=60 minutes.
    when=wave.touch.to_numpy()+1000*shift
    a=send[s!=0]
    j=np.searchsorted(when,a+300000)
    prediction=np.zeros(len(wave),int)
    index=np.flatnonzero(j<len(when))
    index=index[when[j[index]]-a[index]<=1800000]
    demand(len(np.unique(j[index]))==len(index),'double matched wave')
    prediction[j[index]]=s[s!=0][index]
    return prediction*wave.side.to_numpy()


def combined(metrics,mask):
    n=int(mask.sum())
    result={'n':n}
    for field,values in metrics.items():
        keep=values[mask]
        result[field]=(np.nanmean(keep) if np.isfinite(keep).any() else np.nan) if field.endswith('_bp') else int(keep.sum())
    result['rate']=result['right']/n if n else np.nan
    return result


def confirm(frame,lookup,label):
    compare=list(lookup)
    verify(frame[compare].to_numpy(float),np.array(list(lookup.values()),float),label)


def check_scores(root):
    main=root==HERE
    output=root/'results'
    quotes=pd.read_csv(root/'market'/('anchors.csv.gz' if main else 'quotes.csv.gz')).set_index(['lag','t'])
    waves=pd.read_csv(root/'market/waves.csv')
    demand(np.min(np.diff(waves.touch))>=3600000,'wave spacing')
    fields=['clock','scope','model'] if main else ['model']
    tags=fields+['lag']
    ledger=pd.read_csv(output/'ledger.csv.gz')
    demand(not ledger.duplicated(tags+['t']).any(),'duplicate calls')
    actual=ledger.set_index(tags).sort_index()
    summary=pd.read_csv(output/'summary.csv').set_index(tags+['reference','side']).sort_index()
    sub=pd.read_csv(output/'monthly.csv.gz').set_index(tags+(['month'] if main else ['side','month'])).sort_index()
    recall=pd.read_csv(output/('recall.csv.gz' if main else 'recall.csv')).set_index(tags+['event_shift','market']).sort_index()
    if not main:
        folds=pd.read_csv(output/'folds.csv').set_index(tags+['side','block']).sort_index()
        cut=pd.read_csv(root/'locked/selected.csv').set_index('t').block
    entries=months=checked=matched=blocks=0
    dates=pd.period_range('2026-06','2026-11',freq='M') if main else pd.period_range('2023-12','2026-05',freq='M')
    for key in summary.index.droplevel(['lag','reference','side']).unique():
        if not isinstance(key,tuple):
            key=(key,)
        t,s=calls(root,key)
        demand(np.all(np.diff(t)>=3600000),'spacing')
        month=pd.to_datetime(t,utc=True,unit='ms').strftime('%Y-%m').to_numpy()
        for d in ([120,180,300,360] if key==('P',) else [180,360]):
            idx=key+(d,)
            other={120:300,300:120,180:360,360:180}[d]
            frame=quotes.loc[d].loc[t].reset_index().assign(lag=d)
            alt=quotes.loc[other].loc[t].reset_index().assign(lag=other)
            for ref in ('any','side'):
                metric=economics(frame,s,ref)
                second=economics(alt,s,ref)
                metric['dual']=metric['right']&second['right']
                if ref=='any' and main:
                    metric['both_early']=metric['early']&second['early']
                if len(t):
                    rows=actual.loc[idx]
                    demand(rows.t.tolist()==t.tolist() and rows.direction.tolist()==s.tolist(),idx)
                    if ref=='any':
                        verify(rows.entry_cents,frame.entry,idx)
                        verify(rows.end_cents,frame.end,idx)
                        for z in ('right','early','net_bp','dual','stress_bp'):
                            if z in rows:
                                verify(rows[z],metric[z],idx)
                        entries+=len(rows)
                    else:
                        verify(rows.side_right,metric['right'],idx)
                        if not main:
                            verify(rows.side_net_bp,metric['net_bp'],idx)
                for name,z in SIDES.items():
                    m=(s==z) if z else np.ones(len(t),bool)
                    a=combined(metric,m)
                    if main:
                        sent=int((m&(s!=0)).sum())
                        a.update(sent=sent,on_sent=a['right']/sent if sent else np.nan)
                    confirm(summary.loc[idx+(ref,name)],a,idx+(ref,name))
                    checked+=1
                    if ref=='side' or (main and z):
                        continue
                    for date in dates.astype(str):
                        sel=m&(month==date)
                        if main:
                            expect=dict(n=sel.sum(),sent=(s[sel]!=0).sum(),long=(s[sel]>0).sum(),
                                        short=(s[sel]<0).sum(),right=metric['right'][sel].sum(),
                                        early=metric['early'][sel].sum(),dual=metric['dual'][sel].sum())
                            confirm(sub.loc[idx+(date,)],expect,idx)
                        else:
                            confirm(sub.loc[idx+(name,date)],combined(metric,sel),idx)
                        months+=1
                    if not main:
                        for start in cut.unique():
                            sel=m&(cut.loc[t].to_numpy()==start)
                            confirm(folds.loc[idx+(name,start)],combined(metric,sel),idx)
                            blocks+=1
            for shift in (0,59):
                score=market(waves,t+1000*d,s,shift)
                for name,z in SIDES.items():
                    section=score[waves.side==z] if z else score
                    expect=dict(waves=len(section),aligned=(section>0).sum(),opposite=(section<0).sum(),miss=(section==0).sum())
                    confirm(recall.loc[idx+(shift,name)],expect,idx)
                    matched+=1
    demand(entries==len(ledger) and checked==len(summary) and matched==len(recall) and
           months==len(sub) and (main or blocks==len(folds)),'unexamined row')
    return dict(ledger_rows=entries,summary_rows=checked,monthly_rows=months,recall_rows=matched,fold_rows=blocks)


def main(root,out):
    result=check_scores(root.resolve())
    out.write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
    print(result)


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
