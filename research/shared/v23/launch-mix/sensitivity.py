"""Cross-check all nested subsets against the previous reversal ledger.
Extra diagnostics on chronological splits, latency, costs and deleting a calibration observation.
"""
from lock_mix import HERE,RISK,read,check,pd,np,predict,json,Path,sys
from audit_approach import eq


def inspect(rows):
    prev = read(RISK/'results/ledger.csv.gz')
    models = json.loads((HERE/'locked/models.json').read_text())
    cal = read(HERE/'locked/calibration.csv.gz')
    calls = read(HERE/'locked/calls.csv.gz')
    selected = calls[calls.mix!=0]
    assert selected.mix.eq(-selected.u).all() and selected.mix.eq(selected.raw_direct).all()
    for k in ['bn','okx']:
        hist = {}
        for u in [-1,1]:
            f = cal[cal.usable&(cal.venue==k)&(cal.u==u)]
            h = models[f'{k}_{u}']
            a = predict(f,h)
            hist[u] = np.maximum(a['mix_up'],a['mix_down'])
        p = prev[prev.venue==k].set_index('t')
        q = calls[calls.venue==k].set_index('t')
        eq(p.index,q.index)
        eq(p.side,-q.u)
        p = p.assign(score=q.score_mix)
        for level in sorted(rows['quantile'].unique()):
            cuts = {u:np.quantile(arr,level) for u,arr in hist.items()}
            eligible = q.usable&(q.p_mix_up!=q.p_mix_down)
            mask = eligible&(p.score>=p.u.map(cuts))
            other = rows[(rows.venue!=k)&(rows['quantile']==level)&(rows.period=='main')&(rows.side==0)].iloc[0]
            overlap = selected.t[(selected.venue!=k)&(selected.score_mix>=np.where(
                selected.u>0,other.cut_high,other.cut_low))]
            assert (q.mix[mask]!=0).all()
            variants = []
            for u,arr in hist.items():
                for i in range(len(arr)):
                    tmp = dict(cuts)
                    tmp[u] = np.quantile(np.delete(arr,i),level)
                    variants.append(eligible&(p.score>=p.u.map(tmp)))
            loo = np.array(variants)
            for period,years in [('main',[2024,2025]),('2024',[2024]),('2025',[2025]),('2026',[2026])]:
                for side in [0,1,-1]:
                    valid = p.year.isin(years)
                    if side:
                        valid &= p.side==side
                    a = p[valid&mask]
                    if period in ['main','2026']:
                        r = rows[(rows.venue==k)&(rows.period==period)&(rows.side==side)&(rows['quantile']==level)]
                        assert len(r)==1
                        r = r.iloc[0]
                        eq([cuts[-1],cuts[1],len(a),a.correct89.sum(),a.correct89.mean(),a.net89.mean(),
                            a.joint89.sum(),a.wave[a.early89].nunique()],
                           [r.cut_low,r.cut_high,r.n,r.right,r.accuracy,r.net,r.joint,r.caught])
                    active = loo&valid.values
                    count = active.sum(1)
                    good = count>0
                    rates = active[good]@p.correct89.astype(int).values/count[good]
                    yield dict(venue=k,period=period,side=side,quantile=level,n=len(a),right=a.correct89.sum(),
                               accuracy=a.correct89.mean(),right15=a.correct15.sum(),accuracy15=a.correct15.mean(),
                               flips=(a.correct89!=a.correct15).sum(),net15=a.net15.mean(),net=a.net89.mean(),
                               stress=a.stress89.mean(),joint=a.joint89.sum(),same_clock_other=len(a.index.intersection(overlap)),loo_runs=len(loo),loo_empty=sum(~good),
                               min_n=count.min(),max_n=count.max(),min_acc=rates.min() if len(rates) else np.nan,
                               max_acc=rates.max() if len(rates) else np.nan,
                               max_churn=(active!=(valid&mask).values).sum(1).max())


if __name__=='__main__':
    check('FORECAST','RESULTS')
    directory = Path(sys.argv[1])
    report = pd.DataFrame(inspect(read(directory/'selectivity.csv')))
    assert len(report)==96
    report.to_csv(directory/'sensitivity.csv',index=False)
    print(report[(report.side==0)&(report['quantile']==.90)].round(4).to_string(index=False))
