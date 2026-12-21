"""Alternate routing, clock, optimality, event and payout checks. No timing model imports."""
from source import HERE,Path,sys,json,np,pd,verify,unpack,D,H,STEP,START,SLOT
from model import inputs,clocks
from audit_fit import scan,coarse,raw_row,quantile
from audit_grade import audit,sim,legacy

FIELDS=[f'ret{n}' for n in [1,3,12,36,72,288]]+[
    f'{a}{n}' for n in [3,12,72] for a in ['loc','rms','volume']]+['day_sin','day_cos']
GATES=['previous','slow','active','chain']
F=HERE/'forecasts'
R=HERE/'results'


def read(p):
    return pd.read_csv(p,float_precision='round_trip')


def eq(x,y):
    np.testing.assert_allclose(x,y,rtol=0,atol=1e-9,equal_nan=True)


def candles(k,y):
    a=(y-2022)*365*D*5
    m=unpack(k)[a:a+635*D*5]
    f=pd.DataFrame(m,columns=['open','high','low','close','volume'])
    q=f.groupby(f.index//5)
    b=q.agg(dict(open='first',high='max',low='min',close='last',volume='sum')).astype(float)
    b.iloc[:,:4]/=10000
    b.volume=b.volume.where(q.volume.min()>0,0)/1000
    b.insert(0,'t',START+a*60000+(b.index+1)*STEP)
    return b,m[:,:4]


def tree_prob(head,x):
    assert head['classes']==[0,1] and len(head['trees'])==1
    raw=np.full(len(x),head['bias'][0])
    # Partition samples recursively until reaching a leaf, instead of depth-3 indexing.
    def walk(j,ids):
        c,cut,l,r,value=nodes[j]
        if l==r:
            assert l==j
            raw[ids]+=value
        else:
            mask=x[ids,c]>cut
            walk(l,ids[~mask])
            walk(r,ids[mask])
    for nodes in head['trees'][0]:
        walk(0,np.arange(len(x)))
    return 1/(1+np.exp(-raw))


def schedule(b,x,m,history):
    a=clocks(b,x)
    assert list(a)==m['features']
    good=np.isfinite(a.values).all(axis=1)
    valid=(b.volume.rolling(H+1).min().shift(-H)>0).values
    j=np.flatnonzero(good&valid&(b.index+H<215*D))
    aim=coarse(b,j)
    use=np.flatnonzero(good&(b.index>=215*D)&(b.index+H<len(b)))
    p=np.zeros((len(b),2))
    for u,s in enumerate([1,-1]):
        head=m['heads'][str(s)]
        assert head['samples']==len(j) and head['positive']==sum(aim==s)
        p[use,u]=tree_prob(head,a.values[use])
    cut=np.percentile(p[use[use+H<275*D]],98,axis=0)
    eq(cut,m['cuts'])
    expected=[]
    for lo,hi in [(215*D,275*D),(275*D,len(b)-H)]:
        used={}
        last=-100
        for i in np.flatnonzero((p>=cut).any(1)&(b.index>=lo)&(b.index<hi)):
            z=p[i]/cut
            if i-last<6 or z[0]==z[1] or used.get(i//D,0)>=3:
                continue
            used[i//D]=used.get(i//D,0)+1
            last=i
            expected.append([i,1 if z[0]>z[1] else -1])
    np.testing.assert_array_equal(history[['j','a1']].values,expected)
    eq(history.t,b.t.values[history.j])
    h=np.sign(x.ret12.values[history.j])
    eq(history.hour,np.where(h!=0,h,history.a1))
    assert history.long.eq(1).all() and history.short.eq(-1).all()
    return valid


def train_audit(b,ticks,g,history,tag):
    x=inputs(b)
    model=json.loads((F/'weights'/f'{tag}.json').read_text())
    valid=schedule(b,x,model,history)
    z=x[FIELDS].values
    for i in history.j:
        v=raw_row(b,b,i,1)
        assert max(abs(z[i]-np.array([v[name] for name in FIELDS])))<=1.1e-6
    idx=np.arange((605-60)*D-H)
    u=scan(ticks,idx,0,15)
    v=scan(ticks,idx,1,15)
    eligible=u[0]*(u[0]==v[0])
    early=(u[1]>=0)&(u[1]<=10)
    quiet=(u[1]==-1)|(u[4]==0)
    data_ok=np.isfinite(z[idx]).all(1)&valid[idx]
    assert len(g.block.unique())==12
    for day,test in g.groupby('block'):
        m=json.loads((F/'weights'/f'{tag}-{day}.json').read_text())
        t=day*D
        assert m['start']==t and m['fields']==FIELDS
        fit=idx[(idx>=t-275*D)&(idx+H<t-60*D)&data_ok]
        cal=history[(history.j>=t-60*D)&(history.j+H<t)]
        assert len(cal)>=20 and fit.max()+H<cal.j.min() and cal.j.max()+H<t<=test.j.min()
        assert test.j.max()<t+30*D
        assert (len(fit),fit[0],fit[-1])==(m['n'],m['first'],m['last'])
        assert sum(~early[fit])==m['survivors']
        center=z[fit].mean(0)
        std=z[fit].std(0)
        eq(center,m['mean'])
        eq(std,m['scale'])
        coef=np.array(m['coef'])
        def standard(j):
            return ((z[j]-center)/std).clip(-5,5)
        def estimate(j):
            return 1/(1+np.exp(-(standard(j)@coef.T+m['bias'])))
        errors=[]
        pred=estimate(fit)
        for n,target in enumerate([eligible==1,eligible==-1,eligible==0,early,quiet]):
            keep=~early[fit] if n==4 else np.ones(len(fit),bool)
            rows=fit[keep]
            assert sum(target[rows])==m['counts'][n]
            delta=pred[keep,n]-target[rows]
            grad=(delta@standard(rows)+200*coef[n])/len(rows)
            errors.append(max(abs(delta.mean()),abs(grad).max()))
        assert max(errors)<1e-6
        def predict(f):
            p=estimate(f.j.values)
            d=np.where(p[:,0]==p[:,1],f.a1,np.where(p[:,0]>p[:,1],1,-1))
            p[:,:3]/=p[:,:3].sum(axis=1,keepdims=True)
            scores=np.column_stack((p[:,:2].max(1),1-p[:,3],1-p[:,4],(1-p[:,4])*(1-p[:,3])))
            return d,p,scores
        s,_,scores=predict(cal)
        cuts=[]
        for side in (1,-1):
            sample=scores[s==side] if sum(s==side)>=20 else scores
            cuts.append([quantile(col) for col in sample.T])
        eq(m['cuts'],cuts)
        eq(m['cal_count'],[sum(s==1),sum(s==-1)])
        side,p,score=predict(test)
        eq(test[['up','down','other','early_risk','quiet_risk']],p)
        eq(test['all'],side)
        for l,name in enumerate(GATES):
            c=np.where(side==1,cuts[0][l],cuts[1][l])
            eq(test[name+'_cut'],c)
            eq(test[name+'_score'],score[:,l])
            eq(test[name],side*(score[:,l]>=c))
        yield dict(segment=tag,day=day,train=len(fit),survivors=m['survivors'],cal=len(cal),
                   tested=len(test),max_gradient=round(float(max(errors)),11))


def matched(g,row):
    d=np.zeros((52,3))
    for (week,s),part in g.groupby([(g.j-275*D)//(D*7),g['all']]):
        hit=part.eligible15==s
        keep=part[row.rule]!=0
        d[week]+=[sum(keep),sum(hit&keep),sum(keep)*hit.mean()]
    n,h,e=d.sum(0)
    assert row.total==len(g)
    eq([row.kept,row.hits,row.expected,row.rate,row.reference,row.diff],[n,h,e,h/n,e/n,(h-e)/n])
    draw=np.random.default_rng(2304).integers(52,size=(10000,52))
    weights=np.zeros_like(draw)
    for a in draw.T:
        weights[np.arange(len(a)),a]+=1
    n,h,e=(weights@d).T
    eq([row.low,row.high],np.percentile((h-e)/n,[.625,99.375]))


def audit_cost(b,g,k,ledger):
    raw=read(HERE/'data/funding.csv')
    q=raw[raw.venue==k]
    stamp=q.stamp.to_numpy()
    eq(np.diff(stamp),SLOT)
    assert len(q)==2176 and q.rate.notna().all()
    closes=dict(zip(b.t,b.close))
    funding={}
    for row in q.itertuples():
        if abs(row.time_ms-row.stamp)>1000:
            assert row.time_ms==1671389640000
            assert not ((g.t<=row.time_ms)&(g.t+12*STEP>row.stamp)).any()
        elif row.stamp in closes:
            funding[row.stamp]=closes[row.stamp]*row.rate
    values=b.values
    expected=[]
    assert set(zip(ledger.j,ledger.side))=={(j,s) for j in g.j for s in (-1,1)}
    assert len(ledger)==2*len(g)
    for r in ledger.itertuples():
        assert b.t.iat[r.j]==r.t
        status,_,leg=legacy['audit_path'](values,r.j,r.side,r.t)
        assert status==r.status
        if leg:
            entry,end,price,why=leg
            eq([entry,price],[r.entry,r.exit])
            assert why==r.exit_kind
        else:
            assert np.isnan(r.entry) and np.isnan(r.exit) and r.exit_kind=='none'
        expected.append(sim(values,r.j,r.t,r.side,funding))
    eq(ledger[['fill','target','right60','net','funded','stress','stress_funded']].values.astype(float),expected)
    return funding


def check_group(b,ticks,g,legs,table,pairs,reasons):
    assert (g.complete==True).all()
    assert (b.volume.rolling(H+1).min().values[g.j+H]>0).all()
    eq(g.t,b.t.values[g.j])
    eq(g.t_close,b.close.values[g.j])
    eq(g.at_one,ticks[(g.j+1)*5+1,0]/10000)
    eq(g.at_two,ticks[(g.j+1)*5+2,0]/10000)
    funding=audit_cost(b,g,g.venue.iat[0],legs)
    count=audit(g.assign(select=g.chain),ticks,b.values,funding,table)
    eq(table.rate,table.hit/table.n)
    eq(table.conditional,table.hit/table.eligible)
    eq(table.possible_waves,table.waves+table.missed_waves)
    for row in pairs.itertuples():
        matched(g,row)
    reason=[]
    for r in g.rename(columns={'all':'direction'}).itertuples():
        if 0<=r.first25<11:
            label='early'
        elif r.first25==-1 or r.first35==0:
            label='quiet'
        elif not r.initial15:
            label='conflict'
        elif not r.eligible15:
            label='repriced'
        else:
            label='correct' if r.direction==r.eligible15 else 'wrong'
        assert label==r.reason
        reason.append(label)
    for row in reasons.itertuples():
        subset=g[g[row.rule].ne(0)==row.kept]
        assert row.n==len(subset)
        for label in ['early','quiet','conflict','repriced','wrong','correct','incomplete']:
            assert getattr(row,label)==sum(subset.reason==label)
    assert count==len(legs)
    return dict(calls=len(g),paths=count,summary=len(table),pairs=len(pairs),reasons=len(reasons),
                funding_adjustments=int((abs(legs.net-legs.funded)>1e-9).sum()))


def run(out):
    verify('INPUTS','DATA','CALLS','RESULTS')
    f=read(F/'calls.csv')
    c=read(F/'calendar.csv')
    g=read(R/'events.csv.gz')
    ledger=read(R/'ledger.csv.gz')
    stats=read(R/'summary.csv')
    pairs=read(R/'matched.csv')
    reasons=read(R/'reasons.csv')
    pd.testing.assert_frame_equal(g[f.columns],f)
    pd.testing.assert_frame_equal(c[c.j>=275*D].reset_index(drop=True),f[c.columns])
    assert not f.duplicated(['venue','t']).any()
    rows,models=[],[]
    for (k,y),part in g.groupby(['venue','year']):
        take=lambda a:a[(a.year==y)&(a.venue==k)]
        b,ticks=candles(k,y)
        tag=f'{k}-{y}'
        models.extend(train_audit(b,ticks,part,take(c),tag))
        detail=check_group(b,ticks,part,take(ledger),take(stats),take(pairs),take(reasons))
        print(tag,detail,flush=True)
        rows.append(dict(segment=tag,**detail))
    assert len(models)==48 and len(rows)==4
    assert len(ledger)==6038 and len(stats)==168 and len(pairs)==16 and len(reasons)==32
    out.mkdir(parents=True,exist_ok=False)
    pd.DataFrame(rows).to_csv(out/'results.csv',index=False)
    pd.DataFrame(models).to_csv(out/'models.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
