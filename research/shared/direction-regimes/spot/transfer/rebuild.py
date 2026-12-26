"""Cross-check RG09 against raw monthly ZIPs. No import from the signal or scoring module."""
from decimal import Decimal
from hashlib import sha256
from zipfile import ZipFile
import json
import numpy as np
import pandas as pd

from spot.transfer.readback import DIR, BASE
from spot.mismatch.review import compress, read_monthly
from spot.prints.rebuild import at
from spot.verify_fit import net
from spot.verify_raw import START, M, CYCLE
from spot.verify_score import close


def fees(cache, times):
    times = [int(t) for t in times]
    dates = {s for t in times for s in [(1+t//CYCLE)*CYCLE] if t+360000 < s <= t+1980000}
    fee, mark = {}, {}
    records = pd.read_csv(BASE/'sources.csv')
    for r in records.itertuples():
        if r.tag not in ('fee','mark') or r.month < '2024-12':
            continue
        filename = cache/f'{r.tag}-{r.month}.zip'
        assert sha256(filename.read_bytes()).hexdigest()==r.sha256
        with ZipFile(filename) as z,z.open(z.namelist()[0]) as stream:
            for row in stream:
                token = row.partition(b',')[0]
                if not token.isdigit():
                    continue
                stamp = int(token)
                if r.tag=='fee':
                    settle = (stamp+CYCLE//2)//CYCLE*CYCLE
                    if settle in dates:
                        assert abs(stamp-settle) <= 1000 and settle not in fee
                        fee[settle] = Decimal(row.split(b',')[2].decode())
                elif stamp+M in dates:
                    assert stamp+M not in mark
                    mark[stamp+M] = Decimal(row.split(b',')[4].decode())
    assert set(fee)==set(mark)==dates
    return {s:float(fee[s]*mark[s]) for s in fee}


def signals(cache, f, blocks):
    raw = read_monthly(cache)
    official = (f.index.values-START)//M
    prior = raw[official-1,3]
    ref = raw[official[:,None]+np.arange(37)]
    actual = compress(blocks).reshape(-1,37,7)
    broken = (actual!=ref).any(2)
    good = ~broken[:,:2].any(1)
    for lo,hi in [(0,60),(60,90)]:
        good &= blocks[:,lo:hi,7].sum(1)>0
    bad = pd.read_csv(DIR/'results/mismatch.csv')
    assert len(bad)==broken.sum()
    for row in bad.itertuples():
        i, j = f.index.get_loc(row.t), row.minute
        assert broken[i,j] and row.ms == row.t+j*M
        assert list(actual[i,j]-ref[i,j]) == list(row[-7:])
    np.testing.assert_array_equal(f.usable,good)
    inp = pd.read_csv(DIR/'locked/inputs.csv').set_index('t')
    ev = pd.read_csv(DIR/'locked/evidence.csv').set_index('t')
    assert inp.index.equals(f.index) and ev.index.equals(f.index)
    np.testing.assert_array_equal(ev.status.eq('ok'), good)
    np.testing.assert_array_equal(ev['asof'],f.index+2*M)
    np.testing.assert_array_equal(prior,inp.previous)
    np.testing.assert_array_equal(blocks[:,:90,13].sum(1),inp.jumps)
    np.testing.assert_array_equal(inp.G,f.G)
    for j in [0,1]:
        cols = ['m'+str(j+1)+'_'+c for c in ['open','high','low','close','volume','taker_buy','count']]
        np.testing.assert_array_equal(ref[:,j],ev[cols])
    features = []
    for i, (t,b) in enumerate(zip(f.index,blocks,strict=True)):
        if not good[i]:
            features.append(np.zeros(8))
            continue
        move, qty, effect = [],[],[]
        for group,label in [(b[:60],'60'),(b[60:90],'30')]:
            seq = group[group[:,7]>0]
            last = int(seq[-1,4])
            buy,sell = seq[:,5:7].sum(0)
            n = int(seq[:,8].sum())
            z = int(seq[:,7].sum())-n
            assert [last,buy,sell,n,z] == [inp.at[t, key+label] for key in ['last','buy','sell','nb','ns']]
            move.append(last)
            qty.append(net(buy,sell))
            effect.append(net(n,z)-qty[-1])
        features.append([f.at[t,'G']/1.e8,np.sign(f.at[t,'G']),
                         10000*(move[1]-prior[i])/prior[i],10000*(move[1]-move[0])/move[0],*qty,*effect])
    weights = json.loads((DIR.parent/'prints/locked/coef.json').read_text())
    for k,dim in [('A',6),('B',8)]:
        p = weights[k]
        x = np.asarray(features)[:,:dim]
        z = np.asarray(p['coef'])
        def probability_scale(v):
            return (v-p['mean'])/p['std'] @ z[:,1:].T + z[:,0]
        reflected = probability_scale(x)-probability_scale(-x)
        scores = np.rint((reflected[:,0]-reflected[:,1])*5.e7)
        np.testing.assert_allclose(scores,f[k],rtol=0,atol=1)
        np.testing.assert_array_equal(np.sign(scores),np.sign(f[k]))
    np.testing.assert_array_equal(f.F,good & (f.G<0) & (f.B>0))
    np.testing.assert_array_equal(f.short_rest,good & (f.G<0) & (f.B<=0))
    np.testing.assert_array_equal(f.long_conflict,good & (f.G>0) & (f.B<0))
    np.testing.assert_array_equal(f.A_conflict,good & (f.G<0) & (f.A>0))
    np.testing.assert_array_equal(f.prior90,good*np.sign(inp.last30-prior))
    return raw,prior,broken


def touch(w,base):
    if not base:
        return -1,0
    for j,slot in enumerate(w):
        if slot[7]:
            hi = int(slot[2]-base)*500 >= base
            lo = int(base-slot[3])*500 >= base
            if hi or lo:
                return j,int(hi)-int(lo)
    return -1,0


def endpoints(cache, f, blocks, prior, broken):
    all_quotes = pd.read_csv(DIR/'results/quotes.csv.gz')
    assert len(all_quotes)==2*len(f)
    funding = fees(cache,f.index)
    for q in all_quotes.itertuples():
        i = f.index.get_loc(q.t)
        d = q.lag
        w = blocks[i]
        assert d in (180,360)
        assert q.window_mismatch == int(broken[i].any())
        assert q.start_mismatch == broken[i,d//60] and q.end_mismatch == broken[i,d//60+30]
        assert at(w,d,0)==(q.entry_ms,q.entry,q.gap_start)
        assert at(w,d+1800,0)==(q.end_ms,q.end,q.gap_end)
        assert q.valid==q.full==int(q.entry>0 and q.end>0)
        assert q.gap_path==int(w[:d+1800,13].sum()>0)
        for target,j in [('start',d),('finish',d+1800)]:
            for side,col in [('buy',9),('sell',11)]:
                stem = target+'_'+side
                assert at(w,j,col)==tuple(getattr(q,stem+k) for k in ['_ms','','_jump'])
        assert touch(w[:d],int(prior[i]))[0]==q.pre_sec
        assert touch(w[d:d+1800],int(q.entry))==(q.hit_sec,q.side)
        start = q.t+d*1000
        settle = (start//CYCLE+1)*CYCLE
        hit = settle <= start+1800000
        amount = funding[settle] if hit else 0
        assert hit==q.events
        close([amount,amount*1000000/q.entry if q.valid else np.nan],[q.funding_usdt,q.carry_bp])
    return all_quotes
