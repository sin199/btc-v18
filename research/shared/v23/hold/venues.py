"""Pin candidate clocks. Add Binance taker flow from independent one and five minute packages."""
from pathlib import Path
import sys
import gzip
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
HERE=Path(__file__).resolve().parent
FLOW=HERE.parent/'flow'
TIMING=HERE.parent/'timing'
sys.path.insert(0,str(FLOW))
import gather
from gather import D,H,STEP,SCALE,MINUTE,pd,np,inputs
from audit_source import five
import source as earlier

PRIMARY=(2022,2023)
GROUPS=[('bn',2022,360),('bn',2023,360)]+gather.SETS
FROZEN=['venue','year','j','t','a1','original','hour','long','short','block']


def verify(*names):
    if not __debug__:
        raise RuntimeError('Keep assertions enabled')
    for name in ('INPUTS',*names):
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=HERE,check=True)
    earlier.verify('DATA','CALLS')
    gather.verify('INPUTS','DATA','PREDICTIONS','CROSSCHECK')


def calendar():
    primary=pd.read_csv(TIMING/'forecasts/calls.csv').rename(columns={'all':'original'})
    other=pd.read_csv(FLOW/'forecasts/calls.csv')
    out=pd.concat([primary[primary.venue=='bn'][FROZEN],other[FROZEN]],ignore_index=True)
    assert len(out)==3973 and not out.duplicated(['venue','t']).any()
    return out


def collect(out,cache):
    verify()
    cache.mkdir(exist_ok=True,parents=True)
    refs=pd.read_csv(TIMING/'data/sources.csv')
    refs=refs[(refs.kind=='bar')&(refs.venue=='bn')].set_index('month')
    first=earlier.START
    m=earlier.unpack('bn')
    log,errors=[],[]
    buyers=np.full(len(m)//5,-1,dtype='<i4')
    def fetch(month):
        return gather.get(cache,month),five(cache,month)
    with ThreadPoolExecutor(4) as pool:
        for (info,t,x),(meta,raw) in pool.map(fetch,refs.index):
            dt=info['month']
            assert info['sha256']==refs.at[dt,'sha256'] and info['url']==refs.at[dt,'url']
            assert t==raw[0,0] and len(x)==5*len(raw)
            offset=(t-first)//STEP
            a,z=max(0,-offset),min(len(raw),len(buyers)-offset)
            i=np.arange(offset+a,offset+z)
            v=x[5*a:5*z].reshape(-1,5,6)
            np.testing.assert_array_equal(v[:,:,:5].reshape(-1,5),m[5*i[0]:5*(i[-1]+1)])
            np.testing.assert_array_equal(raw[a:z,0],first+i*STEP)
            ohlc=np.column_stack((v[:,0,0],v[:,:,1].max(1),v[:,:,2].min(1),v[:,-1,3]))
            qty=v[:,:,4:].sum(1)
            p_bad=(np.abs(ohlc-raw[a:z,1:5]*SCALE)>1.e-5).any(1)
            v_bad=(np.abs(qty-raw[a:z,5:]*1000)>1.e-5).any(1)
            zero=(v[:,:,4]==0).any(1)
            bad=p_bad|v_bad|zero
            for r in np.flatnonzero(bad):
                errors.append(dict(j=i[r],open_ms=first+i[r]*STEP,price_diff=p_bad[r],
                                   qty_diff=v_bad[r],zero=zero[r]))
            assert (buyers[i]<0).all() and qty.max()<2**31
            buyers[i]=qty[:,1]
            log.append(dict(month=dt,one_url=info['url'],one_sha=info['sha256'],five_url=meta['url'],
                       five_sha=meta['sha256'],bars=len(i),price_diff=sum(p_bad),qty_diff=sum(v_bad),excluded=sum(bad)))
    assert (buyers>=0).all() and len(log)==34
    buyers[[r['j'] for r in errors]]=-1
    out.mkdir(parents=True,exist_ok=False)
    (out/'taker.gz').write_bytes(gzip.compress(buyers.tobytes(),compresslevel=6,mtime=0))
    pd.DataFrame(log).to_csv(out/'sources.csv',index=False)
    pd.DataFrame(errors).to_csv(out/'exclusions.csv',index=False)
    print(pd.DataFrame(log).sum(numeric_only=True))


def tape(k,y):
    if y in PRIMARY:
        assert k=='bn'
        b,ticks,valid=earlier.tape(k,y)
        buy=np.frombuffer(gzip.decompress((HERE/'data/taker.gz').read_bytes()),dtype='<i4')
        off=(y-2022)*365*D
        buy=buy[off:off+len(b)]/1000
        qty=np.column_stack((b.volume.values,buy))
        qty[buy<0]=np.nan
        x=inputs(b)
    else:
        b,ticks,valid,qty,x=gather.tape(k,y)
        if k=='bn':
            qty=qty.copy()
            excluded=pd.read_csv(FLOW/'crosscheck/differences.csv')
            qty[b.t.isin(excluded.t+STEP)]=np.nan
    ok=np.isfinite(qty).all(1)
    assert (qty[ok,0]>0).all() and (qty[ok,1]>=0).all() and (qty[ok,0]+1e-7>=qty[ok,1]).all()
    np.testing.assert_allclose(qty[ok,0],b.volume.values[ok],atol=1e-6,rtol=1e-7)
    return b,ticks,valid,qty,x


if __name__=='__main__':
    collect(Path(sys.argv[1]),Path(sys.argv[2]))
