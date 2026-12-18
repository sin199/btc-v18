"""Post-score measurement of input disagreement. Read no labels or P&L."""
from source13 import np,pd,Path,sys,VENUES,F,read,flows,flow_sha


def combine(price,flow):
    return np.where(price*flow<0,price,0)


def explain(slots,lag):
    frames = [slots[(slots.venue==k)&(slots.lag_min==lag)].set_index('T_ms') for k in VENUES]
    a,b = frames
    assert a.index.is_unique and a.index.equals(b.index) and len(a)==522
    assert (a.cut_ms==b.cut_ms).all() and (a.cut_ms==a.index-lag*60000).all()
    out = pd.DataFrame(dict(utc=a.utc,lag_min=lag,bn_side=a.Absorb,okx_side=b.Absorb))
    for k,x in zip(VENUES,frames):
        p = np.where(abs(x.ret_bp)>=14-1e-8,np.sign(x.ret_bp),0)
        sign = np.where(abs(x.cvd_btc)>1e-8,np.sign(x.cvd_btc),0)
        np.testing.assert_array_equal(x.Price,np.where(x.ready,p,0))
        np.testing.assert_array_equal(x.Absorb,np.where(x.ready,combine(p,sign),0))
        out[k+'_price_bp'] = x.ret_bp
        out[k+'_price_side'] = p
        out[k+'_sign'] = np.where(x.ready,sign,np.nan)
        out[k+'_buy_share'] = .5+.5*x.cvd_btc/x.volume_btc
        assert out.loc[x.ready,k+'_buy_share'].between(0,1).all()
    known = a.ready & b.ready
    out['bn_price_okx_flow'] = np.where(known,combine(a.Price,out.okx_sign),np.nan)
    out['okx_price_bn_flow'] = np.where(known,combine(b.Price,out.bn_sign),np.nan)
    changed = a.Absorb!=b.Absorb
    price_diff = (a.Price!=b.Price)
    flow_diff = (out.bn_sign!=out.okx_sign)
    common = known & ~price_diff & (a.Price!=0)
    opposite = (out.bn_sign*out.okx_sign<0)
    split = common & opposite
    out['different'] = changed
    out['classification'] = np.select([~known,~changed,price_diff&flow_diff,price_diff,flow_diff],
        ['missing','same_action','both','price_only','flow_only'],'error')
    assert 'error' not in set(out.classification)
    out['price_difference'] = np.select([~known,~price_diff,(a.Price*b.Price<0)],
                                        ['missing','same','opposite'],'threshold')
    out['same_qualified_side'] = common
    out['opposite_flow'] = split
    assert (changed[split]).all()
    discord = out[changed]
    stats = dict(lag_min=lag,slots=len(out),missing=(~known).sum(),different=changed.sum(),
        only_bn=((a.Absorb!=0)&(b.Absorb==0)).sum(),only_okx=((a.Absorb==0)&(b.Absorb!=0)).sum(),
        both_triggered=((a.Absorb!=0)&(b.Absorb!=0)).sum(),common_price=common.sum(),
        opposite_flow=split.sum(),opposite_rate=split.sum()/common.sum(),
        bn_distance_pp=100*abs(out.bn_buy_share[split]-.5).median(),
        okx_distance_pp=100*abs(out.okx_buy_share[split]-.5).median(),
        price_threshold=(discord.price_difference=='threshold').sum(),
        price_opposite=(discord.price_difference=='opposite').sum())
    for name in ['missing','price_only','flow_only','both']:
        stats['cause_'+name] = (discord.classification==name).sum()
    assert sum(stats['cause_'+k] for k in ['missing','price_only','flow_only','both'])==changed.sum()
    return out,stats


def run(src,dest):
    assert __debug__ and not dest.exists()
    slots = read(src/'slots.csv.gz').query("period=='recent'")
    x,a = explain(slots,5)
    y,b = explain(slots,10)
    assert x.index.equals(y.index)
    counts = pd.crosstab(x.classification.rename('at5'),y.classification.rename('at10'))
    assert counts.to_numpy().sum()==len(x)
    dest.mkdir(parents=True)
    pd.concat([x,y]).to_csv(dest/'inputs.csv')
    pd.DataFrame([a,b]).to_csv(dest/'totals.csv',index=False)
    counts.to_csv(dest/'transitions.csv')


def audit(src,dest):
    # Rebuild the two gross quantities without using the action generation code.
    arrays = flows()
    x = read(dest/'inputs.csv')
    hashes = read(src/'sources.csv').set_index('venue')
    for k in VENUES:
        z = arrays[k]
        assert flow_sha(z)==hashes.at[k,'sha256']
        for r in x.itertuples():
            i = (r.T_ms-int(z[0,0]))//F-1-r.lag_min//5
            assert z[i,0]+F==r.T_ms-r.lag_min*60000
            sub = z[i-11:i+1]
            p = 1e4*(z[i,4]/z[i-12,4]-1)
            buy,sell = sum(sub[:,6]),sum(sub[:,5]-sub[:,6])
            side = 1 if p>=14 and sell>buy else -1 if p<=-14 and buy>sell else 0
            assert side==getattr(r,k+'_side')
            np.testing.assert_allclose(buy/(buy+sell),getattr(r,k+'_buy_share'),equal_nan=True)
    print(len(x)*2,'venue and cutoff records checked')


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
    audit(Path(sys.argv[1]),Path(sys.argv[2]))
