"""Freeze the precision screen. Inputs have no outcome columns."""
from reach_data import check,read,np,pd,sys,Path,HERE,GZIP
ID = ['venue','year','clock','t','j','u','reach']


def score(a):
    return np.minimum(np.maximum(a.reach_toward,a.reach_back),
                      np.maximum(a.slow_toward,a.slow_back))


def run(out):
    check('FORECAST')
    cal = read(HERE/'locked/cal.csv.gz')
    q = read(HERE/'locked/calls.csv.gz')
    assert cal.t.max()+3600000<q.t.min()
    cal['score'] = score(cal)
    cuts = []
    for (k,u),a in cal[cal.ready].groupby(['venue','u']):
        z = a.sort_values('score')
        mass = z.weight.sum()
        med = z.score[z.weight.cumsum()>=mass/2-1.e-10].iat[0]
        cuts.append(dict(venue=k,u=u,rows=len(z),mass=mass,median=med,
                         cutoff=max(.55,med) if mass>=20 else np.nan))
    h = pd.DataFrame(cuts)
    f = q[ID].merge(h[['venue','u','cutoff']],how='left',on=['venue','u'],validate='m:1')
    f['score'] = score(q)
    f['agree'] = q.reach.eq(q.slow)
    f['selected'] = q.ready&f.agree&f.score.ge(f.cutoff)
    out.mkdir(exist_ok=False)
    h.to_csv(out/'thresholds.csv',index=False)
    f.to_csv(out/'decisions.csv.gz',index=False,compression=GZIP)
    print(h.to_string(index=False))
    print(f[f.year.isin([2024,2025])].groupby(['venue','clock','reach']).selected.agg(['size','sum']))


if __name__=='__main__':
    run(Path(sys.argv[1]))
