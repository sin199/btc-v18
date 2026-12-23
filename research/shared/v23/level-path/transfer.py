"""Diagnostic only. Apply the other market's frozen coefficients to local features."""
from audit_paths import HERE,old,np,pd,sys,read,json,Path,calc,eq,check
from lock_paths import forecast

DATES = {'main':[2024,2025],'2024':[2024],'2025':[2025],'2026':[2026]}


def local_decisions():
    a = read(HERE/'locked/calls.csv.gz')
    models = json.loads((HERE/'locked/models.json').read_text())
    out = []
    for (k,u),q in a.groupby(['venue','u']):
        key = ('okx' if k=='bn' else 'bn')+'_'+str(u)
        h = models[key]
        assert h['mature']<q.t.min()
        _,probs,_ = calc(q,h)
        weights = np.sign(h['path']['classes'])
        branch = np.where(probs@weights>0,u,-u)
        eq(branch,forecast(q,h).path)
        out.append(q[['venue','year','clock','t','u','path']].assign(swapped=branch))
    return pd.concat(out).sort_index()


def simulate(a,ledger):
    # Each possible direction has already been settled by the local all-away / all-toward controls.
    key = ['venue','year','clock','t','u']
    base = ledger[ledger.method=='away'][key+['correct89','entry89','exit','complete']]
    sample = a.merge(base,on=key,validate='one_to_one').rename(columns={'correct89':'base'})
    both = ledger[ledger.method.isin(['toward','away'])]
    for tag in ['path','swapped']:
        use = sample[key+[tag]].rename(columns={tag:'side'}).merge(
            both[key+['side','correct89','net89','wave','early89']],on=key+['side'],validate='one_to_one')
        assert len(use)==len(a)
        eq(use.t,sample.t)
        eq(use.correct89,sample.complete&(sample[tag]*(sample.exit-sample.entry89)>0))
        for col in ['correct89','net89','wave','early89']:
            sample[tag+'_'+col] = use[col]
    return sample


def evaluate(q,w):
    total = w.wave[w.ready&w.valid89].nunique()
    for tag in ['path','swapped']:
        altered = q[tag]==q.u
        rival = q['path' if tag=='swapped' else 'swapped']==q.u
        correct = q[tag+'_correct89']
        captured = q[tag+'_wave'][q[tag+'_early89']].nunique()
        yield dict(model=tag,n=len(q),base=sum(q.base),right=sum(correct),accuracy=correct.mean(),
                   flips=sum(altered),fixed=sum(correct&~q.base),spoiled=sum(~correct&q.base),
                   both=sum(altered&rival),both_correct=sum(altered&rival&correct),
                   unique=sum(altered&~rival),unique_correct=sum(altered&~rival&correct),
                   net=q[tag+'_net89'].mean(),caught=captured,missed=total-captured)


def run(out):
    check('FORECAST','RESULTS')
    a = local_decisions()
    f = simulate(a,read(HERE/'results/ledger.csv.gz'))
    matches = f[f.venue=='bn'].merge(f[f.venue=='okx'],on=['year','clock','t','u'],validate='one_to_one',
                                     suffixes=('_bn','_okx'))
    waves = read(old.WAVE/'results/members.csv.gz')
    reports,common = [],[]
    for clock in ['0h','12h']:
        for period,years in DATES.items():
            q = matches[(matches.clock==clock)&matches.year.isin(years)]
            bn,ok = q.path_bn==q.u,q.path_okx==q.u
            common.append(dict(clock=clock,period=period,n=len(q),bn=sum(bn),okx=sum(ok),joint=sum(bn&ok),
                               only_bn=sum(bn&~ok),only_okx=sum(ok&~bn),neither=sum(~bn&~ok)))
            for k in ['bn','okx']:
                def subset(x):
                    return x[(x.venue==k)&x.year.isin(years)]
                for row in evaluate(subset(f[f.clock==clock]),subset(waves)):
                    reports.append(dict(venue=k,clock=clock,period=period,**row))
    out.mkdir(exist_ok=False)
    a.to_csv(out/'directions.csv',index=False)
    pd.DataFrame(common).to_csv(out/'coincidence.csv',index=False)
    pd.DataFrame(reports).to_csv(out/'transfer.csv',index=False)
    print(pd.DataFrame(reports).query("period=='main'").round(4).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
