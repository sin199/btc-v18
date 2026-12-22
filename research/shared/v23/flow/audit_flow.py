"""Recompute calendars, training targets, coefficients' score equations and every result."""
from gather import (HERE,Path,sys,json,D,H,STEP,SLOT,DATA,verify,SETS,tape,np,pd)
from audit_timing import FIELDS,tree_prob,raw_row,coarse,scan,eq,clocks
from audit_grade import audit,sim,legacy,read,rates

F=HERE/'forecasts'
R=HERE/'results'
RULES=['main','match','lag10','original','a1','always_flow','taker','hour','long','short']


def schedule(k,y,b,x,valid,g):
    a=clocks(b,x)
    weight=json.loads((F/'weights'/f'{k}-{y}.json').read_text())
    assert weight['features']==list(a)
    good=np.isfinite(a.values).all(1)
    if y<2024:
        j=np.flatnonzero(good[:215*D-H]&valid[:215*D-H])
        labels=coarse(b,j)
        for s in (1,-1):
            head=weight['heads'][str(s)]
            assert head['samples']==len(j) and head['positive']==sum(labels==s)
    use=np.flatnonzero(good&(b.index>=215*D)&(b.index+H<len(b)))
    p=np.zeros((len(b),2))
    for c,s in enumerate((1,-1)):
        p[use,c]=tree_prob(weight['heads'][str(s)],a.values[use])
    cutoff=np.percentile(p[use[use+H<275*D]],98,axis=0)
    eq(cutoff,weight['cuts'])
    last=-100
    used={}
    expected=[]
    for i in np.flatnonzero((p>=cutoff).any(1)&(b.index>=275*D)):
        z=p[i]/cutoff
        if i-last<6 or z[0]==z[1] or used.get(i//D,0)>=3:
            continue
        used[i//D]=used.get(i//D,0)+1
        last=i
        if y<2024 or not any(d*D-H<=i<d*D for d in (365,455)):
            expected.append([i,1 if z[0]>z[1] else -1])
    np.testing.assert_array_equal(g[['j','a1']],expected)
    eq(g.t,b.t.values[g.j])
    for i in g.j:
        v=raw_row(b,b,i,1)
        assert max(abs(x.loc[i,FIELDS].values-np.array([v[n] for n in FIELDS])))<1.1e-6
    eq(g.hour,np.where(x.ret12.values[g.j]==0,g.a1,np.sign(x.ret12.values[g.j])))
    assert g.long.eq(1).all() and g.short.eq(-1).all()


def flow_design(f,lag):
    # Convolve signed BTC quantities over wholly observed trailing bars.
    present=np.isfinite(f).all(1)
    buy=np.where(present,f[:,1],0.)
    sell=np.where(present,f[:,0]-f[:,1],0.)
    assert min(buy)>=0 and min(sell)>=-1e-7
    result=np.full((len(f),3),np.nan)
    for c,w in enumerate([1,3,12]):
        total=lambda a:np.convolve(a,np.ones(w),'valid')[:-lag]
        up,dn=total(buy),total(sell)
        ok=total(present)==w
        result[w-1+lag:,c][ok]=(up[ok]-dn[ok])/(up[ok]+dn[ok])
    return result


def model_check(j,test,x,sides,labels,head):
    mean=x[j].mean(0)
    std=x[j].std(0)
    eq(mean,head['mean'])
    eq(std,head['scale'])
    transform=lambda ix:np.clip((x[ix]-mean)/std,-5,5)
    w=np.asarray(head['coef'])
    score=lambda ix:1/(1+np.exp(-(transform(ix)@w.T+head['bias'])))
    target=(labels[j,None]==np.array([1,-1])).astype(int)
    eq(target.sum(0),head['counts'])
    err=score(j)-target
    grad=(err.T@transform(j)+200*w)/len(j)
    res=max(abs(err.mean(0)).max(),abs(grad).max())
    assert res<1e-6
    p=score(test)
    assert np.isfinite(p).all()
    pred=np.where(p[:,0]==p[:,1],sides,np.where(p[:,0]>p[:,1],1,-1))
    return res,pred,p


def fits(k,y,g,b,ticks,valid,flow,x):
    schedule(k,y,b,x,valid,g)
    z=x[FIELDS].values
    f5,f10=[flow_design(flow,i) for i in (1,2)]
    inputs=dict(original=z,match=z,main=np.column_stack((z,f5)),lag10=np.column_stack((z,f10)))
    idx=np.arange((g.block.max()-60)*D-H)
    t=scan(ticks,idx,0,15)[0]
    u=scan(ticks,idx,1,15)[0]
    label=np.where(t==u,t,0)
    ready=valid[idx]&np.isfinite(z[idx]).all(1)
    flow_ok=np.isfinite(f5[idx]).all(1)&np.isfinite(f10[idx]).all(1)
    for day,q in g.groupby('block'):
        m=json.loads((F/'weights'/f'{k}-{y}-{day}.json').read_text())
        j=idx[ready&(idx>=(day-275)*D)&(idx+H<(day-60)*D)]
        use=j[flow_ok[j]]
        test=q.j.values
        assert (m['first'],m['last'],m['n'],m['paired'])==(min(j),max(j),len(j),len(use))
        assert max(j)+H+60*D<m['start']==day*D<=min(test) and max(test)<(day+30)*D
        for name,f in [('main',f5),('lag10',f10)]:
            eq(q[[name+'_5',name+'_15',name+'_60']],f[test])
            assert q[name+'_ok'].all() and np.isfinite(f[test]).all()
        eq(q.taker,np.where(f5[test,2]==0,q.original,np.sign(f5[test,2])))
        errors=[]
        for key,features in inputs.items():
            err,pred,p=model_check(j if key=='original' else use,test,features,q.a1.values,label,m[key])
            prefix='base' if key=='original' else key
            eq(q[[prefix+'_up',prefix+'_down']],p)
            if key=='original':
                eq(pred,q.original)
                np.testing.assert_array_equal(pred!=q.a1,q.disagree)
            else:
                eq(q[key],np.where(q.disagree,pred,q.original))
                if key=='main':
                    eq(q.always_flow,pred)
            errors.append(err)
        yield dict(venue=k,year=y,day=day,original=len(j),common=len(use),
                   last_label=int(b.t.iat[max(j)+H]),first_test=int(q.t.min()),
                   max_gradient=round(float(max(errors)),11),calls=len(q))


def test_pairs(q,days,r):
    g=q[q.a1!=q.original]
    assert len(g)==r.disputes and len(q)==r.calls and r.eligible==sum(g.eligible15!=0)
    assert r.missing==r.late_missing==r.unresolved==0
    for rule in RULES:
        assert sum(g[rule]==g.eligible15)==getattr(r,rule)
    switches=g[g.main!=g.match]
    gain=sum(switches.eligible15==switches.main)
    loss=sum(switches.eligible15==switches.match)
    assert (r.swaps,r.gained,r.lost)==(len(switches),gain,loss)
    n=(days+6)//7
    matrix=np.zeros((n,2))
    for z in g.itertuples():
        week=(z.j//D-275)//7
        matrix[week]+=[1,int(z.main==z.eligible15)-int(z.match==z.eligible15)]
    eq(r.delta,matrix[:,1].sum()/len(g))
    idx=np.random.default_rng(2305).integers(n,size=(10000,n))
    count=np.zeros_like(idx)
    for col in idx.T:
        count[np.arange(len(col)),col]+=1
    total,excess=(count@matrix).T
    eq([r.low,r.high],np.percentile(excess/total,[.5,99.5]))


def paths(k,y,b,m,g,ledger,summary):
    assert g.complete.all() and len(ledger)==2*len(g)
    assert set(zip(ledger.j,ledger.side))=={(j,s) for j in g.j for s in [1,-1]}
    if y<2024:
        a=read(DATA/'funding.csv')
        assert a.stamp.is_unique and (a.stamp-a.time_ms).abs().max()<=1000
        assert a.stamp.diff().dropna().eq(SLOT).all()
        price=dict(zip(b.t,b.close))
        fund={r.stamp:price[r.stamp]*r.rate for r in a.itertuples() if r.stamp in price}
    else:
        fund=rates(k,b)
    assert b.volume.rolling(13).min().values[g.j+H].min()>0
    eq(g.t_close,b.close.values[g.j])
    eq(g.at_one,m[(g.j+1)*5+1,0]/10000)
    eq(g.at_two,m[(g.j+1)*5+2,0]/10000)
    values=b.values
    simulated=[]
    for r in ledger.itertuples():
        assert r.t==b.t.iat[r.j]
        status,_,leg=legacy['audit_path'](values,r.j,r.side,r.t)
        assert r.status==status
        if leg:
            entry,end,exit_price,reason=leg
            eq([entry,exit_price],[r.entry,r.exit])
            assert reason==r.exit_kind
        else:
            assert np.isnan(r.entry) and np.isnan(r.exit) and r.exit_kind=='none'
        simulated.append(sim(values,r.j,r.t,r.side,fund))
    eq(ledger[['fill','target','right60','net','funded','stress','stress_funded']].values.astype(float),simulated)
    assert len(summary)==30 and set(summary.rule)==set(RULES)
    eq(summary.conditional,summary.hit/summary.eligible)
    eq(summary.rate,summary.hit/summary.n)
    return audit(g.assign(select=g.disagree),m,values,fund,summary)


def run(out):
    verify('INPUTS','DATA','PREDICTIONS','RESULTS','CROSSCHECK')
    f=read(F/'calls.csv')
    a=read(R/'alerts.csv.gz')
    legs=read(R/'ledger.csv.gz')
    summary=read(R/'summary.csv')
    pairs=read(R/'paired.csv')
    pd.testing.assert_frame_equal(a[f.columns],f)
    assert not a.duplicated(['venue','t']).any()
    records,models=[],[]
    for k,y,days in SETS:
        sub=lambda t:t[(t.venue==k)&(t.year==y)]
        g=sub(a)
        b,m,v,flow,x=tape(k,y)
        models.extend(fits(k,y,g,b,m,v,flow,x))
        test_pairs(g,days,sub(pairs).iloc[0])
        count=paths(k,y,b,m,g,sub(legs),sub(summary))
        row=dict(venue=k,year=y,calls=len(g),flips=sum(g.main!=g.match),disputes=sum(g.disagree),
                 paths=count,groups=len(sub(summary)),paired=len(sub(pairs)))
        print(row,flush=True)
        records.append(row)
    assert len(models)==49 and len(a)==2428 and len(legs)==4856 and len(summary)==150 and len(pairs)==5
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(records).to_csv(out/'paths.csv',index=False)
    pd.DataFrame(models).to_csv(out/'fit.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
