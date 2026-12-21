"""Paired change from using A1 for timing only, per venue and year."""
from pathlib import Path
import argparse
from model import ROOT, np, pd


def run(ledgers, out):
    g = pd.concat([pd.read_csv(path,float_precision='round_trip') for path in ledgers])
    starts = np.random.default_rng(2302).integers(0,90,(10000,13))
    days = ((starts[:,:,None]+np.arange(7))%90).reshape(len(starts),-1)[:,:90]
    rows = []
    for (year,venue),frame in g[g.rule=='V23'].groupby(['year','venue']):
        def measure(calendar):
            group = frame[frame.calendar==calendar]
            daily = group.groupby('day').hit15.agg(['sum','size']).reindex(range(275,365),fill_value=0)
            counts = daily.values[days].sum(axis=1)
            return group,counts[:,0]/counts[:,1]
        a,ra = measure('A1')
        b,rb = measure('V23')
        lo,hi = np.percentile(ra-rb,[2.5,97.5])
        rows.append(dict(year=year,venue=venue,common=len(set(a.i)&set(b.i)),base=len(b),hybrid=len(a),
                    base_hit=b.hit15.sum(),hybrid_hit=a.hit15.sum(),delta=a.hit15.mean()-b.hit15.mean(),
                    lo=lo,hi=hi,old_late=b.state15.eq('late').sum(),new_late=a.state15.eq('late').sum(),
                    base_long=b[b.side==1].hit15.sum(),hybrid_long=a[a.side==1].hit15.sum(),
                    base_short=b[b.side==-1].hit15.sum(),hybrid_short=a[a.side==-1].hit15.sum(),
                    base_joint=b.joint15.sum(),hybrid_joint=a.joint15.sum()))
    summary = pd.DataFrame(rows)
    summary.to_csv(out,index=False,mode='x')
    print(summary.to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    args = p.parse_args()
    run([ROOT/f/'results/ledger.csv' for f in ('.','prior')],args.out)
