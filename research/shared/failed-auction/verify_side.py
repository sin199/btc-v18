"""Direct recount from individual prices for the post hoc direction and calendar checks."""
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

from check_clocks import assert_row

ROOT=Path(__file__).resolve().parent
ALL=pd.date_range('2023-12-01',periods=36,freq='MS').strftime('%Y-%m').tolist()
SPAN={'prior':ALL[:24],'published_year':ALL[24:],'full':ALL}


def read():
    data=pd.read_csv(ROOT/'clock_prices/ledger.csv.gz')
    data['month']=pd.to_datetime(data.t,unit='ms').dt.strftime('%Y-%m')
    data['hit']=((data.exit_cents-data.entry_cents)*data.side>0).astype(int)
    timed={r:(z.set_index('clock')) for r,z in data.groupby('t')}
    changes=[]
    complete=[]
    for t,v in timed.items():
        a,b=v.loc[15],v.loc[89]
        if not a.known or not b.known:
            continue
        result=[]
        for x,y in [(a,a),(b,a),(a,b),(b,b)]:
            result.append(int((y.exit_cents-x.entry_cents)*a.side>0))
        changes.append((t,a.month,a.side,*result))
        if v.known.min():
            complete.append(t)
    c=pd.DataFrame(changes,columns=['t','month','side','before','entry','exit','after'])
    c['delta']=c.after-c.before
    return data,c,data[data.t.isin(complete)]


def review():
    data,c,complete=read()
    parts=pd.read_csv(ROOT/'side_result/parts.csv')
    for r in parts.itertuples():
        z=c[c.month.isin(SPAN[r.span])&((r.side==0)|(c.side==r.side))]
        diff=z.delta
        delta_a=z.entry-z.before
        delta_b=z.after-z.exit
        avg=(delta_a.sum()+delta_b.sum())/2
        months=[diff[z.month!=m].mean() for m in SPAN[r.span]]
        signs=Counter(int(np.sign(diff[z.month==m].sum())) for m in SPAN[r.span])
        assert_row(r,n=len(z),at15=z.before.sum(),at89=z.after.sum(),only_start=z.entry.sum(),only_end=z.exit.sum(),
                   change=diff.sum(),delta=diff.mean(),start_first=delta_a.sum(),start_last=delta_b.sum(),
                   avg_start=avg,avg_end=diff.sum()-avg,omit_one_low=min(months),omit_one_high=max(months),
                   worse_months=signs[-1],better_months=signs[1],tied_months=signs[0])
    for r in pd.read_csv(ROOT/'side_result/months.csv').itertuples():
        z=c[(c.side==r.side)|(r.side==0)]
        in_month=z.month==r.month
        assert_row(r,n=in_month.sum(),change=z.delta[in_month].sum(),omit_one=z.delta[~in_month].mean())
    for r in pd.read_csv(ROOT/'side_result/common.csv').itertuples():
        x=complete[complete.month.isin(SPAN[r.span])&((r.side==0)|(complete.side==r.side))&(complete.clock==r.clock)]
        assert_row(r,n=len(x),right=x.hit.sum(),accuracy=x.hit.mean(),at_least_five=x.five.sum(),
                   gross=x.gross.mean(),net=x.net.mean(),stress=x.stress.mean(),flat=x.flat.sum(),net_n=x.net.count())
    for r in pd.read_csv(ROOT/'side_result/contrast.csv').itertuples():
        months=SPAN[r.span]
        n=len(months)
        sampled=np.random.default_rng(261236).integers(0,n,(10000,n))
        w=np.array([np.bincount(u,minlength=n) for u in sampled])
        gain=[]
        for s in (-1,1):
            g=c[c.side==s].groupby('month').delta.agg(['sum','size']).reindex(months,fill_value=0)
            gain.append((w@g['sum'].values)/(w@g['size'].values))
        lo,hi=np.nanpercentile(gain[0]-gain[1],[2.5,97.5])
        assert_row(r,low=lo,high=hi,short_minus_long=r.short_delta-r.long_delta)
    keep=pd.read_csv(ROOT/'received.csv').set_index('t').keep
    m=data[data.clock==89].join(keep,on='t')
    for r in pd.read_csv(ROOT/'calendar89/summary.csv').itertuples():
        x=m[m.month.isin(SPAN[r.span])&((r.group=='all')|(m.keep==1))]
        count=x.groupby('month').hit.agg(['size','sum']).reindex(SPAN[r.span],fill_value=0)
        frequency=count['size']>=20
        accuracy=(count['sum']/count['size'])>=.7
        need=[]
        for s in (1,-1):
            a=x[x.side==s]
            need.append(max(0,int(np.ceil(.7*len(a)))-a.hit.sum()))
        assert_row(r,n=len(x),correct=x.hit.sum(),at20=frequency.sum(),at70=accuracy.sum(),
                   both=(accuracy&frequency).sum(),need_long=need[0],need_short=need[1],need_total=sum(need))
    return len(c),len(complete)//4


if __name__=='__main__':
    assert __debug__
    print('Verified paired times and common four-clock times:',review())
