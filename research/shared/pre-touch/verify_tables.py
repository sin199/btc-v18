"""Cross-check every reported row and interval from the separately audited price records."""
from collections import Counter
from functools import lru_cache
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
TEST=1701388800000
MONTHS=list(map(str,pd.period_range('2023-12','2026-11',freq='M')))
SPAN={'full':MONTHS,'year1':MONTHS[:12],'year2':MONTHS[12:24],'year3':MONTHS[24:]}
MP={'M':'results','C':'cross-results','U':'confirm-results'}
TRACK=Counter()


def eq(row,**values):
    for k,v in values.items():
        ref=getattr(row,k)
        assert np.isclose(ref,v,rtol=0,atol=1e-7,equal_nan=True),(row[:5],k,ref,v)
    TRACK['values']+=len(values)


def records(path):
    frame=pd.read_csv(ROOT/path)
    TRACK[path]+=len(frame)
    return frame.itertuples(index=False)


def raw_frames():
    y=pd.read_csv(ROOT/'calls.csv.gz').query('t>=@TEST').set_index('t')
    cr=pd.read_csv(ROOT/'cross-calls.csv.gz').query('t>=@TEST').set_index('t')
    z=y.join(cr.drop(columns='a'))
    q=pd.read_csv(ROOT/'observed/outcomes.csv.gz')
    ledger=pd.read_csv(ROOT/'confirm-results/ledger.csv.gz')
    out={}
    for d in [1,2,5]:
        v=z.join(q.loc[q.delay==d].set_index('t')).reset_index()
        v['month']=pd.to_datetime(v.t,unit='ms',utc=True).dt.strftime('%Y-%m')
        v['delta']=np.sign(v.end-v.entry)*v.ok
        for rule in ('M','P','F','all','rare','M30','C','CP','D','G'):
            name='M' if rule in ('all','rare') else rule
            mode='C' if rule in ('C','CP','D','G') else 'M'
            side=v.a if mode=='C' else v[name+'_side']
            ok=v.delta==side
            ret=1e4*side*(v.end/v.entry.where(v.entry>0)-1).where(v.ok==1)
            a=v[['t','month','a','ok','delta','level_minute','whole','settlement']].copy()
            if mode=='M':
                a['layer']=v[name+'_source']
                a['fallback']=a.layer!=name
            else:
                a['fallback']=(v.source!='M') & (rule in ('C','D'))
            a['side']=side
            a['right']=ok
            a['keep']=v[rule]
            a['early']=(v.touched_before==0)&(v.whole==1)
            a['opp']=a.early&(v.moved_before==0)&(v.first_minute>=5)&(v.first_side.abs()==1)
            a['lead']=a.opp&ok&(v.first_side==side)
            a['breakout']=a.early&(v.level_minute>=5)&(side==v.a)&ok
            a['gross']=ret
            a['fund']=side*v.fund_bp
            for unit,key in [(7,'net'),(15,'stress')]:
                a[key]=ret-a.fund-unit*(2+side*ret/10000)
            for key,signal in [('P',v.P_side),('M',v.M_side),('F',v.F_side),('fade',-v.a),
                               ('follow',v.a),('up',1),('down',-1)]:
                a['b'+key]=signal==v.delta
            a['flip']=v.F_side!=side
            out[mode,rule,d]=a
        for rule in ('C','C60','All60'):
            a=ledger.loc[ledger.delay==d].copy()
            assert (pd.to_datetime(a.t,unit='ms',utc=True).dt.strftime('%Y-%m')==a.month).all()
            a['keep']=a[rule]
            out['U',rule,d]=a
    for (mode,rule,d),a in out.items():
        if mode!='U':
            a['both']=out[mode,rule,2].right&out[mode,rule,5].right
    return out


def validate(a,row,mode):
    n=len(a)
    eq(row,n=n)
    if mode=='U':
        counts=['right','old_hit','first_leg','room','old_room_hit','rest','flat','lead','funded',
                'fade','up','down','original_M','response']
        eq(row,**{col:a[col].sum() for col in counts},old_bp=a.old_bp.mean(),
           first_leg_bp=a.first_leg_bp.mean(),rest_bp=a.rest_bp.mean())
    else:
        after=a.early
        eq(row,right=a.right.sum(),both_2_5=a.both.sum(),opposite=(a.delta==-a.side).sum(),
           flat=((a.delta==0)&(a.ok==1)).sum(),known_accuracy=a.right[a.ok==1].mean(),
           degraded=a.fallback.sum(),before=a.whole.sum()-after.sum(),path_missing=n-a.whole.sum(),
           hit_after=(after&(a.level_minute>=0)).sum(),never=(after&(a.level_minute<0)).sum(),
           early_breakout=a.breakout.sum(),first_opportunity=a.opp.sum(),strict_early=a.lead.sum(),
           strict_rate=a.lead.mean(),settlements=a.settlement.sum())
        if mode=='C':
            eq(row,too_soon=(after&a.level_minute.between(0,4)).sum(),
               later_wrong=(after&~a.right&(a.level_minute>=5)).sum(),early_rate=a.breakout.mean(),
               direction_M=a.bM.sum(),direction_F=a.bF.sum(),direction_P=a.bP.sum(),reverse=a.bfade.sum())
    num_months=len(SPAN.get(getattr(row,'span','full'),MONTHS))
    eq(row,monthly=n/(1 if hasattr(row,'month') else num_months),accuracy=a.right.mean(),
       missing=n-a.ok.sum(),net_n=a.net.count(),net=a.net.mean(),stress=a.stress.mean(),gross=a.gross.mean())


