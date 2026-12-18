"""Causal price-only feature matrix, preserving R15 signed feature order."""
import numpy as np
import pandas as pd
D=288; F=300000
def lag(a,n=1): return pd.Series(a).shift(n).to_numpy()
def roll(a,n,op='mean'): return getattr(pd.Series(a).rolling(n),op)().to_numpy()
def rel(x,y): return (x/y-1)*10000.
def matrix(b):
    # columns: open_ms,o,h,l,c,base_volume,quote_volume,index,mark
    t,o,h,l,c,v,q,idx,mark=np.asarray(b,dtype=float).T
    if len(t)>1 and (np.diff(t)!=F).any(): raise ValueError('GRID_GAP: reindex missing bars explicitly')
    with np.errstate(all='ignore'):
        r=rel(c,lag(c)); rms=np.sqrt(roll(r*r,48))+.5
        tm=2*np.pi*((t+F)%86400000)/86400000
        span=np.maximum(h-l,.1); volume=v/lag(roll(v,48))
        x=dict(sin=np.sin(tm),cos=np.cos(tm),weekend=((t//86400000+3)%7>=5)*1.,vol=rms,amount=np.log1p(volume),
               relVolume=np.log(v/np.mean([lag(v,D*j) for j in range(1,22)],axis=0)),w=rel(h,l)/rms)
        y=dict(body=(c-o)/span,loc=(2*c-l-h)/span,impact=volume**.5*(2*c-l-h)/span)
        for j in (1,3,12,48,288):
            high=roll(h,j,'max'); low=roll(l,j,'min'); m=rel(c,lag(c,j)); tag=str(j)
            x['abs'+tag]=abs(m); x['range'+tag]=rel(high,low); y['r'+tag]=m/rms
            if j>1:
                y['pos'+tag]=(2*c-low-high)/np.maximum(.1,high-low)
                y['eff'+tag]=m/(roll(abs(r),j,'sum')+.1)
                x['rms'+tag]=np.sqrt(roll(r*r,j)); x['rv'+tag]=np.log(roll(q,j)/roll(q,288*7))
                y['vwap'+tag]=rel(c,roll(q,j)/roll(v,j))/rms
                y['imb'+tag]=roll((2*c-l-h)/span*q,j)/roll(q,j)
            if j in (12,48):
                y['sweep'+tag]=((l<lag(low))&(c>=lag(low))).astype(float)-((h>lag(high))&(c<=lag(high))).astype(float)
                y['br'+tag]=(np.maximum(0,rel(c,lag(high)))+np.minimum(0,rel(c,lag(low))))/rms
        for tag,a in [('basis',idx),('mark',mark)]:
            z=rel(c,a); y[tag]=z; y[tag+'dev']=z-lag(roll(z,12)); y[tag+'avg']=roll(z,6); x[tag+'sd']=roll(z,48,'std')
        y['reacc']=y['r3']-lag(y['r3'],3); x['jump']=np.sqrt(roll(r*r,3))/rms; x['small']=x['range12']/lag(roll(x['range12'],7*288))
        for n in (12,48):
            # UTC-aligned complete intervals only; invalid interval stays NaN.
            s=pd.Series(c,index=pd.to_datetime(t,unit='ms',utc=True))
            a=s.resample(f'{n*5}min',label='right',closed='left').agg(['last','count'])
            a.loc[a['count']!=n,'last']=np.nan
            v0=a['last']; e1=v0.ewm(span=20,adjust=False).mean(); e2=v0.ewm(span=50,adjust=False).mean()
            z=pd.Series(np.select([(v0>e1)&(e1>e2),(v0<e1)&(e1<e2)],[1.,-1.],0.),index=a.index)
            z[v0.isna()]=np.nan
            y['htf'+str(n)]=z.reindex(pd.to_datetime(t+F,unit='ms',utc=True),method='ffill').to_numpy()
        lr=np.log(c/lag(c)); sigma=np.sqrt(.5*(roll(lr*lr,12)+roll(lr*lr,288)))
        z=np.column_stack(list(y.values())); u=np.column_stack(list(x.values()))
        g=np.column_stack([np.log(sigma),x['amount'],x['range12']])
        valid=np.isfinite(np.column_stack([z,u,g])).all(1)&(sigma>0)&np.isfinite(b).all(1)
        # Enforce 21-day causal feature prehistory, no backfill or future interpolation.
        valid[:21*D]=False
        return dict(t=t.astype('int64')+F,z=z,u=u,g=g,sigma=sigma,valid=valid,zn=list(y),un=list(x),gn=['log_sigma','log_relative_volume','range12_bp'])
