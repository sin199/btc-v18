"""Descriptive calendar counts for the original goal, without any new decisions or rankings."""
from pathlib import Path
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parent
SPAN = [('prior',0,24),('published_year',24,36),('full',0,36)]


def calculate():
    table = pd.read_csv(ROOT/'clock_result/monthly.csv')
    summary = pd.read_csv(ROOT/'clock_result/summary.csv')
    assert len(table)==72 and not table.duplicated(['month','side']).any()
    calendar = pd.date_range('2023-12-01',periods=36,freq='MS').strftime('%Y-%m')
    details, rows = [], []
    for group,n,h in [('all','n','correct'),('kept','kept','hits')]:
        nside = table.pivot(index='month',columns='side',values=n).reindex(calendar)
        hside = table.pivot(index='month',columns='side',values=h).reindex(calendar)
        assert nside.notna().all().all() and (nside>=hside).all().all()
        count=nside.sum(axis=1)
        correct=hside.sum(axis=1)
        ok=(count>=20)&(10*correct>=7*count)
        sides_ok=((nside>0)&(10*hside>=7*nside)).all(axis=1)
        details.append(pd.DataFrame(dict(group=group,month=calendar,n=count,correct=correct,
                          long_n=nside[1],long_hit=hside[1],short_n=nside[-1],short_hit=hside[-1],
                          volume=(count>=20).astype(int),hit70=((count>0)&(10*correct>=7*count)).astype(int),
                          both=ok.astype(int),both_with_sides=(ok&sides_ok).astype(int))))
        for span,start,stop in SPAN:
            chosen=slice(start,stop)
            a=count.iloc[chosen]
            c=correct.iloc[chosen]
            side_n=nside.iloc[chosen].sum()
            side_h=hside.iloc[chosen].sum()
            record=summary[(summary.group==group)&(summary.span==span)&(summary.clock==89)&(summary.side==0)].iloc[0]
            assert a.sum()==record.n and c.sum()==record.right
            # Minimum reclassifications for the same number of long and short alerts.
            need=((side_n*7+9)//10-side_h).clip(lower=0)
            rows.append(dict(span=span,group=group,months=len(a),monthly=a.mean(),min_n=a.min(),max_n=a.max(),
                             at20=(a>=20).sum(),at70=((a>0)&(10*c>=7*a)).sum(),both=ok.iloc[chosen].sum(),
                             both_with_sides=(ok&sides_ok).iloc[chosen].sum(),n=a.sum(),correct=c.sum(),
                             need_long=need[1],need_short=need[-1],need_total=need.sum(),
                             upper_including_missing=(record.right+record.unknown)/record.n))
    return pd.DataFrame(rows),pd.concat(details,ignore_index=True)


if __name__=='__main__':
    assert __debug__
    dest=Path(sys.argv[1])
    stats,detail=calculate()
    dest.mkdir(exist_ok=False)
    stats.to_csv(dest/'summary.csv',index=False)
    detail.to_csv(dest/'monthly.csv',index=False)
    print(stats.to_string(index=False))
