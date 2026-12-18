"""Independent UTC cluster counts, signed correction checks and Chinese event report."""
from verify import ROOT,read,Path,subprocess,argparse,pd,np,D


def weights(n,seed):
    starts = np.random.default_rng(seed).integers(0,n,(10000,(n+6)//7))
    w = np.zeros((10000,n),np.int16)
    for j in range(n):
        np.add.at(w,(np.arange(len(starts)),(starts[:,j//7]+j%7)%n),1)
    return w


def compare(d,record):
    ok = d[np.isfinite(d)]
    assert len(ok)==record.valid
    np.testing.assert_allclose(np.percentile(ok,[.3125,99.6875]),[record.lo,record.hi],atol=1e-12)


def ratio(x,y):
    return np.divide(x,y,out=np.full(len(y),np.nan),where=y>0)


def main(out):
    if not __debug__ or out.exists():
        raise RuntimeError('Use assertions and a new destination')
    for name in ['SHA256SUMS','TIMING.sha256']:
        subprocess.run(['sha256sum','--quiet','-c',name],cwd=ROOT,check=True)
    data = {key:read(key+'.csv') for key in ['results/paired','results/tests','timing/tests',
             'timing/pairs','timing/calls','results/summary','results/decisions']}
    # All event endpoints independently derived from the hourly shock rule.
    from verify import events
    prior = read('../w11-expansion/inputs/earlier.csv.gz')
    w = weights(270,1912051)
    v = weights(240,1912052)
    exports = []
    for (k,start),rows in data['results/paired'].groupby(['venue','start']):
        def get(key):
            t = data[key]
            return t[(t.venue==k)&(t.start==start)]
        for r in get('results/tests').itertuples():
            a = rows[rows.scope==r.scope]
            diff = (a.split==a.side).astype(int)-(a[r.control]==a.side).astype(int)
            mult = w[:,a.e.to_numpy()//D-95]
            compare(ratio((mult*diff.to_numpy()).sum(1),mult.sum(1)),r)
        if start=='2024-12-16':
            b = prior[prior.venue==k][list('tohlcv')].to_numpy()
        else:
            file = 'binance.bin' if k=='bn' else 'okx.bin'
            b = np.fromfile(ROOT/'../..'/file,dtype='<f8').reshape(365*D,-1)
        ids = [e for e,*_ in events(b) if e>=125*D+12]
        def tally(seq):
            return (v*np.bincount(np.asarray(seq)//D-125,minlength=240)).sum(1)
        stats = {}
        for clock in ['old','new']:
            pairs = get('timing/pairs').query('clock==@clock')
            calls = get('timing/calls').query('clock==@clock')
            correct = pairs[pairs.side==pairs.split]
            stats[clock] = dict(accuracy=ratio(tally(correct.e),tally(pairs.e)),
                            f1=ratio(2*tally(correct.e),tally(calls.i)+tally(ids)))
        for r in get('timing/tests').itertuples():
            compare(stats['new'][r.metric]-stats['old'][r.metric],r)
        g = rows[rows.scope=='alerts'].copy()
        assert g.i.is_unique and g.e.is_unique
        assert (g.lead_s>=600).all()
        base = get('results/decisions').set_index('i')
        np.testing.assert_array_equal(base.loc[g.i,'split'],g.split)
        def time(i,delay=0):
            return pd.to_datetime(b[i,0]+300000+delay,unit='ms',utc=True).tz_convert('Asia/Shanghai').strftime('%Y-%m-%d %H:%M:%S')
        def direction(x):
            return x.map({0:'仅波动',1:'多',-1:'空'})
        exports.append(pd.DataFrame({'交易所':k,'模拟收到时间（北京）':time(g.i,15000),
            '首次启动（北京）':time(g['first']),'达到1%（北京）':time(g.e),
            '提前秒数':g.lead_s,'实际异动':g.side.map({1:'涨',-1:'跌'}),
            '原顺势':direction(g.original),'全反向':direction(g.reverse),
            '可行起点计数':direction(g['count']),'分侧模型':direction(g.split),
            '判断':np.where(g.side==g.split,'正确','错误'),'选择版':direction(g.selective),
            '仅报波动的影响':np.where(g.selective!=0,'保留方向',np.where(g.split==g.side,'放弃正确','避开错误'))}))
    pd.concat(exports).to_csv(out,index=False,encoding='utf-8-sig')


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('dest',type=Path)
    main(p.parse_args().dest)
