"""No outcome ledgers or forward holdings are used in prediction."""
from gather import HERE,SETS,Path,sys,json,D,H,STEP,verify,tape,pd,np
from model import clocks,rate,select,fit_head,save,TRAIN,CAL
from model_basis import PRICE,targets
from label import persistent
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler
from scipy.special import expit

PRIOR=HERE.parent/'onset'
RULES=['main','match','lag10','original','a1','always_flow','taker','hour','long','short']


def a1(k,y,b,x,valid):
    a=clocks(b,x)
    ready=x.notna().all(axis=1).values
    if y<2024:
        fit=np.flatnonzero(ready[:TRAIN-H]&valid[:TRAIN-H])
        cal=np.flatnonzero(ready[TRAIN:CAL-H])+TRAIN
        assert fit[-1]+H<cal[0] and cal[-1]+H<CAL
        lab=targets(b.iloc[:TRAIN])[fit]
        m=dict(features=list(a),name='A1',heads={})
        for s in (1,-1):
            m['heads'][str(s)]=fit_head('boost',a.values[fit],(lab==s).astype(int),a.values[cal])
        m['cuts']=np.quantile(rate(m,a.iloc[cal]),.98,axis=0).tolist()
    else:
        path=HERE.parent/'advance'/('prior' if y==2024 else '')/'locked'/f'{k}{y}.json'
        m=json.loads(path.read_text())['A1']
    rows=np.arange(CAL,len(b)-H)
    r=np.zeros((len(rows),2))
    ready=ready[rows]
    r[ready]=rate(m,a.iloc[rows[ready]])
    side,_=select(r,m['cuts'],b.t.values[rows])
    if y>=2024:
        for day in (365,455):
            side[(rows>=day*D-H)&(rows<day*D)]=0
    j=rows[side!=0]
    h=pd.DataFrame(dict(venue=k,year=y,j=j,t=b.t.values[j],a1=side[side!=0]))
    return m,h


def windows(flow,lag):
    # At j a bar ending T is known. Last usable flow bar ends T-lag*STEP.
    vol=pd.DataFrame(flow,columns=['total','buy'])
    ratios=[]
    for n in (1,3,12):
        s=vol.rolling(n,min_periods=n).sum().shift(lag)
        ratios.append(2*s.buy/s.total-1)
    return np.column_stack(ratios)


def fit_model(x,y):
    transform=StandardScaler().fit(x)
    z=transform.transform(x).clip(-5,5)
    m=dict(mean=transform.mean_.tolist(),scale=transform.scale_.tolist(),coef=[],bias=[],counts=[])
    for side in (1,-1):
        model=LogisticRegression(C=.005,max_iter=1000,tol=1e-9).fit(z,y==side)
        assert model.n_iter_.max()<1000
        m['coef'].append(model.coef_[0].tolist())
        m['bias'].append(float(model.intercept_[0]))
        m['counts'].append(int(sum(y==side)))
    return m


def direction(m,x,fallback):
    p=expit(((x-m['mean'])/m['scale']).clip(-5,5)@np.array(m['coef']).T+m['bias'])
    assert np.isfinite(p).all()
    return np.where(p[:,0]==p[:,1],fallback,np.sign(p[:,0]-p[:,1])).astype(int),p


def block_fit(start,x,flow,valid,ticks):
    split=start-60*D
    j=np.arange(start-CAL,split-H)
    j=j[valid[j]&np.isfinite(x[j]).all(1)]
    assert j[-1]+H<split and j.min()>=start-CAL
    y=persistent(ticks[:split*5],j)[0]
    mask=np.isfinite(flow[1][j]).all(1)&np.isfinite(flow[2][j]).all(1)
    store=dict(start=start,first=int(j[0]),last=int(j[-1]),n=len(j),paired=int(sum(mask)))
    store['original']=fit_model(x[j],y)
    store['match']=fit_model(x[j[mask]],y[mask])
    for lag,label in [(1,'main'),(2,'lag10')]:
        train=np.column_stack((x[j[mask]],flow[lag][j[mask]]))
        store[label]=fit_model(train,y[mask])
    return store


def call(g,model,x,flow):
    f=g.copy()
    j=g.j.values
    side=g.a1.values
    assert j.min()>=model['start'] and j.max()<model['start']+30*D
    f['block']=model['start']//D
    orig,p=direction(model['original'],x[j],side)
    f['original']=orig
    f['disagree']=side!=orig
    f[['base_up','base_down']]=p
    for lag,label in [(1,'main'),(2,'lag10')]:
        u=flow[lag][j]
        ok=np.isfinite(u).all(1)
        f[label+'_ok']=ok
        f[[label+'_5',label+'_15',label+'_60']]=u
        vote=orig.copy()
        values=np.full((len(j),2),np.nan)
        if ok.any():
            vote[ok],values[ok]=direction(model[label],np.column_stack((x[j[ok]],u[ok])),side[ok])
        f[[label+'_up',label+'_down']]=values
        f[label]=np.where(f.disagree,vote,orig)
        if label=='main':
            f['always_flow']=vote
            pure,q=direction(model['match'],x[j],side)
            f[['match_up','match_down']]=q
            f['match']=np.where(f.disagree&ok,pure,orig)
            f['taker']=np.where(ok&(u[:,2]!=0),np.sign(u[:,2]),orig).astype(int)
    f['hour']=np.where(x[j,2]==0,side,np.sign(x[j,2])).astype(int)
    f['long'],f['short']=1,-1
    assert PRICE[2]=='ret12' and (f[RULES].abs().values==1).all()
    return f


def run(out):
    verify('INPUTS','DATA')
    out.mkdir(exist_ok=False,parents=True)
    w=out/'weights'
    w.mkdir()
    saved=pd.read_csv(PRIOR/'forecasts/calls.csv')
    results=[]
    for k,y,n in SETS:
        b,ticks,v,flow,features=tape(k,y)
        a,h=a1(k,y,b,features,v)
        tag=f'{k}-{y}'
        save(w/(tag+'.json'),a)
        x=features[PRICE].values
        u={i:windows(flow,i) for i in (1,2)}
        notes=[]
        for day in range(275,275+n,30):
            start=day*D
            test=h[h.j.between(start,start+30*D-1)]
            assert len(test)>0
            m=block_fit(start,x,u,v,ticks)
            save(w/f'{tag}-{day}.json',m)
            notes.append(call(test,m,x,u))
        g=pd.concat(notes,ignore_index=True)
        if y>=2024:
            ref=saved[(saved.venue==k)&(saved.year==y)].sort_values('i')
            np.testing.assert_array_equal(g[['j','t','original']],ref[['i','t','all']])
        print(tag,len(g),'disagree',g.disagree.sum(),'missing',sum(~g.main_ok),sum(~g.lag10_ok),flush=True)
        results.append(g)
    frame=pd.concat(results,ignore_index=True)
    assert not frame.duplicated(['venue','t']).any()
    frame.to_csv(out/'calls.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
