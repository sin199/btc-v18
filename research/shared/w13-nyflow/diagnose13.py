"""Post-score, symmetric price/schedule attribution. No new signals."""
from source13 import np,pd,read,tape,VENUES,F,Path,sys
from audit09 import net


def difference(a,b):
    return np.select([(a==0)&(b==0),b==0,a==0,a==b],
                     ['neither','first_only','second_only','same'],'opposite')


def run(src,dest):
    assert __debug__ and not dest.exists()
    slots = read(src/'slots.csv.gz').query("period=='recent'")
    a = read(src/'alerts.csv.gz').query("period=='recent' & lag_min==5 & method=='Absorb'")
    out = pd.DataFrame(index=np.sort(slots.T_ms.unique()))
    out.index.name = 'T_ms'
    out['utc'] = pd.to_datetime(out.index,unit='ms',utc=True).strftime('%Y-%m-%dT%H:%MZ')
    months,impact,settles,stability = [],[],[],[]
    for k in VENUES:
        b = tape(k)
        j = (out.index.to_numpy()-int(b[0,0]))//F-1
        np.testing.assert_array_equal(b[j,0]+F,out.index)
        assert (b[j+2,5]>0).all() and (b[j+12,5]>0).all()
        out[k+'_entry'],out[k+'_end'] = b[j+2,1],b[j+12,4]
        for lag in [5,10]:
            s = slots[(slots.venue==k)&(slots.lag_min==lag)].set_index('T_ms')
            np.testing.assert_array_equal(s.index,out.index)
            out[k+str(lag)] = s.Absorb
        out[k+'_lag'] = difference(out[k+'5'],out[k+'10'])
        z = a[a.venue==k]
        mon = z.utc.str[:7]
        for m in sorted(set(out.utc.str[:7])):
            kept = z[mon!=m]
            months.append(dict(venue=k,omit=m,omitted_n=(mon==m).sum(),
                               omitted_sum=z[mon==m].net_bp.sum(),remaining=len(kept),net_bp=kept.net_bp.mean()))
        missing = z.funding_bp.isna().sum()
        gap = -(z.net_bp.sum()+z.funding_bp.sum())
        settles.append(dict(venue=k,sent=len(z),unknown=missing,known_payment=z.funding_bp.sum(),
                       required_each=gap/missing if missing else np.nan,
                       funded_bp=z.funded_bp.mean(skipna=False)))
    out['venues'] = difference(out.bn5,out.okx5)
    cost = {}
    for clock in VENUES:
        side = out[clock+'5']
        for px in VENUES:
            label = clock+'_on_'+px
            out[label] = net(out[px+'_entry'],out[px+'_end'],side).where(side!=0)
            cost[clock,px] = out[label].mean()
            if clock==px:
                base = a[a.venue==clock].set_index('T_ms')
                np.testing.assert_allclose(out.loc[base.index,label],base.net_bp,atol=1e-10)
            for reason,x in out[side!=0].groupby('venues'):
                impact.append(dict(signal=clock,prices=px,group=reason,sent=len(x),net_bp=x[label].mean()))
        later = out[clock+'10']
        late_net = net(out[clock+'_entry'],out[clock+'_end'],later).where(later!=0)
        for status,x in out.groupby(clock+'_lag'):
            stability.append(dict(venue=clock,change=status,n=len(x),original=x[clock+'_on_'+clock].mean(),
                                  lagged=late_net.loc[x.index].mean()))
    b,o = VENUES
    schedule = sum(cost[b,p]-cost[o,p] for p in VENUES)/2
    pricing = sum(cost[c,b]-cost[c,o] for c in VENUES)/2
    delta = cost[b,b]-cost[o,o]
    np.testing.assert_allclose(delta,schedule+pricing,atol=1e-10)
    summary = dict(bn_on_bn=cost[b,b],bn_on_okx=cost[b,o],okx_on_bn=cost[o,b],okx_on_okx=cost[o,o],
                   delta=delta,schedule=schedule,pricing=pricing,**out.venues.value_counts().to_dict())
    dest.mkdir(parents=True)
    out.to_csv(dest/'paired.csv')
    for name,rows in [('attribution',[summary]),('months',months),('slices',impact),
                      ('lag',stability),('settlement',settles)]:
        pd.DataFrame(rows).to_csv(dest/(name+'.csv'),index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
