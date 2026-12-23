"""Chronological selection with a per-side, two-window feature stability check."""
from models import (ROOT,BASE,base,oi,development,shape,estimate,scores,rank,TAPE,WINDOWS,
                    pd,np,MIN,DAY,GZIP,Path,sys,read,check,ProcessPoolExecutor,EXTRA,MASKS,json)
SCENARIOS = {'spring':(450,540,630),'standard':(540,720,len(TAPE))}
SEGMENTS = {'spring':[2023],'main':[2024,2025],'first':[2024],'second':[2025],'recent':[2026],'tail':[1222]}
SLOTS = {2023:(540,90),2024:(720,360),2025:(1080,360),2026:(1440,90),1222:(1530,7)}
assert len(TAPE)==1537
SUBSETS = ['m'+str(i) for i in MASKS]


def past_losses(x,p,lo,hi,markets):
    # Do not inspect the quality flag or answer for any bar not mature at this cutoff.
    eligible = (x.ix>=lo)&(x.bar+12<hi*288)
    due = (TAPE[hi-1]+1)*DAY
    errors = []
    last = 0
    for y,g in x[eligible].groupby('year'):
        assert g.t.max()+60*MIN<=due
        last = max(last,int(g.t.max()+60*MIN))
        m,v = markets[y]
        e = g[v[g.j.values]]
        start = (e.j.values+1)*5+2
        truth = (m[start+14,3].astype(np.int64)-m[start,0])*e.side.values>0
        errors.append((p[e.index]-truth[:,None])**2)
    if not errors:
        return 0,np.zeros(4),last
    vals = np.vstack(errors)
    return len(vals),(vals[:,1:]-vals[:,[0]]).mean(0),last


def admit(a,b):
    n,u,_ = a
    m,v,_ = b
    return sum((1<<k) for k in range(4) if min(n,m)>=100 and u[k]<0 and v[k]<0)


def one_side(fit,stream,markets,phase,venue,side):
    cut,start,stop = SCENARIOS[phase]
    t = fit[fit.ok&(fit.side==side)&(fit.bar+12<cut*288)]
    x = stream[(stream.side==side)&(stream.ix>=start-90)&(stream.bar+12<stop*288)].reset_index(drop=True)
    assert x.ix.min()==start-90 and t.t.max()+60*MIN<x.t.min()
    h = estimate(t)
    s,p = scores(x,h)
    flags,cuts = rank(x,s,start,stop)
    masks = np.full(len(x),-1)
    history = []
    for begin in range(start,stop,30):
        end = min(begin+30,stop)
        a,b = [past_losses(x,p[:,[0,1,2,4,8]],u,u+45,markets) for u in (begin-90,begin-45)]
        mask = admit(a,b)
        active = x.ix.between(begin,end-1)
        assert max(a[2],b[2])<=TAPE[begin]*DAY<x.t[active].min()
        masks[active] = mask
        case = dict(venue=venue,side=side,phase=phase,ix=begin,
                    start=str(pd.Timestamp(TAPE[begin]*DAY,unit='ms').date()),mask=mask)
        for group,(n,delta,ts) in zip(['earlier','later'],[a,b]):
            case[group+'_n'] = n
            case[group+'_mature_ms'] = ts
            case.update({group+'_'+key:val for key,val in zip(EXTRA,delta)})
        history.append(case)
    ids = np.flatnonzero(x.ix.values>=start)
    z = x.loc[ids,['venue','year','side','t','j','day','ix']].copy()
    z['block'] = (z.ix-z.year.map({key:a for key,(a,b) in SLOTS.items()}))//30+1
    z['phase'] = phase
    z['mask'] = masks[ids]
    assert min(z['mask'])>=0
    sel = (ids,masks[ids])
    z['gate'] = flags[sel]
    z['gate_score'] = s[sel]
    z['gate_cut'] = cuts[sel]
    z['price_score'] = s[ids,0]
    z['price_cut'] = cuts[ids,0]
    z[SUBSETS] = flags[ids]
    cleared = z[z.gate_score>=z.gate_cut]
    assert z.index[z.gate].equals(cleared.drop_duplicates('day').index)
    return z,history,h


def venue_run(k):
    metrics = read(base.OLD/'data/metrics.csv.gz').set_index('t')
    tr = development(k,metrics)
    markets,parts = {},[]
    for y in [2023,*WINDOWS]:
        parts.append(shape(k,y,metrics))
        _,m,v,_ = oi.market(k,y)
        markets[y] = (m,v)
    a = pd.concat(parts,ignore_index=True)
    entries,history,models = [],[],{}
    for phase in SCENARIOS:
        for side in [1,-1]:
            f,logs,model = one_side(tr,a,markets,phase,k,side)
            entries.append(f)
            history.extend(logs)
            models[phase+str(side)] = model
    z = pd.concat(entries,ignore_index=True).sort_values('t')
    assert z.t.is_unique and z.t.diff().dropna().min()>=30*MIN
    assert not z[z.gate].duplicated(['day','side']).any()
    ref = read(BASE/'locked/calls.csv.gz')
    orig = z[z.phase=='standard']
    g = ref[(ref.venue==k)&ref.ready]
    np.testing.assert_array_equal(g.t.values,orig.t.values)
    np.testing.assert_allclose(g.price_score.values,orig.price_score.values,rtol=0,atol=1e-13)
    np.testing.assert_array_equal(g.price20.values,orig.m0.values)
    return z,history,models


def run(out):
    check('CODE','RULE','EARLY')
    with ProcessPoolExecutor(2) as pool:
        cases = list(pool.map(venue_run,['bn','okx']))
    q = pd.concat([f for f,_,_ in cases],ignore_index=True)
    h = pd.DataFrame([x for _,logs,_ in cases for x in logs])
    models = {k:m for k,(_,_,m) in zip(['bn','okx'],cases)}
    out.mkdir(exist_ok=False)
    (out/'models.json').write_text(json.dumps(models,sort_keys=True,allow_nan=False)+'\n')
    h.to_csv(out/'updates.csv',index=False)
    q.to_csv(out/'frozen.csv.gz',index=False,compression=GZIP)
    q[q.gate|q.m0].drop(columns=SUBSETS[1:]).to_csv(out/'alerts.csv',index=False)
    freq = q.assign(new=q.gate&~q.m0,dropped=q.m0&~q.gate).groupby(['venue','year','side'])[['gate','m0','m15','new','dropped']].sum()
    freq.to_csv(out/'counts.csv')
    print(freq.to_string())


if __name__=='__main__':
    run(Path(sys.argv[1]))
