"""Recompute matured training labels, fitted predictions and admission without shared routing."""
from collections import Counter
from freeze_payoff import (HERE,WAVE,Path,sys,json,sha256,np,pd,GROUPS,D,H,MINUTE,
                            RULES,read,pin,market,clocks,ProcessPoolExecutor,HistGradientBoostingRegressor)
from audit_timing import eq


def recursive_export(rec,x):
    result=np.full(len(x),rec['intercept'])
    def visit(nodes,id_,rows):
        col,cut,left,right,pred=nodes[id_]
        if left==right:
            assert left==id_
            result[rows]+=pred
        elif len(rows):
            route=x[rows,col]>cut
            visit(nodes,left,rows[~route])
            visit(nodes,right,rows[route])
    for entry in rec['trees']:
        visit(entry,0,np.arange(len(x)))
    return result


def verify_budget(js,request,old,year,key):
    occupied=[]
    count=Counter()
    earned=spent=0
    result=[]
    for i,want,issued in zip(js,request,old,strict=True):
        earned+=int(issued)
        day=i//D
        label='none'
        if want:
            if occupied and i<occupied[-1]+6:
                label='cooldown'
            elif count[day]==3:
                label='daily'
            elif key!='free' and spent==earned:
                label='credit'
            else:
                occupied.append(i)
                count[day]+=1
                if year in (2024,2025) and any(a*D-H<=i<a*D for a in (365,455)):
                    label='boundary'
                else:
                    label='sent'
                    spent+=1
        if key!='free':
            assert spent<=earned
        result.append(label)
    return result


def check(group):
    k,y=group
    b,m,v,x=market(k,y)
    a=clocks(b,x)
    ready=np.isfinite(a.values).all(1)
    c=read(HERE/'predictions/calls.csv.gz').query('venue == @k and year == @y')
    old=read(WAVE/'calls.csv.gz').query('venue == @k and year == @y and old == "sent"')
    eq(c.j[c.old],old.j)
    eq(c.t,b.t.values[c.j])
    eq(c.dual[c.old],old.dual)
    rows=[]
    for day in range(275,len(a)//D,30):
        path=HERE/'predictions/models'/f'{k}-{y}-{day}.json'
        model=json.loads(path.read_text())
        lo,split,end=(day-275)*D,(day-60)*D,day*D
        j=np.flatnonzero(v[lo:split-H]&ready[lo:split-H])+lo
        cal=np.flatnonzero(ready[split:end-H])+split
        assert j[-1]+H<cal[0] and cal[-1]+H<end
        assert model['features']==list(a)
        assert (len(j),j[-1],cal[-1])==(model['samples'],model['last'],model['last_cal'])
        def prices(ids):
            entry=m[ids*5+7,0].astype(np.int64)
            close=np.rint(b.close.values[ids+H]*10000).astype(np.int64)
            np.testing.assert_array_equal(close[v[ids]],m[ids[v[ids]]*5+64,3])
            return (close-entry)*10000./entry,7*(1+close/entry)
        target=np.clip(prices(j)[0],-150,150)
        hash_=sha256(np.c_[j,target].astype('<f8').tobytes()).hexdigest()
        assert hash_==model['train_hash']
        estimator=HistGradientBoostingRegressor(max_depth=3,max_iter=60,learning_rate=.06,
                       max_bins=63,min_samples_leaf=180,l2_regularization=10,random_state=23,
                       early_stopping=False).fit(a.values[j],target)
        test=np.arange(end,min(end+30*D,len(b)-H))
        test=test[ready[test]]
        all_=a.values[np.r_[cal,test]]
        cmp=estimator.predict(all_)
        exported=recursive_export(model,all_)
        eq(cmp,exported)
        sc=exported[:len(cal)]
        p=exported[len(cal):]
        limits=np.percentile(np.maximum(0,np.c_[sc,-sc]),98,axis=0)
        eq(limits,model['cuts'])
        cal_side=np.sign(sc)
        selected=(cal_side!=0)&(abs(sc)>=np.where(cal_side>0,limits[0],limits[1]))
        actions=np.array(verify_budget(cal,selected,np.zeros(len(cal),bool),y,'free'))
        for conf in model['calibration']:
            s=conf['side']
            eligible=cal[(cal_side==s)&v[cal]&(actions=='sent')]
            ret,fee=prices(eligible)
            mean=float((s*ret-fee).mean()) if len(eligible) else np.nan
            eq([len(eligible),mean],[conf['n'],np.nan if conf['avg'] is None else conf['avg']])
            assert conf['enabled']==(len(eligible)>=30 and mean>2)
        sides=np.sign(p)
        raw=(sides!=0)&(abs(p)>=np.where(sides>0,limits[0],limits[1]))
        worth=raw&(abs(p)>=16)&np.where(sides>0,model['calibration'][0]['enabled'],model['calibration'][1]['enabled'])
        part=c[c.block==day]
        take=raw|np.isin(test,old.j)
        eq(test[take],part.j)
        eq(p[take],part.pred)
        eq(sides[take],part.vote)
        eq(raw[take],part.raw)
        eq(worth[take],part.economic)
        rows.append(dict(venue=k,year=y,day=day,train=len(j),cal=len(cal),scored=len(test),
                         max_error=float(abs(cmp-exported).max())))
    for name in RULES:
        wanted=c.economic if name=='worth' else c.raw
        labels=verify_budget(c.j,wanted,c.old,y,name)
        assert labels==c[name].to_list()
    print(k,y,'refit full grid and budgets OK',flush=True)
    return rows


if __name__=='__main__':
    pin('FORECASTS')
    with ProcessPoolExecutor(max_workers=3) as pool:
        rows=[r for part in pool.map(check,GROUPS) for r in part]
    pd.DataFrame(rows).to_csv(Path(sys.argv[1]),index=False)