@lru_cache(None)
def samples(mode,count):
    return np.random.default_rng(dict(M=261226,C=261227,U=261228)[mode]).integers(count,size=(10000,count))


def verify_ci(mode,row,a):
    chosen=a[a.keep==1]
    months=SPAN[row.span]
    eq(row,n=len(chosen))
    ids=samples(mode,len(months))
    amounts=chosen.month.value_counts().reindex(months,fill_value=0).values
    den=amounts[ids].sum(1)
    valid=den>0
    def col(name):
        return chosen.groupby('month')[name].sum().reindex(months,fill_value=0).to_numpy(float)
    def draw(v):
        return v[ids].sum(1)
    def interval(v):
        return np.percentile(v[valid]/den[valid],[1.25,98.75])
    hit=col('right')
    if mode in ('M','U'):
        names=['bP','bF','bfade','bfollow','bup','bdown'] if mode=='M' else [
            'fade','up','down','original_M','response']
        alt={k:col(k) for k in names}
        best=max(sum(v) for v in alt.values())
        diff=(sum(hit)-best)/len(chosen)
        lo,hi=interval(draw(hit)-np.max([draw(v) for v in alt.values()],axis=0))
        if mode=='U':
            dx=hit-col('old_hit')
            l,h=interval(draw(dx))
            eq(row,delta_old=dx.sum()/len(chosen),old_low=l,old_high=h,delta_best=diff,best_low=lo,best_high=hi)
            return
        assert row.strongest==max(alt,key=lambda k:sum(alt[k]))[1:]
        eq(row,vs_strong=diff,low=lo,high=hi,draws=valid.sum(),flip_F=chosen.flip.sum(),
           rescued_F=(chosen.right&~chosen.bF).sum(),lost_F=(chosen.bF&~chosen.right).sum(),
           right=sum(hit),**{k[1:]:sum(v) for k,v in alt.items()})
    for target in (['right','breakout'] if mode=='C' else ['right']):
        u=np.zeros(len(months))
        for (month,side),g in a.groupby(['month','side']):
            u[months.index(month)]+=g[target].mean()*(g.keep==1).sum()
        gap=col(target)-u
        lo,hi=interval(draw(gap))
        if mode=='M':
            eq(row,uniform=sum(u),vs_uniform=sum(gap)/len(chosen),low2=lo,high2=hi)
        else:
            eq(row,**{target+k:v for k,v in zip(['_uniform','_delta','_low','_high'],
                                                [sum(u),sum(gap)/len(chosen),lo,hi])})


def verify():
    out=raw_frames()
    waves=pd.read_csv(ROOT/'observed/waves.csv')
    for mode,base in MP.items():
        main=mode if mode!='U' else 'C'
        def get(r):
            return out[mode,r.rule,getattr(r,'delay',2)]
        def rows(f):
            return records(base+'/'+f+'.csv')
        def part(g,r):
            return g[g.month.isin(SPAN[r.span])&((g.side==r.side)|(r.side==0))]
        for r in rows('summary'):
            z=part(get(r),r)
            validate(z[z.keep==1],r,mode)
        for r in rows('controls'):
            verify_ci(mode,r,part(out[mode,main,r.delay],r))
        for r in rows('monthly'):
            z=get(r)
            a=z[(z.month==r.month)&(z.keep==1)]
            if mode=='U':
                validate(a,r,mode)
            else:
                eq(r,n=len(a),right=a.right.sum(),long=(a.side==1).sum(),
                   long_right=a.right[a.side==1].sum(),short=(a.side==-1).sum(),
                   short_right=a.right[a.side==-1].sum(),net=a.net.mean())
                if mode=='C':
                    eq(r,early=a.breakout.sum(),lead=a.lead.sum())
                else:
                    eq(r,strict_early=a.lead.sum(),before=a.whole.sum()-a.early.sum())
        for r in rows('waves'):
            z=get(r)
            a=z[z.keep==1].sort_values('u' if mode=='U' else 't')
            marks=a['u' if mode=='U' else 't'].to_numpy()+r.delay*60000
            w=waves[(waves.side==r.side)|(r.side==0)]
            ix=np.searchsorted(marks,w.touch-1800000)
            jj=np.minimum(ix,len(a)-1)
            use=(ix<len(a))&(marks[jj]<=w.touch-300000)
            same=(a.side.values[jj]==w.side.values)
            eq(r,n=len(w),same=(use&same).sum(),reverse=(use&~same).sum(),miss=(~use).sum())
        if mode=='M':
            for r in rows('excluded'):
                a=get(r)
                validate(a[(a.keep==r.status)&((a.side==r.side)|(r.side==0))],r,mode)
            for r in rows('sources'):
                a=get(r)
                validate(a[(a.keep==1)&(a.layer==r.source)],r,mode)
        else:
            for r in rows('losses'):
                if mode=='U':
                    a=out[mode,'C',r.delay]
                    validate(a[(a.watch==r.watch)&(a.All60==r.All60)],r,mode)
                else:
                    z=get(r)
                    a=z[(z.month==r.month)&(z.keep==r.action)]
                    eq(r,n=len(a),right=a.right.sum(),early=a.breakout.sum(),lead=a.lead.sum(),
                       before=a.whole.sum()-a.early.sum())
    return dict(rows=sum(v for k,v in TRACK.items() if k!='values'),**TRACK)


if __name__=='__main__':
    assert __debug__
    result=verify()
    print(result)
    with Path(sys.argv[1]).open('x') as f:
        print(json.dumps(result,sort_keys=True,indent=2),file=f)
