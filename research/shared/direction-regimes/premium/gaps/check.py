"""Daily versus monthly evidence on every scheduled window that overlaps a flagged UTC day."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd

from ..files import HERE, check, require_files, MIN, DAY, utc, csv, dump, dense
from ..tape import read, records, seconds, windows
from ..evidence import inspect, quote, fees
from .month import read_month, anomalies


def merge_months(tape,repairs,which):
    f,x=windows(tape)
    chosen={utc(d) for d in which}
    # Include all scheduled windows touching any affected date. Keep unflagged adjacent dates daily.
    keep=f.t.floordiv(DAY).mul(DAY).isin(chosen)|(f.t+37*MIN-1).floordiv(DAY).mul(DAY).isin(chosen)
    g=f[keep].copy().reset_index(drop=True)
    data=x[keep.to_numpy()]
    del x
    rows=[]
    changes=np.zeros(len(g),int)
    for item in records():
        day=item[0]
        if day not in which:
            continue
        alt,meta=read_month(repairs/(day+'.npz'),item)
        original,old=read(tape,item)
        seconds_at=utc(day)//1000+seconds(item[3])
        covered=np.zeros(len(alt),bool)
        for j,t in enumerate(g.t.to_numpy()//1000):
            a,b=np.searchsorted(seconds_at,[t,t+2220])
            if a==b:
                continue
            ii=seconds_at[a:b]-t
            check(np.array_equal(data[j,ii],original[a:b]),'daily split')
            data[j,ii]=alt[a:b]
            changes[j]+=int((original[a:b]!=alt[a:b]).any(1).sum())
            covered[a:b]=True
        check(covered.all(),'unused seconds')
        diff=np.any(alt!=original,axis=1)
        rows.append(dict(**meta,daily_rows=old['records'],daily_selected=old['selected'],
                         daily_seconds_sha=old['seconds_sha'],different_seconds=int(diff.sum()),
                         different_without_jumps=int((original[:,:13]!=alt[:,:13]).any(1).sum())))
    check(len(rows)==len(which) and len(g)>0,'all affected dates')
    return g,data,pd.DataFrame(rows),changes


def grade(t):
    live=(t.entry>0)&(t.end>0)
    return np.where(live, np.sign(t.end-t.entry),0).astype(np.int8)


def flags(g):
    n=len(g)
    check(g.t.is_unique,'repeated call')
    suspect=g.error.gt(0)
    unaffected=int(g.right[~suspect].sum())
    return dict(n=n,right=int(g.right.sum()),suspect=int(suspect.sum()),
                at_feature=int(g.feature.sum()),watched=int(g.watched.sum()),
                daily_missing=int(g.missing.sum()),month_missing=int((g.month_missing==1).sum()),
                price_changed=int(g.price_changed.sum()),terminal_changed=int(g.changed.sum()),
                first_changed=int(g.changed_first.sum()),month_right=int(g.alt.sum()),
                worst=unaffected,best=unaffected+int(suspect.sum()),
                worst_fraction=unaffected/n,best_fraction=(unaffected+int(suspect.sum()))/n)


def sensitivity(comparison,detail):
    main=pd.read_csv(HERE/'results/ledger.csv.gz')
    extras=pd.read_csv(HERE/'pace/results/ledger.csv.gz')
    extras=extras[extras.origin.eq('extra')]
    rows=pd.concat([main,extras],ignore_index=True)
    rows=rows.merge(detail[['t','disagreements','at_feature']].rename(
        columns={'disagreements':'error','at_feature':'feature'}),on='t',validate='m:1')
    check(len(rows)==len(main)+len(extras),'base coverage')
    c=comparison[['t','lag','alt_entry','alt_end','alt_side','alt_outcome']]
    b=rows.merge(c,on=['t','lag'],how='left',validate='m:1')
    b['watched']=b.alt_entry.notna()
    check((b.watched|b.error.eq(0)).all(),'untracked anomaly')
    b['month_missing']=np.where(b.watched,(b.alt_entry==0)|(b.alt_end==0),b.missing)
    b['alt']=np.where(b.watched,b.alt_outcome*b.direction>0,b.right)
    b['price_changed']=b.watched&((b.entry!=b.alt_entry)|(b.end!=b.alt_end))
    b['changed']=b.right!=b.alt
    b['changed_first']=b.watched&(b.alt_side!=b.first_side)
    table=[]
    for (window,model,lag),part in b.groupby(['window','model','lag']):
        scope='added_only' if '_' in model and model[0:2] in ('K_','U_') else 'full'
        for y,label in [(0,'all'),(1,'long'),(-1,'short')]:
            a=part if not y else part[part.direction==y]
            if len(a):
                table.append(dict(window=window,model=model,lag=lag,scope=scope,side=label,**flags(a)))
    return pd.DataFrame(table)


def run(cache,tape,repairs,out):
    require_files('MONTH_CODE','MARKET','RECEIPTS','RESULTS','PACE_RESULTS')
    out.mkdir()
    which=anomalies()
    g,x,origins,changes=merge_months(tape,repairs,which)
    k,_,_=dense(cache)
    t=g.t.to_numpy()
    event,amount,_,_=fees(cache,t)
    n,bad,detail=inspect(g,x,k)
    daily=pd.read_csv(HERE/'market/coverage.csv')
    windows_table=daily[daily.t.isin(t)].merge(detail,on='t',suffixes=('_day','_month'),validate='1:1')
    check(np.array_equal(windows_table.t,t),'comparison sequence')
    windows_table['different_seconds']=changes
    cols=['t','lag','entry','end','entry_ms','end_ms','pre_sec','hit_sec','side','valid']
    provided=pd.read_csv(HERE/'market/quotes.csv.gz')
    alt=pd.concat([quote(t,x,g.prior_close.to_numpy(),event,amount,lag) for lag in [180,210,360,390]])
    alt=alt[cols].copy()
    alt['outcome']=grade(alt)
    old=provided[provided.t.isin(t)][cols].copy()
    old['outcome']=grade(old)
    points=old.merge(alt.rename(columns={k:'alt_'+k for k in alt if k not in ('t','lag')}),
                     on=['t','lag'],validate='1:1')
    check(len(points)==len(old)==4*len(g) and not points.isna().any().any(),'full quote schedule')
    # Minute prices are only a reference and do not patch missing prints.
    rows=(points.t.to_numpy()-utc('2021-07-01'))//MIN+points.lag.to_numpy()//60
    for col,idx in [('entry',rows),('end',rows+30)]:
        points['bar_'+col]=np.where((points.lag%60==0)&(k[idx,4]>0),k[idx,0],0)
    bounds=sensitivity(points,daily)
    for name,df in [('months.csv',origins),('windows.csv',windows_table),('points.csv',points),
                    ('remaining.csv',bad),('bounds.csv',bounds)]:
        csv(df,out/name)
    disputed=pd.read_csv(HERE/'market/mismatches.csv')
    checks=dict(days=len(which),affected_anchors=int((daily.disagreements>0).sum()),
                time_zero=int(daily.at_feature.sum()),all_anchors_on_days=len(g),unique_minutes=n,
                suspect=len(disputed),no_records=int(disputed.trade_count.eq(0).sum()),
                months_still_different=len(bad),different_seconds=int(origins.different_seconds.sum()),
                outcome_changes=int((points.outcome!=points.alt_outcome).sum()),
                first_changes=int((points.side!=points.alt_side).sum()),
                seconds_to_touch_changed=int((points.hit_sec!=points.alt_hit_sec).sum()),
                endpoints_changed=int(((points.entry!=points.alt_entry)|(points.end!=points.alt_end)).sum()))
    dump(checks,out/'quality.json')
    print(checks)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
