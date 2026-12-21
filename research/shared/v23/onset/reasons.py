"""Post-hoc accounting only. Partition by the first failed check, not by eventual P&L."""
import argparse
from pathlib import Path
from feed import HERE, D, WINDOWS, verify, bars, np, pd
from learn import read


def run(out):
    verify('RESULTS')
    df=read(HERE/'results/events.csv.gz')
    rows=[]
    for venue,subset in df.groupby('venue'):
        r=np.log(bars(venue).close).diff()*1e4
        rms=np.sqrt((r*r).rolling(12).mean()).to_numpy()
        for (y,w),g in subset.groupby(['year','window']):
            kept=g['select']!=0
            weeks=(g.i//D-WINDOWS[w][0])//7
            pr=kept.groupby([weeks,g['all']]).transform('mean')
            code=np.select([g.first25<0,g.first25<11,g.touch==0,g.close_side==0,g.close_side!=g.touch,
                            g.eligible15==0],['no_touch','early','ambiguous','no_close','opposite','repriced'],'valid')
            assert np.array_equal(code=='valid',g.eligible15.ne(0))
            assert np.array_equal(code=='repriced',g.initial15.ne(0)&g.eligible15.eq(0))
            for action,mask in [('kept',kept),('silent',~kept)]:
                p=pr if action=='kept' else 1-pr
                causes={s:int(sum(code[mask]==s)) for s in ['no_touch','early','ambiguous','no_close','opposite','repriced','valid']}
                assert sum(causes.values())==sum(mask)
                rows.append(dict(venue=venue,year=y,window=w,action=action,n=sum(mask),**causes,
                     early_expected=p[code=='early'].sum(),correct=int(sum(g.loc[mask,'all']==g.loc[mask,'eligible15'])),
                     median_rms_bp=np.median(rms[g.j.values[mask]])))
    table=pd.DataFrame(rows)
    table.to_csv(out,index=False,mode='x')
    print(table[table.window=='C'].round(2).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
