"""Conservative lead time before a 20bp excursion, with complete flags on both venues."""
from dual import ROOT,BASE,check,read,np,pd,sys,Path,PERIODS,MIN,oi,ProcessPoolExecutor

FIELDS = ('missing right moved first_right first_wrong ambiguous quiet '
          'room strict joint').split()


def classify(m,v,t0,r,d):
    if not v[r.j]:
        return [True]+[False]*9
    k = (r.t-t0)//MIN
    i = (r.t+d*1000+MIN-1-t0)//MIN
    assert i>k
    old = int(m[k-1,3])
    p = int(m[i,0])
    def touch(start,px):
        return 500*abs(int(px)-start)>=start
    moved = any(touch(old,x) for bar in m[k:i] for x in bar[1:3])
    right = (int(m[i+14,3])-p)*r.side>0
    status = 'quiet'
    room = False
    for j in range(i,i+30):
        up = int(m[j,1])*500>=501*p
        dn = int(m[j,2])*500<=499*p
        if up or dn:
            status = 'ambiguous' if up and dn else ('first_right' if up==(r.side==1) else 'first_wrong')
            room = status=='first_right' and j*MIN+t0>=r.t+d*1000+5*MIN
            break
    return [False,right,moved,*[status==s for s in FIELDS[3:7]],room,room and not moved,room and not moved and right]


def matrix(m,v,f,d):
    k = 5*(f.j.values+1)
    gap = 2 if d==89 else 1
    p = m[k+gap,0].astype('int64')
    ref = m[k-1,3].astype('int64')
    valid = v[f.j.values]
    pre = m[k[:,None]+np.arange(gap),1:3].astype('int64')
    moved = (np.abs(pre-ref[:,None,None]).max((1,2))*500>=ref)&valid
    bars = m[k[:,None]+gap+np.arange(30)].astype('int64')
    hit = (bars[:,14,3]-p)*f.side.values>0
    up = (bars[:,:,1]-p[:,None])*10000>=20*p[:,None]
    dn = (p[:,None]-bars[:,:,2])*10000>=20*p[:,None]
    a,b = [np.c_[x,np.ones(len(x),bool)].argmax(1) for x in [up,dn]]
    sign = (b-a)*f.side.values
    pos = (sign>0)&valid
    room = pos&((gap+np.minimum(a,b))*60-d>=300)
    return np.column_stack([~valid,hit&valid,moved,pos,(sign<0)&valid,(a==b)&(a<30)&valid,
                            (a==30)&(b==30)&valid,room,room&~moved,room&~moved&hit])


def compute(venue):
    rows = []
    for method,path in [('dual',ROOT/'locked/alerts.csv'),('balanced',ROOT/'supplement/balanced.csv'),
                        ('price20',BASE/'locked/calls.csv.gz')]:
        q = read(path)
        if method=='price20':
            q = q[q.price20]
        rows.append(q[q.venue==venue][['t','j','year','side']].assign(method=method))
    answers = []
    for y,f in pd.concat(rows,ignore_index=True).groupby('year'):
        b,m,v,_ = oi.market(venue,y)
        for d in [15,89]:
            observed = [classify(m,v,int(b.t.iat[0])-300000,r,d) for r in f.itertuples()]
            np.testing.assert_array_equal(observed,matrix(m,v,f,d))
            a = f.assign(delay=d,venue=venue)
            a[FIELDS] = np.asarray(observed)
            answers.append(a)
    return pd.concat(answers,ignore_index=True)


if __name__=='__main__':
    check('LOCK','PROXY','BALANCED')
    with ProcessPoolExecutor(2) as pool:
        rows = pd.concat(pool.map(compute,['bn','okx']),ignore_index=True)
    prev = read(ROOT/'proxy/summary.csv').set_index(['venue','method','delay','period','side'])
    out = []
    for (k,name,d),f in rows.groupby(['venue','method','delay']):
        for p,ys in PERIODS.items():
            a = f[f.year.isin(ys)]
            for side in [0,1,-1]:
                x = a[a.side==side] if side else a
                info = x[FIELDS].sum().to_dict()
                r = prev.loc[(k,name,d,p,side)]
                assert r.n==len(x)
                for key in ('missing','right','first_right','first_wrong','quiet','ambiguous'):
                    assert int(r[key])==info[key]
                out.append(dict(venue=k,method=name,delay=d,period=p,side=side,n=len(x),**info))
    z = pd.DataFrame(out)
    z.to_csv(Path(sys.argv[1]),index=False)
    print(z.query("period=='main' and delay==89 and side==0").to_string(index=False))
