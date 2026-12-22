"""Independent chronological reconstruction without importing the experiment's predictors."""
from venues import (HERE,Path,sys,TIMING,FLOW,PRIMARY,GROUPS,FROZEN,D,H,STEP,
                    calendar,tape,verify,json,np,pd)
from audit_flow import model_check,flow_design
from audit_timing import FIELDS,eq,raw_row,scan
from audit_grade import legacy,read,audit,rates,sim,SLOT

MODEL=HERE/'forecasts'
RESULT=HERE/'results'


def recreate(b,qty,x):
    # Construct one scalar pressure increment per bar by comparing adjacent signed volumes.
    signed=qty[:,0]-2*qty[:,1]
    avg=np.convolve(qty[:,0],np.ones(12)/12,mode='valid')
    def strength(net):
        s=net[11:]
        r=net[10:-1]
        intensity=np.minimum(s,s-r).clip(min=0)
        return intensity/avg
    s=strength(signed)
    u=strength(-signed)
    pos=(b.close.values[11:]>=b.open.values[11:]).astype(float)
    neg=(b.close.values[11:]<=b.open.values[11:]).astype(float)
    obs=np.column_stack((s,u,pos,neg,s*pos,u*neg))
    triple=(obs[2:]+obs[1:-1]+obs[:-2])/3
    features={}
    for d,prefix in [(1,''),(2,'slow')]:
        fields=np.full((len(qty),6),np.nan)
        fields[d+13:]=triple[:-d]
        scores=flow_design(qty,d)
        a=np.column_stack((x[FIELDS].values,scores,fields))
        features[prefix+'base']=a[:,:-2]
        features[prefix+'raw']=a
    return features


def replay(g,fast):
    # Unmatched changes of the same sign must wait for an opposite switch.
    b,new,key,delta=('base','raw','main','balance') if fast else ('slowbase','slowraw','slow','slow_balance')
    base=g[b].values
    raw=g[new].values
    expect=base.copy()
    flips=[]
    for i in np.flatnonzero(raw!=base):
        if len(flips)%2==0 or raw[i]!=raw[flips[-1]]:
            expect[i]=raw[i]
            flips.append(i)
    eq(g[key],expect)
    count=np.cumsum(expect==1)-np.cumsum(base==1)
    eq(count,g[delta])
    assert abs(count).max()<=1
    if fast:
        pair=np.zeros(len(g),int)
        exact=base.copy()
        for j in range(0,len(flips)-1,2):
            take=flips[j:j+2]
            pair[take]=j//2+1
            exact[take]=raw[take]
        eq(g.closed_pair,pair)
        eq(g.exact,exact)


def train_checks(tag,g,b,m,valid,flow,x):
    for j in g.j:
        v=raw_row(b,b,j,1)
        assert max(abs(v[key]-x.at[j,key]) for key in FIELDS)<1.1e-6
    designs=recreate(b,flow,x)
    idx=np.arange((max(g.block)-60)*D-H)
    a=scan(m,idx,0,15)[0]
    b1=scan(m,idx,1,15)[0]
    truth=a*(a==b1)
    ok=valid[idx]&np.isfinite(designs['raw'][idx]).all(1)&np.isfinite(designs['slowraw'][idx]).all(1)
    for day,part in g.groupby('block'):
        model=json.loads((MODEL/'weights'/f'{tag}-{day}.json').read_text())
        tr=idx[(idx>=(day-275)*D)&(idx+H<(day-60)*D)&ok]
        test=part.j.values
        assert (day*D,len(tr),tr[0],tr[-1])==(model['start'],model['count'],model['first'],model['last'])
        assert tr[-1]+H+60*D<day*D<=min(test) and max(test)<day*D+30*D
        errors=[]
        for name,x0 in designs.items():
            good=np.isfinite(x0[test]).all(1)
            eq(part[name],np.where(good,part[name],part.original))
            if name.endswith('raw'):
                eq(part[name+'_ok'],good)
                eq(part[[name+'_sell_hold',name+'_buy_cap']],x0[test,-2:])
            err,side,p=model_check(tr,test[good],x0,part.a1.values[good],truth,model[name])
            eq(part[name].values[good],side)
            eq(part[[name+'_up',name+'_down']].values[good],p)
            errors.append(err)
        yield dict(segment=tag,block=day,n=len(tr),train_through_ms=b.t.iat[max(tr)+H],
                   first_call_ms=b.t.iat[min(test)],calls=len(part),max_residual=round(float(max(errors)),11))


