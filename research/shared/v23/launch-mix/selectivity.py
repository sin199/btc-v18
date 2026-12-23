"""All diagnostic coverage levels. No refits, no retrospective changes to the main results."""
from audit_mix import HERE,read,np,pd,check,eq,json,KEYS,scores,sys,Path,old
from review_mix_tables import week_draws,REV


def cuts(k,cal,models,quantile):
    thresholds = {}
    for u,q in cal[(cal.venue==k)&cal.usable].groupby('u'):
        h = models[f'{k}_{u}']
        z = np.clip((q[KEYS].values-h['center'])/h['scale'],-5,5)
        p = scores(h,z)
        values = np.sort(np.maximum(p['mix_up'],p['mix_down']))
        thresholds[u] = np.interp((len(q)-1)*quantile,np.arange(len(q)),values)
        if quantile==.5:
            eq(thresholds[u],h['cuts']['mix'])
    return thresholds


def analyze():
    cal = read(HERE/'locked/calibration.csv.gz')
    models = json.loads((HERE/'locked/models.json').read_text())
    ledger = read(HERE/'results/ledger.csv.gz')
    members = read(old.WAVE/'results/members.csv.gz')
    calendar = read(REV/'results/calendar.csv')
    calls = read(HERE/'locked/calls.csv.gz')
    for k in ['bn','okx']:
        for period,years in [('main',[2024,2025]),('2026',[2026])]:
            def group(frame):
                return frame[(frame.venue==k)&frame.year.isin(years)]
            f,w,c,q = map(group,[ledger,members,calendar,calls])
            w = w[w.ready&w.valid89]
            orig = f[f.method=='mix']
            for qt in [.5,.75,.9,.95]:
                h = cuts(k,cal,models,qt)
                chosen = q[q.usable&(q.score_mix>=q.u.map(h))&(q.p_mix_up!=q.p_mix_down)]
                retained = orig[orig.score_mix>=orig.u.map(h)]
                eq(chosen.t,retained.t)
                if qt==.5:
                    assert len(chosen)==len(orig)
                for side in [0,1,-1]:
                    base = orig if not side else orig[orig.side==side]
                    keep = base.t.isin(chosen.t)
                    a,r = base[keep],base[~keep]
                    caught = set(a.wave[a.early89])
                    missed = set(base.wave[base.early89])-caught
                    available = (w if not side else w[w.side==side]).wave.nunique()
                    active,dist = week_draws(a,c,['correct89'])
                    lo,hi = np.quantile(dist,[.025,.975]) if len(dist) else [np.nan,np.nan]
                    yield dict(venue=k,period=period,quantile=qt,side=side,cut_low=h[-1],cut_high=h[1],
                               min_score=a.score_mix.min(),n=len(a),right=sum(a.correct89),accuracy=a.correct89.mean(),
                               weeks=active,nonempty=len(dist),lo=lo,hi=hi,net=a.net89.mean(),joint=sum(a.joint89),
                               removed=len(r),removed_acc=r.correct89.mean(),lost=len(missed),caught=len(caught),
                               available=available,missed=available-len(caught),fraction=len(a)/len(base) if len(base) else np.nan)


if __name__=='__main__':
    check('FORECAST','RESULTS')
    out = pd.DataFrame(analyze())
    assert len(out)==48
    out.to_csv(Path(sys.argv[1]),index=False)
    print(out[(out.period=='main')].drop(columns=['cut_high','cut_low','min_score','available','missed','nonempty',
          'fraction']).round(3).to_string(index=False))
