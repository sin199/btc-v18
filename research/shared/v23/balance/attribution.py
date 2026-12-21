"""Post-hoc mechanical benchmark. Not a predictor or significance test."""
import argparse
from collections import Counter
from pathlib import Path

from balance import HERE, WINDOWS, check, np, pd


def rotation(g):
    dist=np.array([1.])
    origin=0
    mean=0.
    actual=0
    changed=0
    for _,part in g.groupby(['week','price']):
        flips=part.price.ne(part.rolling60).to_numpy().astype(int)
        gain=part.flip_gain.to_numpy()
        moves=Counter(int(gain@np.roll(flips,j)) for j in range(len(part)))
        lo,hi=min(moves),max(moves)
        freq=np.array([moves[j]/len(part) for j in range(lo,hi+1)])
        dist=np.convolve(dist,freq)
        origin+=lo
        mean+=flips.sum()*gain.mean()
        actual+=int(gain@flips)
        changed+=flips.sum()
    support=origin+np.arange(len(dist))
    assert abs(dist.sum()-1)<1e-10 and abs(mean-support@dist)<1e-9
    low,high=support[np.searchsorted(dist.cumsum(),[.025,.975])]
    return dict(n=len(g),changed=changed,actual=actual,expected=mean,extra=actual-mean,
                reference_low=low,reference_high=high)


def run(out):
    check('RESULTS')
    check('CALLS')
    calls=pd.read_csv(HERE/'forecasts/calls.csv')
    legs=pd.read_csv(HERE/'results/ledger.csv.gz')
    pr=legs[legs.rule=='price']
    z=calls.merge(pr[['t','venue','state15','side35']],on=['t','venue'],validate='1:1')
    assert len(z)==len(calls)
    z['flip_gain']=np.where(z.state15.eq('eligible'),-z.side35*z.price,0)
    z['week']=(z.day-z.window.map({k:a for k,(a,_) in WINDOWS.items()}))//7
    rows=[]
    for (w,y,k),g in z.groupby(['window','year','venue']):
        stat=rotation(g.sort_values('t'))
        rows.append(dict(window=w,year=y,venue=k,**stat))
    table=pd.DataFrame(rows)
    table.to_csv(out,mode='x',index=False)
    print(table.round(2).to_string(index=False))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
