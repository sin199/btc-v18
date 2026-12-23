"""Check first-order conditions and rescore with scalar arithmetic, including exact calibration mass."""
from fractions import Fraction
from math import exp
from reach_data import np,pd,Path,sys,json,check,HERE,read
from audit_paths import eq

NAMES = ['early','miss','hold','other']
DIST = ['fraction','scaled','loggap']
PLUS = DIST+'r5 r60 r240 location rv share efficiency density flow change'.split()


def optimal(h,t,cols):
    assert h['cols']==cols
    x = t[cols].values
    w = t.weight.values
    mean = w@x/w.sum()
    deviation = np.sqrt(w@((x-mean)**2)/w.sum())
    deviation[deviation==0]=1
    eq(h['center'],mean)
    eq(h['scale'],deviation)
    eq([h['mass'],h['n'],h['mature']],[sum(w),len(t),t.t.max()+3600000])
    z = ((x-mean)/deviation).clip(-5,5)
    checked = []
    def assess(head,x,y,weights):
        if y.shape[1]==1 and (weights.sum()<30 or np.unique(y).size==1):
            eq(head['const'],(weights@y[:,0]+1)/(weights.sum()+2))
            return
        beta = np.asarray(head['beta'])
        r = x@beta.T+head['bias']
        p = np.exp(r)
        if y.shape[1]==1:
            assert head['classes']==[0,1]
            prob = p/(1+p)
        else:
            assert head['classes']==[0,1,2,3]
            prob = p/p.sum(1,keepdims=True)
        e = (prob-y)*weights[:,None]
        g = np.c_[e.T@x+20*beta,e.sum(0)]
        checked.append(abs(g).max()/weights.sum())
    assess(h['state'],z,np.eye(4)[t.code],w)
    for i,name in enumerate(NAMES):
        use = t.code.values==i
        for key,sign in [('back',-1),('toward',1)]:
            assess(h[name][key],z[use],(t.sign.values[use]==sign)[:,None],w[use])
    assert max(checked)<1e-6
    return len(checked),max(checked)


def forecast(h,r,slow):
    values = [getattr(r,('lag_' if slow and col in ['flow','change'] else '')+col)
              for col in h['cols']]
    z = [min(5,max(-5,(v-m)/s)) for v,m,s in zip(values,h['center'],h['scale'])]
    def logit(model,i=0):
        return sum(a*b for a,b in zip(z,model['beta'][i]))+model['bias'][i]
    odds = [exp(logit(h['state'],i)) for i in range(4)]
    p = [a/sum(odds) for a in odds]
    scores = []
    for target in ('toward','back'):
        v = 0
        for name,prob in zip(NAMES,p):
            model = h[name][target]
            value = model['const'] if 'const' in model else 1/(1+exp(-logit(model)))
            v += prob*value
        scores.append(v)
    return p+scores


def validate():
    t,cal,q = [read(HERE/f'locked/{name}.csv.gz') for name in ('fit','cal','calls')]
    assert t.t.max()+3600000<cal.t.min() and cal.t.max()+3600000<q.t.min()
    models = json.loads((HERE/'locked/weights.json').read_text())
    results = []
    for (venue,u),v in t.groupby(['venue','u']):
        model = models[f'{venue}_{u}']
        for key,cols in [('distance',DIST),('reach',PLUS)]:
            a = v[v.ready] if key=='reach' else v
            heads,gradient = optimal(model[key],a,cols)
            results.append(dict(venue=venue,u=u,model=key,rows=len(a),mass=sum(a.weight),
                                fitted=heads,constant=9-heads,max_grad=gradient))
    cs = []
    for a in (cal,q):
        infos,expected = [],[]
        for row in a.itertuples():
            models_here = models[f'{row.venue}_{row.u}']
            assert row.away==-row.u and row.toward==row.u
            sides,levels = [],[]
            for key in ('distance','reach','slow'):
                h = models_here['distance' if key=='distance' or not row.ready else 'reach']
                p = forecast(h,row,key=='slow')
                infos.extend(p)
                expected.extend(getattr(row,key+'_'+suffix) for suffix in NAMES+['toward','back'])
                side = row.u if p[-2]>p[-1] else -row.u
                assert side==getattr(row,key)
                levels.append(max(p[-2:]))
                sides.append(side)
            cs.append((min(levels[1:]),sides[1]==sides[2]))
        eq(infos,expected)
    cal['s'] = [s for s,_ in cs[:len(cal)]]
    cuts = read(HERE/'strict/thresholds.csv')
    by_key = {}
    for (k,u),a in cal.groupby(['venue','u']):
        n = cal[cal.venue==k].t.value_counts().to_dict()
        pairs = sorted((r.s,Fraction(1,n[r.t])) for r in a.itertuples() if r.ready)
        mass = sum(v for _,v in pairs)
        half = mass/2
        for value,w in pairs:
            half -= w
            if half<=0:
                break
        cutoff = max(.55,value) if mass>=20 else np.inf
        by_key[k,u] = cutoff
        r = cuts[(cuts.venue==k)&(cuts.u==u)].iloc[0]
        eq([r['median'],r.cutoff,r.mass,r.rows],[value,cutoff,float(mass),len(pairs)])
    strict = read(HERE/'strict/decisions.csv.gz')
    pd.testing.assert_frame_equal(q[strict.columns[:7]],strict.iloc[:,:7])
    for ((s,agree),a,r) in zip(cs[len(cal):],q.itertuples(),strict.itertuples(),strict=True):
        cut = by_key[a.venue,a.u]
        eq([s,cut,agree],[r.score,r.cutoff,r.agree])
        assert r.selected==(a.ready and agree and s>=cut)
    return pd.DataFrame(results)


if __name__=='__main__':
    check('FORECAST','STRICT')
    f = validate()
    print(f.to_string(index=False))
    f.to_csv(Path(sys.argv[1]),index=False)
