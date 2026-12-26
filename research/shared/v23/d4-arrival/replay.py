"""Independent one-observation implementation of the published D4 model."""
import csv
from decimal import Decimal
from hashlib import sha256
import json
from math import exp,log,sqrt,fsum
from pathlib import Path
from statistics import pstdev
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
STAGE=ROOT.parent/'d4/stage/supplement'
HEAD='27b78ff0cdd96c8bc84a92fe9af68a216c65b207'


def signed_issues():
    with (STAGE/'publication.csv').open() as f:
        releases=list(csv.DictReader(f))
    assert len(releases)==145
    for slot,r in enumerate(releases,1):
        t=int(r['bar'])
        assert t==1798201800000+300000*(slot-1)
        if r['status']=='missed':
            continue
        path='research/shared/v23/d4/window/issues/okx-'+str(t)+'.json'
        raw=subprocess.check_output(['git','show',HEAD+':'+path],cwd=ROOT)
        assert sha256(raw).hexdigest()==r['sha256']
        msg=json.loads(raw)
        assert msg['bar']==t and t<=msg['issued']<t+90000
        assert max(int(r['committed'])+999,int(r['confirmed']),int(r['http_date'])+999)<msg['issued']+1800000
        yield slot,r['sha256'],msg


def vector(issue):
    bars=issue['bars']
    assert len(bars)==289 and all(b[0]==issue['bar']-300000*(288-i) for i,b in enumerate(bars))
    o,h,l,c,v,w,index,mark=zip(*(b[1:] for b in bars))
    assert all(a<=b<=d and a<=e<=d and size>0 for a,b,d,e,size in zip(l,c,h,o,v))
    def logs(x):
        return [10000*log(p) for p in x]
    o,h,l,c,w=map(logs,(o,h,l,c,w))
    last=c[-1]
    sign=next((1 if last>c[-1-u] else -1 for u in (12,6,3,1,24,72) if c[-1-u]!=last),1)
    def clamp(x,m=4):
        return max(-m,min(x,m))
    def diff(n,skip=0):
        j=288-skip
        return c[j]-c[j-n]
    def scale(n,skip=0):
        return sqrt(max(n,fsum(diff(1,k)**2 for k in range(skip,n+skip))))
    def move(n,skip=0):
        return round(clamp(diff(n,skip)/scale(n,skip)),6)
    rv=scale(288)/sqrt(288)
    av=fsum(v[-288:])/288
    z={}
    for n in (1,3,6,12,36,72,288):
        scale_n=scale(n)
        high,low=max(h[-n:]),min(l[-n:])
        span=max(high-low,1)
        wap=fsum(p*s for p,s in zip(w[-n:],v[-n:]))/fsum(v[-n:])
        z[f'move{n}']=sign*move(n)
        z[f'eff{n}']=sign*round(diff(n)/max(1,fsum(abs(diff(1,k)) for k in range(n))),6)
        z[f'edge{n}']=sign*round((2*last-high-low)/span,6)
        z[f'wap{n}']=sign*round(clamp((last-wap)/scale_n),6)
        if n>36:
            continue
        vol=clamp(log(fsum(v[-n:])/(n*av)))
        z[f'activity{n}']=vol
        z[f'relative_volatility{n}']=clamp(log(scale_n/(sqrt(n)*rv)))
        z[f'wick{n}']=sign*(min(last,o[-n])-low-high+max(last,o[-n]))/span
        z[f'volume_pressure{n}']=sign*move(n)*vol
        z[f'slowdown{n}']=sign*(move(n)-move(n,n))
        z[f'price_per_volume{n}']=sign*clamp((last-o[-n])/scale_n/(.5+exp(vol)),5)
    z.update(prior_hour=sign*move(12,12),exhaustion=sign*(move(3)-move(12,3)),
             close_vwap=sign*clamp((last-w[-1])/rv,5),hour_effort=abs(move(12)*z['eff12']),
             day_realized_volatility=log(rv),directional_persistence=move(12)*move(12,12))
    for name,prices in [('index_px',index),('mark_px',mark)]:
        gaps=[x-y for x,y in zip(c,logs(prices))][-288:]
        sd=max(.1,pstdev(gaps))
        z[name+'_dist']=sign*round(clamp((gaps[-1]-fsum(gaps)/288)/sd,5),6)
        for n in (1,3,12):
            z[name+'_change'+str(n)]=sign*round(clamp((gaps[-1]-gaps[-1-n])/sd,5),6)
    net=[]
    assert len(issue['taker'])==24
    for item,b in zip(issue['taker'],bars[-25:-1],strict=True):
        assert int(item[0])+300000==b[0]
        sell,buy=(round(Decimal(q),2) for q in item[1:])
        assert sell>=0 and buy>=0 and abs((sell+buy)/100-Decimal(str(b[5])))<Decimal('1e-7')
        net.append(float((buy-sell)/100))
    def flow(n,skip=0):
        end=24-skip
        total=fsum(v[264+end-n:264+end])
        return sign*fsum(net[end-n:end])/total,total/n
    for n in (1,3,6,12):
        part,volume=flow(n)
        past,_=flow(n,n)
        z[f'flow{n}']=part
        z[f'flow_change{n}']=part-past
        z[f'flow_price{n}']=part*sign*move(n,1)
        z[f'weak_response{n}']=part/(.25+abs(move(n,1)))
        z[f'flow_effort{n}']=part*clamp(log(volume/av))
    return sign,{k:round(val,7) for k,val in z.items()}


def leaf(row,tree):
    i=0
    for _ in range(4):
        k,threshold,lo,hi,val=tree[i]
        if lo==i==hi:
            return val
        i=lo if row[k]<=threshold else hi
    raise ValueError('unexpected tree depth')


def main(dest):
    w=json.loads((ROOT.parent/'d4/weights.json').read_text())
    assert w['through']==1794787200000 and w['cutoff']==1797379200000
    with (ROOT/'frozen.csv').open() as f:
        frozen={int(z['slot']):z for z in csv.DictReader(f)}
    errors=[]
    seen=set()
    for slot,digest,r in signed_issues():
        k=frozen[slot]
        assert r['issued']>w['cutoff'] and digest==k['sha256']
        seen.add(slot)
        ref,z=vector(r)
        d=r['d4']
        assert len(z)==92 and set(z)==set(w['features']) and ref==d['reference']
        x=[z[key] for key in w['features']]
        for j,h in enumerate(w['heads']):
            assert h['end']<w['through']
            u=fsum(a*b for a,b in zip(x,h['coef'],strict=True))+h['offset']
            v=fsum(leaf(x,tree) for tree in h['trees'])+h['initial']
            score=(u+v)*.5
            err=max(abs(u-d['linear'][j]),abs(v-d['tree'][j]),abs(score-d['continuation_logits'][j]))
            direction=ref if score>0 else -ref
            assert direction==d['directions'][j]==int(k['d4_'+str(h['minutes'])])
            assert (abs(score)>=h['threshold'])==d['strong'][j]==bool(int(k['strong_'+str(h['minutes'])]))
            errors.append(err)
    assert len(errors)==426 and seen==set(frozen) and max(errors)<1e-10, max(errors)
    result=dict(issues=len(seen),scores=len(errors),max_error=max(errors),features=92)
    with dest.open('x') as f:
        print(json.dumps(result,sort_keys=True),file=f)
    print(result)


if __name__=='__main__':
    main(Path(sys.argv[1]))
