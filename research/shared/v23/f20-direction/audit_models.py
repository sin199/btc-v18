"""Independent reconstruction of extra clocks, 64-minute context, logits and tree paths."""
from math import exp
from collections import defaultdict
from clocks import ROOT,OLD,BASE,Path,read,pd,np,json,verify,sys

X = 'r5 r15 r60 beyond inside width prior location share minute'.split()
NEW = 'extent end_position fraction consecutive impulse last'.split()


def logistic(r,h):
    linear = h['beta'][0]
    center = h.get('center',h.get('mean'))
    scale = h.get('scale',h.get('sd'))
    for key,mu,sd,w in zip(h['cols'],center,scale,h['beta'][1:]):
        linear += w*max(-5,min(5,(getattr(r,key)-mu)/sd))
    return 1/(1+exp(-linear))


def audit_early():
    cal = read(OLD/'locked/calibration.csv.gz').query("venue=='bn' and ready")
    old = json.loads((OLD/'locked/models.json').read_text())['bn']
    expected = {'price20':set(),'f20':set()}
    for k,name in [('price','price20'),('full','f20')]:
        for s in [-1,1]:
            h = old[str(s)+'_'+k]
            values = defaultdict(list)
            for x in cal[cal.side==s].itertuples():
                p = sum(logistic(x,dict(h,beta=h[z])) for z in ['hit','sustained'])/2
                values[(x.t-1)//86400000].append((x.t,p))
            for day in range(19888,19888+90):
                # 2024-06-14 UTC is checked independently of the live selection code.
                past = [max([p for _,p in values[d]],default=-np.inf) for d in range(day-90,day)]
                cut = sorted(past,reverse=True)[32]
                for ts,p in sorted(values[day]):
                    if p>=cut:
                        expected[name].add((ts,s))
                        break
    e = read(ROOT/'locked/events.csv.gz').query("period=='early'")
    for name,send in expected.items():
        x = e[e[name]]
        assert send==set(zip(x.t,x.side))
    return len(e)


def context(r,h,l,c):
    sign = -r.side
    bound = max(h[:60]) if sign==1 else min(l[:60])
    distance = max(max(h[:60])-min(l[:60]),c[59]*.0001)
    outside = [sign*(p-bound)>0 for p in c[-4:]]
    reach = max(sign*((h[j] if sign==1 else l[j])-bound) for j in range(60,64))
    return [reach/distance,sign*(c[63]-bound)/distance,sum(outside)/4,int(all(outside[-2:])),
            sign*(c[63]/c[59]-1)*10000,sign*(c[63]/c[62]-1)*10000]


def walk(r,h):
    logit = h['intercept']
    for nodes in h['trees']:
        i = 0
        while len(nodes[i])==4:
            col,cut,left,right = nodes[i]
            i = left if getattr(r,h['cols'][col])<=cut else right
        logit += nodes[i][0]
    return 1/(1+exp(-logit))


def verify_grad(t,h):
    a = t[h['cols']].values
    np.testing.assert_allclose(a.mean(0),h['center'],atol=1.e-12,rtol=0)
    np.testing.assert_allclose(a.std(0),h['scale'],atol=1.e-12,rtol=0)
    z = np.column_stack([np.ones(len(a)),np.clip((a-h['center'])/h['scale'],-5,5)])
    beta = np.array(h['beta'])
    residual = z.T@(1/(1+np.exp(-z@beta))-(t.target==1).values)
    residual[1:] += 100*beta[1:]
    err = max(abs(residual))/len(t)
    assert err<1.e-6 and len(t)==h['n']
    return err


def run(out):
    verify('LOCK','INDEX','SOURCES','DECISIONS','TREES')
    print('early',audit_early(),flush=True)
    q = read(ROOT/'trees/decisions.csv')
    old = read(ROOT/'frozen/decisions.csv')
    pd.testing.assert_frame_equal(old,q[old.columns],check_exact=True)
    fit = read(ROOT/'frozen/fit.csv.gz')
    nums = np.load(ROOT/'data/index.npz')
    stacks = pd.concat([fit,q],ignore_index=True)
    anchored = read(ROOT/'locked/events.csv.gz')
    pd.testing.assert_frame_equal(stacks[anchored.columns],anchored,check_exact=True)
    assert fit.t.max()+17*60000<q.t.min()
    np.testing.assert_array_equal(stacks.t,nums['t'])
    np.testing.assert_array_equal(stacks.index_ok,nums['valid'])
    ix = np.flatnonzero(nums['valid'])
    hi,lo,cl = nums['high'],nums['low'],nums['close']
    z = [context(r,hi[i],lo[i],cl[i]) for i,r in zip(ix,stacks.iloc[ix].itertuples())]
    np.testing.assert_allclose(z,stacks.iloc[ix][NEW],atol=1.e-9,rtol=0)
    linear = json.loads((ROOT/'frozen/weights.json').read_text())
    trees = json.loads((ROOT/'trees/trees.json').read_text())
    reports = []
    for s in [-1,1]:
        t = fit[fit.index_ok&fit.target.ne(0)&fit.side.eq(s)]
        g = q[q.side==s]
        for method in ['price','index','tree_price','tree_index']:
            key = method+str(s)
            h = (linear if key in linear else trees)[key]
            assert h['cols']==(X+NEW if 'index' in method else X)
            assert h['n']==len(t)
            err = verify_grad(t,h) if key in linear else np.nan
            scores = np.array([(logistic if key in linear else walk)(r,h) if r.index_ok else np.nan
                               for r in g.itertuples()])
            np.testing.assert_allclose(scores,g[method+'_p'],atol=1.e-12,rtol=0)
            np.testing.assert_array_equal(np.where(scores<.5,-s,s),g[method])
            reports.append(dict(model=method,side=s,fit=len(t),checked=len(g),
                                changed=sum(g[method]!=s),max_scaled_gradient=err))
        np.testing.assert_array_equal(g.hold,np.where(g.consecutive.eq(1),-s,s))
    pd.DataFrame(reports).to_csv(out,index=False)
    print(pd.DataFrame(reports).to_string(index=False))


if __name__=='__main__':
    run(Path(sys.argv[1]))
