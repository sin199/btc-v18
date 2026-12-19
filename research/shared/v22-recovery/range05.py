"""Descriptive, post-hoc regime check. Uses already frozen matched controls."""
from pathlib import Path
import sys
from recovery import np,pd,VENUES,SOURCES,read,save,D,CUT


def build(src,ctrl,dest):
    assert __debug__
    dest.mkdir(parents=True)
    a = read(src/'candidates.csv.gz')
    ref = read(ctrl/'points.csv.gz')
    keys = ['venue','track','i']
    z = a.merge(ref[keys+['match_fresh']],on=keys,validate='1:1',how='left')
    z['gross'] = z.side*(z.fresh_close/z.fresh_entry-1)*1e4
    assert np.isfinite(z.match_fresh).all()
    np.testing.assert_array_equal(z.fresh,z.gross>0)
    summary,intervals = [],[]
    starts = np.random.default_rng(2205).integers(90,size=(10000,13))
    sample = ((starts[:,:,None]+np.arange(7))%90).reshape(10000,-1)[:,:90]
    for k in VENUES:
        for track in SOURCES:
            v = z[(z.venue==k)&(z.track==track)]
            key = dict(venue=k,track=track)
            days = (v.i-CUT)//D
            r = v.regime=='range'
            for group,mask in [('all',v.i>=CUT),('long',v.side==1),('short',v.side==-1),
                               ('separate',v.separate==1),*((f'month{j+1}',days//30==j) for j in range(3))]:
                for name,select in [('range',r),('other',~r)]:
                    g = v[mask&select]
                    summary.append(dict(**key,group=group,regime=name,n=len(g),right=g.fresh.sum(),
                        rate=g.fresh.mean(),reference=g.match_fresh.mean(),gross=g.gross.mean(),
                        net=g.fresh30_net.mean(),positive=(g.fresh30_net>0).sum()))
            def total(x):
                return np.bincount(days,weights=x,minlength=90)[sample].sum(1)
            assert min(total(r))>0 and min(total(~r))>0
            for name,mask,y in [('other',~r,v.fresh),('matched',r,v.match_fresh)]:
                delta = total(r*v.fresh)/total(r)-total(mask*y)/total(mask)
                lo,hi = np.quantile(delta,[.025,.975])
                intervals.append(dict(**key,contrast=name,estimate=v.fresh[r].mean()-y[mask].mean(),lo=lo,hi=hi))
    save(pd.DataFrame(summary),dest/'breakdown.csv')
    save(pd.DataFrame(intervals),dest/'intervals.csv')


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
