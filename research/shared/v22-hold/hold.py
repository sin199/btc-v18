"""Direction after waiting and actually holding. No choice of exit based on later prices."""
from market import np,pd,M,T,F,local,net,DEC18,SNAP

HOLDS = (30,45,60)


def path(m,ix,s,delay=1):
    ix,s=np.asarray(ix,int),np.asarray(s,int)
    assert (abs(s)==1).all()
    n=len(ix)
    e=5*(ix+1)+delay
    a=np.full(n,np.nan)
    valid=e<len(m) if delay else e<=len(m)
    a[valid]=m[e[valid],0] if delay else m[e[valid]-1,3]
    out=dict(i=ix,side=s,delay=delay,entry=a)
    for h in HOLDS:
        ok=e+h<=len(m)
        y=np.full(n,np.nan)
        y[ok]=m[e[ok]+h-1,3]
        out[f'close{h}']=y
        out[f'bp{h}']=1e4*s*(y/a-1)
        out[f'net{h}']=net(a,y,s,5,2)
        out[f'dir{h}']=np.sign(s*(y-a))
    # Between minutes 30 and 60 inclusive. Do not condition accuracy on having a positive minute.
    full=e+60<=len(m)
    peak,trough,first=np.full((3,n),np.nan)
    change=1e4*s[full,None]*(m[e[full,None]+np.arange(29,60),3]/a[full,None]-1)
    peak[full]=change.max(1)
    trough[full]=change.min(1)
    first[full]=np.where((change>0).any(1),30+np.argmax(change>0,axis=1),np.nan)
    return pd.DataFrame(dict(**out,peak=peak,trough=trough,first_favorable=first))


def stats(z):
    out=dict(n=len(z))
    for h in HOLDS:
        direction=z[f'dir{h}']
        n=direction.notna().sum()
        right=int((direction>0).sum())
        out.update({f'n{h}':n,f'right{h}':right,f'flat{h}':(direction==0).sum(),
                    f'pending{h}':len(z)-n,f'acc{h}':right/n if n else np.nan,
                    f'mean{h}':z[f'bp{h}'].mean(),f'net{h}':z[f'net{h}'].mean()})
    use=z.dropna(subset=['dir60'])
    signs=use[[f'dir{h}' for h in HOLDS]].values
    out.update(all_right=int((signs>0).all(1).sum()),all_wrong=int((signs<0).all(1).sum()),
               ever=int((use.peak>0).sum()),ever20=int((use.peak>=20-1e-9).sum()),
               always=int((use.trough>0).sum()))
    return out


def daily(m,rec,k):
    idx=np.asarray(rec.index)
    rows=[]
    for name in ['V15','V17.1','Radar']+(['V16'] if k=='bn' else []):
        z=rec[(rec.t>=DEC18)&(rec[name]!=0)]
        for delay in [1,0,5]:
            scored=path(m,z.index,z[name],delay)
            for a in scored.to_dict('records'):
                j=a['i']
                signal_time=int(rec.at[j,'t'])
                part='dec18' if signal_time<DEC18+86400000 else 'dec19'
                origin=j-1 if name=='V17.1' else j
                origin_time=int(rec.at[origin,'t'])
                rows.append(dict(venue=k,period=part,version=name,beijing=local(signal_time),source=local(origin_time),
                    mark=rec.at[j,'price'],hour_adx=rec.at[j,'adx'],why=rec.at[origin,'why'],
                    review=rec.at[origin,'shape'] if name=='V17.1' else '',**a))
    return pd.DataFrame(rows)
