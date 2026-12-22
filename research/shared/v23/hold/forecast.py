"""Compare concurrent pressure and price response to their separate components."""
from venues import HERE,Path,sys,D,H,np,pd,tape,calendar,verify,GROUPS
from model_flow import PRICE,fit_model,direction
from label import persistent
from model import save

CORE=PRICE+['imb5','imb15','imb60','sell','buy','hold','cap']
EXTRA=['sell_hold','buy_cap']
MODELS=('base','raw','slowbase','slowraw')
RULES=['main','base','raw','slow','slowbase','slowraw','original','a1','hour','long','short']


def features(b,x,qty):
    vol=pd.Series(qty[:,0])
    buy=pd.Series(qty[:,1])
    signed=2*buy-vol
    f=x[PRICE].copy()
    for n in (1,3,12):
        f[f'imb{n*5}']=signed.rolling(n).sum()/vol.rolling(n).sum()
    def accel(z):
        return (z-z.shift(1).clip(lower=0)).clip(lower=0)/vol.rolling(12).mean()
    sell,bid=accel(-signed),accel(signed)
    hold,cap=b.close.ge(b.open).astype(float),b.close.le(b.open).astype(float)
    values=(sell,bid,hold,cap,sell*hold,bid*cap)
    for key,v in zip(CORE[-4:]+EXTRA,values,strict=True):
        f[key]=v.rolling(3).mean()
    assert f.columns.tolist()==CORE+EXTRA
    out={}
    for lag,suffix in [(1,''),(2,'slow')]:
        quoted=f.iloc[:,len(PRICE):].shift(lag)
        data=np.column_stack((f[PRICE],quoted))
        out[suffix+'base']=data[:,:len(CORE)]
        out[suffix+'raw']=data
    return out


def fit(start,arr,ticks,valid):
    end=start-60*D
    j=np.arange(start-275*D,end-H)
    use=valid[j]&np.isfinite(arr['raw'][j]).all(1)&np.isfinite(arr['slowraw'][j]).all(1)
    j=j[use]
    assert len(j)>0 and j[-1]+H<end
    y=persistent(ticks[:end*5],j)[0]
    m=dict(start=int(start),first=int(j.min()),last=int(j.max()),count=len(j),fields=CORE+EXTRA)
    for key in MODELS:
        m[key]=fit_model(arr[key][j],y)
    return m


def emit(m,q,arr):
    h=q.copy()
    j=h.j.values
    assert min(j)>=m['start'] and max(j)<m['start']+30*D
    for key in MODELS:
        a=arr[key][j]
        good=np.isfinite(a).all(1)
        side=q.original.values.copy()
        p=np.full((len(j),2),np.nan)
        if good.any():
            side[good],p[good]=direction(m[key],a[good],q.a1.values[good])
        h[key]=side
        h[[key+'_up',key+'_down']]=p
        if key.endswith('raw'):
            h[key+'_ok']=good
            h[[key+'_'+s for s in EXTRA]]=a[:,-2:]
    return h


def constrain(base,raw):
    # Each new vote uses the current forecasts and one integer of state.
    order=[]
    delta=0
    for old,new in zip(base,raw,strict=True):
        next_delta=delta+(int(new)-int(old))//2
        accept=abs(next_delta)<=1
        if accept:
            delta=next_delta
        order.append([new if accept else old,delta])
    return np.array(order,dtype=int)


def run(out):
    verify('DATA')
    out.mkdir(parents=True,exist_ok=False)
    weights=out/'weights'
    weights.mkdir()
    f=calendar()
    records=[]
    for k,y,n in GROUPS:
        g=f[(f.venue==k)&(f.year==y)]
        b,ticks,valid,qty,x=tape(k,y)
        np.testing.assert_array_equal(g.t,b.t.values[g.j])
        assert np.isfinite(x.values[g.j]).all()
        arr=features(b,x,qty)
        blocks=[]
        for day in range(275,275+n,30):
            m=fit(day*D,arr,ticks,valid)
            save(weights/f'{k}-{y}-{day}.json',m)
            blocks.append(emit(m,g[g.block==day],arr))
        h=pd.concat(blocks,ignore_index=True)
        np.testing.assert_array_equal(h.t,g.t)
        h[['main','balance']]=constrain(h.base,h.raw)
        h[['slow','slow_balance']]=constrain(h.slowbase,h.slowraw)
        assert h.t.is_monotonic_increasing and (h[RULES].abs().values==1).all()
        print(k,y,len(g),'raw changes',sum(h.raw!=h.base),'accepted',sum(h.main!=h.base),
              'fallback',sum(~h.raw_ok),sum(~h.slowraw_ok),flush=True)
        records.append(h)
    frame=pd.concat(records,ignore_index=True)
    np.testing.assert_array_equal(f.t,frame.t)
    frame.to_csv(out/'calls.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
