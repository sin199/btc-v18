"""Post-decision participation benchmark. Recompute stratum weights in each draw."""
from source13 import D,np,pd
from functools import lru_cache


@lru_cache(maxsize=2)
def bootstrap(n):
    rng = np.random.default_rng(191313)
    w = np.zeros((10000,n),dtype=np.uint8)
    for j in range(0,10000,200):
        starts = rng.integers(n,size=(200,(n+6)//7,1))
        ix = ((starts+np.arange(7))%n).reshape(200,-1)[:,:n]+np.arange(200)[:,None]*n
        w[j:j+200] = np.bincount(ix.ravel(),minlength=n*200).reshape(200,n)
    assert (w.sum(1)==n).all()
    return w.astype(float)


def paired(a,lo,hi):
    z = a[a.priced].copy()
    n = (hi-lo)//D
    daily = np.zeros((n,8,4))
    j = (z.i.to_numpy()-lo)//D
    group = ((z.hour-9)*4+(z.side>0)*2+(z.ret_bp.abs()>=50-1e-8)).to_numpy(int)
    pnl = z.net_bp.to_numpy()
    sel = (z.reason=='divergence').to_numpy(int)
    assert np.isin(group,np.arange(8)).all()
    np.add.at(daily,(j,group),np.column_stack([np.ones(len(z)),pnl,sel,pnl*sel]))
    draws = (bootstrap(n)@daily.reshape(n,-1)).reshape(10000,8,4)
    rows = np.concatenate([daily.sum(0)[None,:,:],draws])
    total,net,keep,actual = rows.transpose(2,0,1)
    assert (keep<=total).all()
    expected = np.divide(net,total,out=np.zeros_like(net),where=total>0)*keep
    number = keep.sum(1)
    assert number[0]>0
    valid = number>0
    observed = actual[valid].sum(1)/number[valid]
    null = expected[valid].sum(1)/number[valid]
    records = []
    for g in range(8):
        records.append(dict(hour=9+g//4,side=1 if (g//2)%2 else -1,
                            large=bool(g%2),price_n=total[0,g],absorb_n=keep[0,g],
                            price_sum=net[0,g],absorb_sum=actual[0,g],matched_sum=expected[0,g]))
    summary = dict(price_n=len(z),absorb_n=sel.sum(),valid=valid.sum()-1,
                   matched_bp=null[0],price_bp=pnl.mean(),abstain_cost_bp=pnl[sel==0].sum()/n,
                   selected_daily_bp=actual[0].sum()/n,price_daily_bp=pnl.sum()/n)
    for label,x in [('net',observed),('gain',observed-null)]:
        summary[label+'_bp'] = x[0]
        summary[label+'_low'],summary[label+'_high'] = np.quantile(x[1:],[.00625,.99375])
    return summary,records
