"""Second check with integer optimization. Only aggregate optima are returned."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp
from check_inputs import series, M

ROOT = Path(__file__).resolve().parents[1]


def optimum(permits, response, quota, criteria):
    # Within each distinct input/output pattern choose a number of longs and shorts,
    # without exceeding the number of available messages. Maximize a common lower
    # bound on the number of hits under each required criterion.
    groups, counts = np.unique(np.column_stack([permits,response]),axis=0,return_counts=True)
    n = len(counts)
    allowed = groups[:,:2].astype(bool)
    future = groups[:,2:]
    upper = np.r_[(allowed*counts[:,None]).reshape(-1),quota].astype(float)
    equality = np.r_[np.ones(2*n),0]
    matrix = np.column_stack([np.repeat(np.eye(n),2,axis=1),np.zeros(n)])
    constraints = [LinearConstraint(matrix,0,counts), LinearConstraint(equality,quota,quota)]
    for delays in criteria:
        signed = future[:,np.array(delays)-1]
        good = np.column_stack([(signed==sign).all(1) for sign in (-1,1)]).astype(int)
        constraints.append(LinearConstraint(np.r_[good.flatten(),-1],0,np.inf))
    sol = milp(np.r_[np.zeros(2*n),-1],integrality=1,bounds=Bounds(0,upper),
               constraints=constraints,options={'mip_rel_gap':0})
    assert sol.success and abs(sol.fun-round(sol.fun))<1e-7
    return -round(sol.fun)


def run(cache, result, target):
    f = pd.read_csv(ROOT/'depth/locked/calls.csv.gz')
    p = series(cache,'perp')
    ix = np.searchsorted(p[:,0],f.t.values)
    assert np.array_equal(p[ix,0],f.t)
    y = []
    for d in range(1,6):
        j = ix+d
        y.append(np.sign(p[j+30,1]-p[j,1])*(p[j,5]>0)*(p[j+30,5]>0))
    responses = np.column_stack(y).astype(int)
    enum = pd.read_csv(result/'ceilings.csv')
    subset = pd.read_csv(result/'filter.csv')
    monthly = pd.read_csv(result/'monthly.csv')
    criteria = {'lag2':[2],'lag5':[5],'both':[2,5],'every':[1,2,3,4,5]}
    queries = {'original':'G_act==1','paired':'G_act==1 and available==1','depth':'D_act==1'}
    solved = 0
    quota = 36*20
    for clock,where in queries.items():
        a = f.query(where)
        outcomes = responses[a.index]
        days = pd.to_datetime(a.t,unit='ms',utc=True).dt.strftime('%Y-%m')
        counts = days.value_counts().sort_index()
        stored = monthly.loc[monthly.clock==clock].set_index('month')
        np.testing.assert_array_equal(stored.n,counts)
        np.testing.assert_array_equal(stored.shortfall,(20-counts).clip(lower=0))
        for name in sorted(enum.loc[enum.clock==clock,'method'].unique()):
            cols = {'four':['D','B0','Y','G'],'pair':['D','B0']}.get(name,[name])
            if name=='any':
                permits = np.ones((len(a),2),int)
            else:
                z = a[cols].values
                permits = np.column_stack([(z<0).any(1),(z>0).any(1)])
            assert permits.any(1).all()
            for key,delays in criteria.items():
                r = enum[(enum.clock==clock)&(enum.measure==key)&(enum.method==name)].iloc[0]
                full = optimum(permits,outcomes,len(a),[delays])
                best = optimum(permits,outcomes,quota,[delays])
                assert r.n==len(a) and full==r.possible and best==r.best and r.gap==max(0,504-best)
                assert r.full_required==int(np.ceil(7*len(a)/10))
                cap = max(k for k in range(1,len(a)+1) if 10*min(k,full)>=7*k)
                assert abs(r.monthly_cap_70-cap/36)<1e-7
                solved += 2
            if name not in ('four','pair','any'):
                balanced = optimum(permits,outcomes,quota,[[2],[5]])
                rows = subset[(subset.clock==clock)&(subset.method==name)]
                assert len(rows)==2 and (rows.balanced_correct==balanced).all()
                for row in rows.itertuples():
                    one = (np.sign(a[name].values)==outcomes[:,row.lag-1]).sum()
                    assert one==row.correct and row.can_filter==(one>=504)
                    assert row.required_removal_errors==max(0,len(a)-one-216)
                solved += 1
    note = dict(milp_optima=solved,limits=len(enum),fixed_direction_cases=len(subset),
                month_cells=len(monthly),published_oracle_decisions=0)
    print(note)
    with target.open('x') as out:
        print(json.dumps(note,sort_keys=True,indent=2),file=out)


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
