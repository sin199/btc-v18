"""Post-hoc W02 side transfer at fixed timestamps. Read-only forecasts, no training."""
import argparse
from collections import defaultdict
from pathlib import Path
import subprocess
from liquidity import HERE,ROOT,N,START,D,DAYS,prior,np,pd
import run as ledger


def interval(values,days,draw):
    total = np.bincount(days,weights=values,minlength=90)[draw].sum(1)
    count = np.bincount(days,minlength=90)[draw].sum(1)
    boot = total[count>0]/count[count>0]
    assert len(boot)>=9900
    return np.quantile(boot,[.025,.975])


def study(folder,out):
    if out.exists() or not __debug__:
        raise RuntimeError('Use a new directory and enable assertions')
    subprocess.run(['sha256sum','-c','--quiet','SHA256SUMS'],cwd=HERE,check=True)
    forecasts = pd.read_csv(folder/'decisions.csv.gz',float_precision='round_trip')
    original = pd.read_csv(folder/'alerts.csv.gz',float_precision='round_trip')
    rng = np.random.default_rng(190203)
    draw = ((rng.integers(0,90,(10000,13,1))+np.arange(7))%90).reshape(10000,-1)[:,:90]
    table = defaultdict(list)
    for k in ['bn','okx']:
        b = prior.inputs(k)[0][:N]
        cash = ledger.settlements(k,b)
        universe = [row for row in prior.targets(b[:,4],b[:,1],N) if row[0]>=START+12]
        g = forecasts[forecasts.ready&(forecasts.venue==k)].set_index('i',drop=False)
        g.index.name = None
        g['Transfer'] = np.where(g.Neutral!=0,np.sign(g.long-g.short),0)
        for base,name in [('FlowOI','Direction'),('Neutral','Transfer')]:
            a,e = ledger.measure(b,g,name,universe,cash)
            old,ev = ledger.measure(b,g,base,universe,cash)
            saved = original[(original.venue==k)&(original.method==base)]
            np.testing.assert_array_equal(saved.i,old.i)
            np.testing.assert_allclose(saved.net_bp,old.net_bp)
            # Ties abstain. Net differences are per original alert, with no trade assigned zero.
            same = a.set_index('i').reindex(old.i)
            diff = same.net_bp.fillna(0).values-old.net_bp.values
            lo,hi = interval(diff,old.i.values//D-275,draw)
            left,right = interval(a.net_bp.values,a.i.values//D-275,draw)
            table['paired'].append(dict(venue=k,base=base,method=name,n=len(a),ties=len(old)-len(a),
                       flips=(same.s.values*old.s.values<0).sum(),new_early=(e.early&~ev.early).sum(),
                       lost_early=(~e.early&ev.early).sum(),delta_net=diff.mean(),lo=lo,hi=hi,
                       net=a.net_bp.mean(),net_lo=left,net_hi=right))
            ledger.log_method(b,a,e,table,dict(venue=k,phase='transfer',method=name),DAYS)
    out.mkdir(parents=True)
    for name,rows in table.items():
        df = pd.DataFrame(rows) if isinstance(rows[0],dict) else pd.concat(rows,ignore_index=True)
        df.to_csv(out/(name+'.csv'),index=False,float_format='%.17g')
    print(pd.DataFrame(table['paired']).round(4).to_string(index=False))


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    study(args.folder,args.output)
