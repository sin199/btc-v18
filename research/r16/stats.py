import numpy as np
from .labels import brier,right,net
from .features import F
DAY=86400000
def weights(n=180,draws=10000,block=7,seed=1816):
    rng=np.random.default_rng(seed)
    j=((rng.integers(0,n,(draws,(n+block-1)//block))[:,:,None]+np.arange(block))%n).reshape(draws,-1)[:,:n]
    w=np.zeros((draws,n));np.add.at(w,(np.arange(draws)[:,None],j),1);return w
def stat(values,day,w,qual=True,reason=''):
    values=np.asarray(values,dtype=float); day=np.asarray(day,dtype=int)
    ok=np.isfinite(values)&(day>=0)&(day<w.shape[1]); values=values[ok];day=day[ok]
    n=np.bincount(day,minlength=w.shape[1]); s=np.bincount(day,weights=values,minlength=w.shape[1])
    den=w@n; a=np.divide(w@s,den,out=np.full(len(w),np.nan),where=den>0)
    valid=int(np.isfinite(a).sum()); ci=np.nanquantile(a,[.0025,.9975]).tolist() if valid else [None,None]
    return dict(n=len(values),estimate=float(values.mean()) if len(values) else None,lo=ci[0],hi=ci[1],valid=valid,
                status=('INCONCLUSIVE' if not qual or valid<9900 else 'PASS' if ci[0]>0 else 'FAIL'),reason=reason)
def evaluate(rows,start,w=None):
    # All rows: matched forecasts and mature labels. Missing rows are counted against calendar.
    import pandas as pd
    w=weights() if w is None else w; days=w.shape[1]
    df=pd.DataFrame(rows)
    if df.empty:return dict(status='INVALID_DATA',reason='NO_MATCHED_FORECASTS',tests={f'P{i}':dict(status='INVALID_DATA',n=0,estimate=None,lo=None,hi=None,valid=0) for i in range(1,6)})
    df['day']=((df.t-F-start)//DAY).astype(int); df=df[df.day.between(0,days-1)].copy()
    if df.t.duplicated().any():raise ValueError('DUPLICATE_PREDICTION')
    df['fold']=df.day//30; counts=df.groupby('fold').size().reindex(range(days//30),fill_value=0)
    # Final labels must lie inside holdout; last 12 opening rows excluded by design.
    denom=days*288-12; expected=np.full(days//30,30*288);expected[-1]-=12
    cov=len(df)/denom; fcov=(counts.to_numpy()/expected).tolist(); q=cov>=.98 and min(fcov)>=.95
    g=df[df.G==1]; a=g[g.action!=0].copy()
    gc=g.groupby('fold').size().reindex(range(days//30),fill_value=0); ac=a.groupby('fold').size().reindex(range(days//30),fill_value=0)
    dq=q and len(g)>=300 and gc.min()>=20
    eq=dq and len(a)>=120 and ac.min()>=10 and min((a.action==1).sum(),(a.action==-1).sum())>=30
    side=np.where(a.pdref>=.5,1,-1); aa=net(a.r,a.entry,a.end,a.action); bb=net(a.r,a.entry,a.end,side)
    tests=dict(P1=stat(brier(df.pv0,df.v)-brier(df.pv1,df.v),df.day,w,q,'coverage'),
               P2=stat(brier(g.pdref,g.d)-brier(g.pd1,g.d),g.day,w,dq,'coverage/opportunities'),
               P3=stat(right(g.pd1,g.d).astype(float)-right(g.pdref,g.d).astype(float),g.day,w,dq,'coverage/opportunities'),
               P4=stat(aa,a.day,w,eq,'coverage/actions'),
               P5=stat(aa-bb,a.day,w,eq,'coverage/actions'))
    if not q:
        for test in tests.values():test['status']='INVALID_DATA'
    matrix=[]
    for wait in (0,5,10):
        col=f'entry{wait}'
        if col not in a:continue
        ent=a[col]; rr=10000*(a.end/ent-1)
        for fee in (0,2,5,10,15):
          for slip in (0,2,5):
            y=net(rr,ent,a.end,a.action,fee+slip)
            matrix.append(dict(wait=wait,fee=fee,slip=slip,n=int(y.notna().sum()),mean=float(y.mean()) if y.notna().any() else None))
    # Unlevered non-overlap ledger, no claim of executable real returns.
    last=-1; cum=peak=dd=0.; count=0
    for i,row in a.sort_values('t').iterrows():
        if row.t+5*60000<last:continue
        last=row.t+60*60000; cum+=float(net(row.r,row.entry,row.end,row.action));peak=max(cum,peak);dd=max(dd,peak-cum);count+=1
    def avg(x):return float(x.mean()) if len(x) else None
    from sklearn.metrics import roc_auc_score,average_precision_score
    def metrics(x,pcol,ycol):
        p=x[pcol].to_numpy(); y=x[ycol].to_numpy(); non=y!=.5
        bins=[]
        for lo in np.arange(10)/10:
            mask=(p>=lo)&((p<lo+.1) if lo<.9 else (p<=1))
            if mask.any():bins.append(dict(lo=float(lo),n=int(mask.sum()),p=float(p[mask].mean()),rate=float(y[mask].mean())))
        return dict(n=len(y),auc=float(roc_auc_score(y[non],p[non])) if len(np.unique(y[non]))==2 else None,
                    pr_auc=float(average_precision_score(y[non],p[non])) if len(np.unique(y[non]))==2 else None,
                    brier=avg(brier(p,y)),calibration=bins)
    def touches(x,sidecol=None):
        res={}
        for label in ('first','first100'):
            if label not in x:continue
            z=x[label];n=len(z)
            res[label]=dict(n=n,up=int((z==1).sum()),down=int((z==-1).sum()),none=int((z==0).sum()),
                     rate=float((z!=0).mean()) if n else None)
            if sidecol and sidecol in x:
                s=x[sidecol]
                res[label].update(same=int(((z!=0)&(z==s)).sum()),opposite=int(((z!=0)&(z==-s)).sum()))
        return res
    td={name:touches(x) for name,x in [('All',df),('Vol_common',g)]}
    for name in ('v0_alert','v1_alert','neutral_side','price_side'):
        if name in df:td[name]=touches(df[df[name]!=0],name if name.endswith('side') else None)
    directions={}
    for name in ('neutral_side','price_side'):
        if name in df:
            x=df[df[name]!=0]
            directions[name]=dict(n=len(x),accuracy=avg(((x[name]==1)&(x.d==1))|((x[name]==-1)&(x.d==0))),net_bps=avg(net(x.r,x.entry,x.end,x[name])))
    return dict(status='VALID' if q else 'INVALID_DATA',coverage=cov,fold_coverage=fcov,opportunities=len(g),actions=len(a),long=int((a.action==1).sum()),short=int((a.action==-1).sum()),
        tests=tests,net_per_opportunity=float(aa.sum()/len(g)) if len(g) else None,brier_v0=avg(brier(df.pv0,df.v)),brier_v1=avg(brier(df.pv1,df.v)),
        brier_dref=avg(brier(g.pdref,g.d)),brier_d1=avg(brier(g.pd1,g.d)),acc_dref=avg(right(g.pdref,g.d)),acc_d1=avg(right(g.pd1,g.d)),
        volatility_metrics={k:metrics(df,k,'v') for k in ('pv0','pv1')},direction_metrics={k:metrics(g,k,'d') for k in ('pd1','pdref')},all_direction_metrics={k:metrics(df,k,'d') for k in ('pd1','pdref')},touches=td,price_common_baseline=directions,pressure=matrix,nonoverlap=dict(actions=count,cumulative_bps_fixed_notional=cum,max_drawdown_bps=dd,funding='UNAVAILABLE_NOT_INCLUDED'),
        folds=[dict(fold=int(fold),valid=len(x),G=int(x.G.sum()),actions=int((x.action!=0).sum())) for fold,x in df.groupby('fold')])