def check_intervals(g,row,n_days,primary):
    up=g.eligible15.eq(1)
    down=g.eligible15.eq(-1)
    on=g.main.eq(1)
    off=g.base.eq(1)
    assert (row.n,row.up,row.down,row.main_long,row.base_long)==(len(g),sum(up),sum(down),sum(on),sum(off))
    assert row.main_up==sum(on&up) and row.base_up==sum(off&up)
    assert (row.up_gain,row.up_loss)==(sum(up&on&~off),sum(up&~on&off))
    assert (row.down_gain,row.down_loss)==(sum(down&~on&off),sum(down&on&~off))
    assert row.raw_flips==sum(g.raw!=g.base) and row.kept_flips==sum(g.main!=g.base)
    assert row.fallback==sum(~g.raw_ok) and row.fallback10==sum(~g.slowraw_ok)
    def effect(mask,b,a):
        return int(((g.loc[mask,b]-g.loc[mask,a])/2).sum())
    assert row.exact_up_change==effect(up,'exact','base')
    assert row.exact_down_change==-effect(down,'exact','base')
    assert row.up_change89==effect(g.eligible89==1,'main','base')
    assert row.up_change_lag10==effect(up,'slow','slowbase')
    weeks=(n_days+6)//7
    data=np.zeros((weeks,2))
    for r in g[up].itertuples():
        data[(r.j-275*D)//(7*D)]+=[1,(r.main-r.base)/2]
    eq(row.up_delta,data[:,1].sum()/data[:,0].sum())
    draw=np.random.default_rng(2306).integers(weeks,size=(10000,weeks))
    times=np.zeros_like(draw)
    for col in draw.T:
        times[np.arange(len(col)),col]+=1
    total,excess=(times@data).T
    valid=total>0
    assert sum(~valid)==row.zero_resamples
    alpha=1.25 if primary else 2.5
    eq([row.low,row.high],np.percentile(excess[valid]/total[valid],[alpha,100-alpha]))


def check_outcomes(k,y,g,b,ticks,legs,labels,table):
    if y<=2023:
        r=TIMING if y in PRIMARY else FLOW
        a=read(r/'data/funding.csv')
        a=a[a.venue==k]
        assert a.stamp.is_unique and (a.stamp-a.time_ms).abs().max()<=1000 and a.stamp.diff().dropna().eq(SLOT).all()
        prices=dict(zip(b.t,b.close))
        fund={v.stamp:v.rate*prices[v.stamp] for v in a.itertuples() if v.stamp in prices}
    else:
        fund=rates(k,b)
    np.testing.assert_array_equal(g.t.values,labels.t.values)
    for name in ['touch','close_side','minute25','minute_touch','minute_sign','minute35','later15','later89']:
        g[name]=labels[name].values
    values=b.values
    assert len(legs)==len(g)*2 and not legs.duplicated(['j','side']).any()
    assert set(legs.j)==set(g.j) and set(legs.side)=={-1,1}
    calc=[]
    for z in legs.itertuples():
        assert b.t.iat[z.j]==z.t
        status,_,leg=legacy['audit_path'](values,z.j,z.side,z.t)
        assert status==z.status
        if leg:
            entry,end,px,reason=leg
            eq([entry,px],[z.entry,z.exit])
            assert reason==z.exit_kind
        else:
            assert np.isnan(z.entry) and np.isnan(z.exit) and z.exit_kind=='none'
        calc.append(sim(values,z.j,z.t,z.side,fund))
    eq(legs[['fill','target','right60','net','funded','stress','stress_funded']].values.astype(float),calc)
    eq(table.rate,table.hit/table.n)
    eq(table.conditional,table.hit/table.eligible)
    return audit(g,ticks,values,fund,table)


def run(out):
    verify('DATA','PREDICTIONS','RESULTS')
    from source import verify as check_timing
    from gather import verify as check_flow
    check_timing('RESULTS')
    check_flow('RESULTS')
    table=read(RESULT/'summary.csv')
    pairs=read(RESULT/'paired.csv')
    alerts=read(RESULT/'alerts.csv.gz')
    calls=read(MODEL/'calls.csv')
    pd.testing.assert_frame_equal(calls[FROZEN],calendar())
    pd.testing.assert_frame_equal(alerts[calls.columns],calls)
    checks,models=[],[]
    for k,y,n_days in GROUPS:
        take=lambda a:a[(a.venue==k)&(a.year==y)].copy().reset_index(drop=True)
        g=take(alerts)
        b,m,v,flow,x=tape(k,y)
        assert g.complete.all() and v[g.j].all()
        eq(g.t,b.t.values[g.j])
        assert g.t.diff().dropna().min()>=6*STEP
        assert g.groupby(g.j//D).size().max()<=3
        tag=f'{k}-{y}'
        models.extend(train_checks(tag,g,b,m,v,flow,x))
        for fast in [True,False]:
            replay(g,fast)
        check_intervals(g,take(pairs).iloc[0],n_days,y in PRIMARY)
        source,filename=(TIMING,'events') if y in PRIMARY else (FLOW,'alerts')
        labels=take(read(source/'results'/(filename+'.csv.gz')))
        legs=take(read(source/'results/ledger.csv.gz'))
        paths=check_outcomes(k,y,g,b,m,legs,labels,take(table))
        rec=dict(segment=tag,calls=len(g),paths=paths,groups=len(take(table)),
                 largest_imbalance=int(g.balance.abs().max()),strict_pairs=int(g.closed_pair.max()))
        print(rec,flush=True)
        checks.append(rec)
    assert len(models)==73 and len(alerts)==3973 and len(table)==252 and len(pairs)==7
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(checks).to_csv(out/'paths.csv',index=False)
    pd.DataFrame(models).to_csv(out/'weights.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
