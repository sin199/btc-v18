"""Explain observability separately from signed price changes on the frozen one-year times."""
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
from check_inputs import ROOT, M, utc

CUT=utc('2025-12-01')
DAY=1440*M
TAGS=('P','F','S','FA01','X','I','RX','RI','BX','BI')


def frames():
    fills=pd.read_csv(ROOT/'fill_sources.csv')
    ticks=pd.read_csv(ROOT/'tick_sources.csv')
    bars=pd.read_csv(ROOT/'reconciled/lock.csv.gz')
    original=pd.read_csv(ROOT/'outside.csv')
    signals=pd.read_csv(ROOT/'locked/decisions.csv.gz').query('t>=@CUT').reset_index(drop=True)
    assert np.array_equal(bars.t,signals.t) and np.array_equal(bars.t,original.t)
    for col in ('agg_valid','raw_strict','raw_valid','agg_whole_bad'):
        signals[col]=bars[col]
    for name in TAGS:
        if name not in signals:
            signals[name]=(original if name in ('X','I') else bars)[name]
            signals[name+'_side']=-signals.s
    signals['day']=pd.to_datetime(signals.t,unit='ms').dt.strftime('%Y-%m-%d')
    signals['week']=(signals.t-CUT)//(7*DAY)
    flags=['agg_valid','raw_strict','raw_valid','agg_whole_bad',*TAGS]
    counts=signals.groupby('day')[flags].sum()
    counts['candidates']=signals.groupby('day').size()
    daily=fills[['day','rows','day_id_gaps']].set_index('day')
    daily['per_million']=daily.day_id_gaps*1.e6/daily.rows
    daily['aggregate_rows']=ticks.set_index('day').rows
    daily=daily.join(counts,how='left').fillna(0)
    assert len(daily)==365 and len(signals)==4611
    for field in [*flags,'candidates']:
        daily[field]=daily[field].astype(int)
    months=daily.groupby(daily.index.str[:7]).sum(numeric_only=True)
    months.index.name='month'
    months['per_million']=months.day_id_gaps*1.e6/months.rows
    return daily.reset_index(),months.reset_index(),signals


def compare(signals):
    a=pd.read_csv(ROOT/'arrival/arrival.csv.gz')
    b=pd.read_csv(ROOT/'raw_result/arrival.csv.gz')
    key=['t','delay']
    q=a.merge(b,on=key,validate='one_to_one',suffixes=('_a','_b'))
    q=q.merge(signals,on='t',validate='many_to_one')
    assert len(q)==len(signals)*2
    result=[]
    for name in TAGS:
        for sec in (15,89):
            schedule=q[(q[name]==1)&(q.delay==sec)]
            for side in (0,1,-1):
                x=schedule if not side else schedule[schedule[name+'_side']==side]
                pred=x[name+'_side']
                da=x.exit_a-x.entry_a
                db=x.exit_b-x.entry_b
                ok_a=da.notna()
                ok_b=db.notna()
                both=ok_a&ok_b
                ha=(da*pred>0)
                hb=(db*pred>0)
                common=(hb&both).sum()-(ha&both).sum()
                gain=(hb&~ok_a).sum()
                loss=(ha&~ok_b).sum()
                assert common+gain-loss==hb.sum()-ha.sum()
                assert len(x)>0
                result.append(dict(rule=name,delay=sec,side=side,n=len(x),days=x.day.nunique(),
                                  months=x.day.str[:7].nunique(),weeks=x.week.nunique(),first=x.day.min(),last=x.day.max(),
                                  agg_right=ha.sum(),raw_right=hb.sum(),agg_missing=(~ok_a).sum(),raw_missing=(~ok_b).sum(),
                                  paired=both.sum(),paired_agg=ha[both].sum(),paired_raw=hb[both].sum(),
                                  common_gain=common,only_raw_hit=gain,only_agg_hit=loss,
                                  both_missing=(~ok_a&~ok_b).sum(),unequal_sign=(both&(np.sign(da)!=np.sign(db))).sum(),
                                  official=hb.mean(),raw_known_only=hb[ok_b].mean(),optimistic=(hb|~ok_b).mean()))
    return pd.DataFrame(result)


def verify(by_day,months,table):
    # Compare to the separately implemented result table on the exact same original schedule.
    other=pd.read_csv(ROOT/'raw_result/summary.csv').set_index(['rule','delay_sec','side'])
    assert len(other)==len(table) and len(months)==12
    for r in table.itertuples():
        check=other.loc[r.rule,r.delay,r.side]
        assert (r.n,r.agg_right,r.raw_right,r.raw_missing)==(check.n,check.agg_same_times,check.right,check.unknown)
        assert r.raw_right==r.paired_raw+r.only_raw_hit
        assert r.agg_right==r.paired_agg+r.only_agg_hit
        assert r.official<=r.raw_known_only<=r.optimistic
        if r.side==0:
            assert r.days==(by_day[r.rule]>0).sum() and r.months==(months[r.rule]>0).sum()
            assert r.n==by_day[r.rule].sum()==months[r.rule].sum()


if __name__=='__main__':
    assert __debug__
    for tag in ('QUALITY','OUTSIDE','RAW-LOCK','FILLS','RAW-RESULTS','DELIVERY'):
        subprocess.run(['sha256sum','-c','--quiet',tag+'.sha256'],cwd=ROOT,check=True)
    days,months,grid=frames()
    stats=compare(grid)
    verify(days,months,stats)
    folder=Path(sys.argv[1])
    folder.mkdir(exist_ok=False)
    for name,df in [('days',days),('months',months),('attribution',stats)]:
        df.to_csv(folder/(name+'.csv'),index=False)
    subset=['rule','n','days','months','paired','paired_agg','paired_raw','only_raw_hit','only_agg_hit',
            'unequal_sign','raw_known_only','optimistic']
    print(stats.query('side==0 and delay==89')[subset].to_string(index=False))
