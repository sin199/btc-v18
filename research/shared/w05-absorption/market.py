"""Align each venue's archived and additional minute bars to the W03 decision clock."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
W04 = HERE.parent/'w04-silence'
sys.path.insert(0,str(W04))
from signals import (np,pd,W03,W01,ROOT,old,prior,bars,neutral,reference,inputs_check,
                     N,D,F,T,lag,StandardScaler,LogisticRegression)
from sklearn.linear_model import Ridge
# Prefer local study and audit helpers over similarly named upstream modules.
sys.path.insert(0,str(HERE))

END = N+480


def check():
    inputs_check()
    subprocess.run(['sha256sum','-c','--quiet','INPUTS.sha256'],cwd=HERE,check=True)


def phases(k):
    out = {'main':(275*D,N,(275,305,335)),'earlier':(245*D,275*D,(245,)),
           'extra':(N,END,(365,))}
    if k=='bn':
        out['older'] = (95*D,245*D,(95,125,155,185,215))
    return out


def read_csv(path):
    return pd.read_csv(path,low_memory=False,float_precision='round_trip')


def market(k):
    b = bars(k)[:END]
    extra = read_csv(HERE/'inputs/minutes.csv.gz')
    extra = extra[extra.venue==k]
    np.testing.assert_array_equal(extra.t,T+N*F+np.arange(2400)*60000)
    x = {key:extra[key].to_numpy().reshape(-1,5) for key in ('o','h','l','c','v','buy')}
    if k=='bn':
        with np.load(ROOT/'minute.npz') as z:
            v,buy,c = [z[name] for name in ('v','buy','c')]
        ids = np.ones(N,bool)
        prices = c[:,-1]==b[:N,4]
        qty = np.fromfile(ROOT/'binance.bin','<f8').reshape(N,10)[:,7]
        flow = np.isclose(qty,buy.sum(1),atol=1e-6,rtol=1e-7)
        start = 0
    else:
        start = 184*D
        a = np.pad(np.load(ROOT/'okx-minute.npz')['a'],((start,0),(0,0),(0,0)),constant_values=np.nan)
        n,first,last,o,h,l,c,v,buy = a.transpose(2,0,1)[:9]
        ids = ((last-first+1==n)&(n>0)).all(1)&(last[:,:-1]+1==first[:,1:]).all(1)
        prices = (o[:,0]==b[:N,1])&(h.max(1)==b[:N,2])&(l.min(1)==b[:N,3])&(c[:,-1]==b[:N,4])
        flow = np.ones(N,bool)
        assert extra.first_id.iloc[0]==last[-1,-1]+1
        assert (extra.last_id-extra.first_id+1==extra.n).all()
        np.testing.assert_array_equal(extra.last_id.values[:-1]+1,extra.first_id.values[1:])
    ext = np.column_stack([x['o'][:,0],x['h'].max(1),x['l'].min(1),x['c'][:,-1]])
    prices = np.r_[prices,np.isclose(b[N:,1:5],ext,rtol=0,atol=1e-6).all(1)]
    ids = np.r_[ids,np.ones(END-N,bool)]
    day = read_csv(W01/'inputs/day.csv')
    official = day.loc[day.venue==k,'buy'].values
    last = read_csv(HERE/'inputs/taker.csv')
    last = last[last.venue==k]
    np.testing.assert_array_equal(last.t,b[N+D:,0])
    flow = np.r_[flow,np.isclose(np.r_[official,last.buy],x['buy'].sum(1),rtol=1e-7,atol=1e-6)]
    flow[N+D:] &= np.isclose(last.v,b[N+D:,5],atol=1e-6,rtol=1e-7)
    c,v,buy = [np.vstack([a,x[name]]) for a,name in [(c,'c'),(v,'v'),(buy,'buy')]]
    volume = np.isclose(v.sum(1),b[:,5],atol=1e-6,rtol=1e-7)
    sane = ((v>0)&(buy>=0)&(buy<=v)&(c>0)).all(1)
    good = sane&ids&prices&volume&flow
    tested = np.arange(start,END)
    bad = tested[~good[tested]]
    issues = pd.DataFrame(dict(venue=k,i=bad,t=b[bad,0].astype(int),sane=sane[bad],ids=ids[bad],
        prices=prices[bad],volume=volume[bad],buy_check=flow[bad],delta_btc=v[bad].sum(1)-b[bad,5]))
    reported_v = b[:,5].copy()
    reported_v[N+D:] = last.v
    reported_buy = np.r_[np.full(N,np.nan),official,last.buy]
    issues['stat_volume_minus_tape'] = reported_v[bad]-v[bad].sum(1)
    issues['stat_buy_minus_tape'] = reported_buy[bad]-buy[bad].sum(1)
    for z in (c,v,buy):
        z[~good] = np.nan
    coverage = []
    for label,left,right in [('archive',start,N),('extra',N,END)]:
        coverage.append(dict(venue=k,source=label,start=left,end=right,checked=right-left,
                             missing=left if label=='archive' else 0,valid=good[left:right].sum()))
    return b,(c,v,buy),issues,coverage


def baseline(k):
    ref = reference(k,read_csv(W03/'results/paths.csv.gz'))
    out = []
    for phase in ('main','earlier','extra'):
        z = neutral(k,ref,phase)
        out.append(z[~z.cal])
    grid = pd.concat(out).sort_values('i').set_index('i')
    assert grid.index.is_unique
    verify = read_csv(W03/'results/decisions.csv.gz')
    valid = verify[(verify.venue==k)&verify.ready]
    np.testing.assert_array_equal(grid.loc[valid.i,'Neutral'],valid.Neutral)
    return grid


if __name__=='__main__':
    check()
    for venue in ('bn','okx'):
        _,_,issues,coverage = market(venue)
        print(coverage)
        print(issues.to_string(index=False))
