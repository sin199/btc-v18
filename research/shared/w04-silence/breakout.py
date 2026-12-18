"""Separate post-breakout models plus W03 directional state diagnostics."""
from signals import np,pd,D,old,W03,A03,PERIODS,StandardScaler,LogisticRegression,lag
from run import SIDES,COSTS,DELAYS


def design(b,x):
    _,o,h,l,c,v = b.T
    hi,lo = lag(old.roll(h,48,'max'),1),lag(old.roll(l,48,'min'),1)
    dual = (h>hi)&(l<lo)
    j = np.flatnonzero(((c>hi)|(c<lo))&~dual)
    j = j[(j>D)&(j+1<len(b))]
    s = np.where(c[j]>hi[j],1,-1)
    boundary = np.where(s>0,hi[j],lo[j])
    i = j+1
    held = s*(c[i]-boundary)>0
    info = pd.DataFrame(dict(j=j,i=i,side=s,edge=boundary,held=held))
    X = np.column_stack([s,held,s*(c[j]/boundary-1)*1e4,s*(c[i]/boundary-1)*1e4,
        s*(c[i]/c[j]-1)*1e4,s*(c[j]/o[j]-1)*1e4,s*(c[i]/o[i]-1)*1e4,
        x.rv12.to_numpy()[i],x.rv288.to_numpy()[i],x.eff12.to_numpy()[i],
        np.log(v[i]/v[j]),x.rvol.to_numpy()[i],x.move12.to_numpy()[i]*s])
    assert np.isfinite(X).all()
    return info,X


def breakouts(table,k,phase,b,grid,cash,gap,x):
    obs,X = design(b,x)
    j = obs.j.values
    s = obs.side.values
    use = np.isin(j,grid.i)&np.isin(j+1,grid.i)
    last = -100
    for z in np.flatnonzero(use):
        if j[z]<=last+12:
            use[z] = False
        else:
            last = j[z]
    parts = []
    for d in PERIODS[phase][2]:
        tr = np.flatnonzero((j>=(d-90)*D)&(j+12<(d-30)*D))
        te = np.flatnonzero(use&(j>=d*D)&(j<(d+30)*D))
        assert j[tr].max()+12<(d-30)*D<j[te].min()
        norm = StandardScaler().fit(X[tr])
        z = obs.iloc[te].copy()
        z['seg'] = d
        z['train_count'] = len(tr)
        for sign,key in [(1,'cont'),(-1,'rev')]:
            y = old.net(b[j[tr]+3,1],b[j[tr]+12,4],sign*s[tr])>0
            fit = LogisticRegression(C=.1,max_iter=1000,tol=1e-9).fit(norm.transform(X[tr]),y)
            z[key] = fit.predict_proba(norm.transform(X[te]))[:,1]
        parts.append(z)
    out = pd.concat(parts,ignore_index=True)
    j = out.j.values
    s = out.side.values
    select = s*np.sign(out.cont-out.rev).to_numpy(int)
    policies = dict(Follow=s,Reaction=np.where(out.held,s,-s),Choose=select,
                    Wait=np.where(np.maximum(out.cont,out.rev)>.5,select,0))
    entry = b[j+3,1]
    end = b[j+12,4]
    if phase=='main':
        a03 = pd.read_csv(A03/'results/breaks.csv')
        a03 = a03[(a03.market==k)&(a03.policy=='delayed')]
        np.testing.assert_array_equal(out[['j','side','held']].to_numpy(),a03[['j','side','held']].to_numpy())
        np.testing.assert_allclose(old.net(entry,end,s),a03.net_bp,atol=1e-8)
    for name,action in policies.items():
        meta = dict(venue=k,phase=phase,policy=name)
        active = action!=0
        cost = np.where(active,old.net(entry,end,action),0.)
        funded = cost-1e4*action*(cash[j+13]-cash[j+3])/entry
        funded[(gap[j+13]!=gap[j+3])&active] = np.nan
        t = out.assign(**meta,action=action,entry=entry,finish=end,net_bp=cost,
                funded_bp=funded,right=action*(end-b[j+1,4])>0,delayed=action*(end-entry)>0)
        table['breaks'].append(t)
        for status,mask in [('all',np.ones(len(t),bool)),('held',out.held),('failed',~out.held)]:
            for label,sign in SIDES.items():
                z = t[mask]
                a = z[z.action==sign] if sign else z[z.action!=0]
                table['break_stats'].append(dict(**meta,state=status,side=label,cases=len(z),n=len(a),
                    accuracy=a.right.mean(),delayed=a.delayed.mean(),net_bp=a.net_bp.mean(),
                    per_case_bp=z.net_bp.mean() if not sign else np.nan,funded_bp=a.funded_bp.mean(),
                    n_funded=a.funded_bp.count()))
        for delay in DELAYS:
            for fee,slip in COSTS:
                val = old.net(b[j+2+delay//5,1],end,action,fee,slip)
                table['break_costs'].append(dict(**meta,delay=delay,fee=fee,slip=slip,
                    n=active.sum(),net_bp=val[active].mean() if active.any() else np.nan,
                    per_case_bp=np.where(active,val,0).mean()))


def short_audit(table,k,b,x):
    calls = pd.read_csv(W03/'results/alerts.csv.gz',float_precision='round_trip')
    calls = calls[(calls.venue==k)&(calls.method=='EventSide')].copy()
    state_names = ['low','middle','high']
    for d,z in calls.groupby('seg'):
        tr = np.arange((d-90)*D,(d-30)*D-12)
        cuts = np.quantile(x.move288.iloc[tr],[1/3,2/3])
        state = np.searchsorted(cuts,x.move288.iloc[z.i].values,side='right')
        calls.loc[z.index,'state'] = np.array(state_names)[state]
        table['state_cuts'].append(dict(venue=k,seg=d,low=cuts[0],high=cuts[1]))
    for (phase,s),rows in calls.groupby(['phase','s']):
        for seg in [0,*PERIODS[phase][2]]:
            z = rows if not seg else rows[rows.seg==seg]
            parts = []
            for name in state_names+['all']:
                group = z if name=='all' else z[z.state==name]
                stats = dict(venue=k,phase=phase,side=s,seg=seg,state=name,n=len(group),
                             accuracy=group.right.mean(),delayed=group.delayed.mean(),net_bp=group.net_bp.mean())
                table['state'].append(stats)
                if name!='all':
                    parts.append(stats)
            table['state'].append(dict(venue=k,phase=phase,side=s,seg=seg,state='equal',n=len(z),
                **{c:np.mean([p[c] for p in parts]) for c in ('accuracy','delayed','net_bp')}))
