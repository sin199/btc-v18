"""Post hoc FA06 sensitivity, no new signal. Pair months across directions and split endpoint effects."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parent
CUTOFF=pd.Timestamp('2025-12-01',tz='UTC').value//1_000_000
MONTHS=pd.date_range('2023-12-01','2026-11-01',freq='MS').strftime('%Y-%m')
LAGS=(15,45,75,89)


def counterfactuals(p):
    a=p[p.clock==15].set_index('t')
    b=p[p.clock==89].set_index('t')
    assert a.index.equals(b.index) and a.side.equals(b.side)
    common=(a.known*b.known)>0
    x=a.loc[common]
    y=b.loc[common]
    def hits(start,end):
        return ((end.exit_cents-start.entry_cents)*x.side>0).astype(int)
    base,first,last,both=hits(x,x),hits(y,x),hits(x,y),hits(y,y)
    entry=((first-base)+(both-last))/2
    finish=((last-base)+(both-first))/2
    delta=both-base
    assert np.array_equal(delta,entry+finish)
    return pd.DataFrame(dict(month=pd.to_datetime(x.index,unit='ms').strftime('%Y-%m'),side=x.side,
                             at15=base,only_start=first,only_end=last,at89=both,
                             entry=entry,endpoint=finish,change=delta))


def fixed_four(part,span):
    pivot=part.groupby('t').known.sum()
    common=part[part.t.isin(pivot.index[pivot==4])]
    rows=[]
    for s in [0,1,-1]:
        group=common[(s==0)|(common.side==s)]
        for d in LAGS:
            z=group[group.clock==d]
            assert len(z)*4==len(group)
            rows.append(dict(span=span,side=s,clock=d,n=len(z),right=z.right.sum(),accuracy=z.right.mean(),
                             at_least_five=z.five.sum(),flat=z.flat.sum(),gross=z.gross.mean(),
                             net_n=z.net.count(),net=z.net.mean(),stress=z.stress.mean()))
    return rows


def review(data):
    earlier=data[data.t<CUTOFF]
    later=data[data.t>=CUTOFF]
    contrasts,components,series,calendar=[],[],[],[]
    ref=pd.read_csv(ROOT/'clock_result/latency.csv')
    for label,p,months in [('prior',earlier,MONTHS[:24]),('published_year',later,MONTHS[24:]),('full',data,MONTHS)]:
        series.extend(fixed_four(p,label))
        table=counterfactuals(p)
        length=len(months)
        draw=np.random.default_rng(261236).integers(0,length,(10000,length))
        samples={}
        mean={}
        for s in [0,1,-1]:
            z=table[(s==0)|(table.side==s)]
            total=z.change.sum()
            n=len(z)
            month_data=z.groupby('month').change.agg(['sum','size']).reindex(months,fill_value=0)
            num=month_data['sum'].values
            den=month_data['size'].values
            assert den.sum()==n and num.sum()==total
            count=den[draw].sum(axis=1)
            samples[s]=np.divide(num[draw].sum(axis=1),count,out=np.full(len(count),np.nan),where=count!=0)
            mean[s]=total/n
            loo=(total-num)/(n-den)
            row=ref[(ref.span==label)&(ref.side==s)].iloc[0]
            assert n==row.paired and z.at15.sum()==row.at15 and z.at89.sum()==row.at89
            assert z.only_start.sum()==row.entry_only and abs(mean[s]-row.delta)<1.e-10
            components.append(dict(span=label,side=s,n=n,at15=z.at15.sum(),only_start=z.only_start.sum(),
                                   only_end=z.only_end.sum(),at89=z.at89.sum(),change=total,delta=mean[s],
                                   start_first=(z.only_start-z.at15).sum(),start_last=(z.at89-z.only_end).sum(),
                                   avg_start=z.entry.sum(),avg_end=z.endpoint.sum(),
                                   omit_one_low=loo.min(),omit_one_high=loo.max(),
                                   worse_months=(num<0).sum(),better_months=(num>0).sum(),tied_months=(num==0).sum()))
            if label=='full':
                calendar.extend(dict(side=s,month=m,n=b,change=a,omit_one=rate)
                                for m,a,b,rate in zip(months,num,den,loo,strict=True))
        diff=samples[-1]-samples[1]
        lo,hi=np.nanquantile(diff,[.025,.975])
        contrasts.append(dict(span=label,long_delta=mean[1],short_delta=mean[-1],
                              short_minus_long=mean[-1]-mean[1],low=lo,high=hi,
                              draws=np.isfinite(diff).sum()))
    return dict(contrast=pd.DataFrame(contrasts),parts=pd.DataFrame(components),
                common=pd.DataFrame(series),months=pd.DataFrame(calendar))


if __name__=='__main__':
    assert __debug__
    out=Path(sys.argv[1])
    tables=review(pd.read_csv(ROOT/'clock_prices/ledger.csv.gz'))
    out.mkdir(exist_ok=False)
    for name,table in tables.items():
        table.to_csv(out/(name+'.csv'),index=False)
    print(tables['contrast'].to_string(index=False))
    print(tables['parts'].query("span=='full'").to_string(index=False))
    print(tables['common'].query("span=='full' and side==0").to_string(index=False))
