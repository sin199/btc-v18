"""Point-in-time inputs. No account, network or site dependencies."""
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
W05 = HERE.parent/'w05-absorption'
OLD = HERE.parent/'v22-exits'
sys.path.insert(0,str(OLD))
from source22 import np,pd,read,history,T,F,D,START,END,LEFT,CUT,N

M = F//5
assert M==60000 and D==288


def tape(k):
    _,b,_ = history(k)
    f = read(W05/'inputs/minutes.csv.gz').query('venue==@k')
    np.testing.assert_array_equal(f.t,T+N*F+M*np.arange(2400))
    cols = ['o','h','l','c','v','buy']
    tail = f[cols].to_numpy()
    z = np.load(HERE/'inputs/minutes.npz')
    if k=='bn':
        with np.load(ROOT/'minute.npz') as v:
            c = v['c'].reshape(-1,1)
            old = np.column_stack([np.round(c+z['bn']/10,1),c,v['v'].ravel(),v['buy'].ravel()])
        unavailable = []
    else:
        left = read(W05/'history/minutes.csv.gz')
        np.testing.assert_array_equal(left.t,T+M*np.arange(184*D*5))
        with np.load(ROOT/'okx-minute.npz') as v:
            right = v['a'].reshape(-1,12)
        left_m = np.column_stack([left[['o','h','l','c']],left.sats/1e8,left.buy_sats/1e8])
        old = np.vstack([left_m,right[:,3:9]])
        first,last,n = [np.r_[left[a],right[:,j],f[s]] for a,j,s in
                        [('first',1,'first_id'),('last',2,'last_id'),('trades',0,'n')]]
        broken = (last-first+1!=n)|np.r_[False,first[1:]!=last[:-1]+1]
        broken[:len(left)] |= left.consecutive!=1
        assert set(np.flatnonzero(broken)//5)<={8330}
        # Official bars for prices only. Never reconstruct taker direction from OHLC.
        g = z['okx_gaps']
        rows = ((g[:,0]-T)//M).astype(int)
        np.testing.assert_array_equal(rows,np.r_[8330*5:8331*5,65784*5:65785*5])
        old[rows,:4] = g[:,1:5]
        unavailable = [8330,65784,105297,105298,105436,105437,105597,105598]
    feed = z[k+'_tail']
    z.close()
    stop = (END-N)*5+40
    n = stop-len(feed)
    np.testing.assert_array_equal(feed[:,0],T+N*F+M*np.arange(n,stop))
    np.testing.assert_array_equal(feed[:2400-n,1:5],tail[n:,:4])
    new = np.full((stop-2400,6),np.nan)
    new[:,:feed.shape[1]-1] = feed[2400-n:,1:]
    allm = np.vstack([old,tail,new])
    price = allm[:,:4]
    assert len(price)==END*5+40 and np.isfinite(price).all()
    o,h,l,c = price.T
    assert (l>0).all() and (l<=np.minimum(o,c)).all() and (h>=np.maximum(o,c)).all()
    grouped = price.reshape(-1,5,4)
    check = np.column_stack([o[::5],grouped[:,:,1].max(1),grouped[:,:,2].min(1),c[4::5]])
    np.testing.assert_array_equal(check,b[:len(check),1:5])
    qty = allm[:END*5,4:].copy()
    qty.reshape(-1,5,2)[unavailable] = np.nan
    v,buy = qty.T
    good = np.isfinite(v)&np.isfinite(buy)
    assert (v[good]>0).all() and (buy[good]>=0).all() and (buy[good]<=v[good]+1e-9).all()
    use = good.reshape(-1,5).all(1)
    np.testing.assert_allclose(v.reshape(-1,5).sum(1)[use],b[:END,5][use],rtol=1e-7,atol=1e-6)
    d1 = read(OLD/f'results/{k}-D1.csv.gz')
    alert = read(OLD/f'results/{k}-alert.csv.gz')
    np.testing.assert_array_equal(d1.i,np.arange(START,END))
    assert alert.i.is_unique and alert.i.between(LEFT,N-1).all()
    base = np.zeros(END,int)
    base[START:] = d1.side
    calls = np.zeros(END,int)
    calls[alert.i] = alert.side
    return b[:END],price,qty,base,calls
