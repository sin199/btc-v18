"""Cross-check Binance against separately published five-minute aggregates."""
from gather import (HERE,Path,sys,verify,BN,hashof,cached,ZipFile,io,pd,np,DATA,STEP,SCALE,ThreadPoolExecutor,
                    FIRST,unpack,gzip,feed)


def five(cache,dt):
    name=f'BTCUSDT-5m-{dt}.zip'
    url=BN+'monthly/klines/BTCUSDT/5m/'+name
    raw=cached(cache,url)
    digest=hashof(raw)
    assert cached(cache,url+'.CHECKSUM').decode().split()==[digest,name]
    with ZipFile(io.BytesIO(raw)) as f:
        buf=f.read(name[:-4]+'.csv')
    frame=pd.read_csv(io.BytesIO(buf),header=0 if buf[:1].isalpha() else None)
    month=pd.Timestamp(dt+'-01')
    t=frame.iloc[:,0].values
    np.testing.assert_array_equal(t,month.value//10**6+np.arange(month.days_in_month*288)*STEP)
    assert frame.iloc[:,6].eq(t+STEP-1).all()
    return dict(month=dt,url=url,sha256=digest,official=digest),frame.iloc[:,[0,1,2,3,4,5,9]].values


def run(out,cache):
    verify('INPUTS','DATA','PREDICTIONS')
    cache.mkdir(exist_ok=True,parents=True)
    log=pd.read_csv(DATA/'sources.csv')
    early=unpack().reshape(-1,5,6)
    em=np.column_stack((early[:,0,0],early[:,:,1].max(1),early[:,:,2].min(1),early[:,-1,3]))/SCALE
    a=np.column_stack((em,early[:,:,4:].sum(1)/1000))
    v=np.frombuffer(gzip.decompress((DATA/'bn.gz').read_bytes()),dtype='<f8').reshape(-1,2)
    b=feed.minute('bn',feed.bars('bn'))[:5*len(v)].reshape(-1,5,4)
    bm=np.column_stack((b[:,0,0],b[:,:,1].max(1),b[:,:,2].min(1),b[:,-1,3]))/SCALE
    tables=[(FIRST,a),(feed.START,np.column_stack((bm,v)))]
    rows,details=[],[]
    for start,x in tables:
        m=log.loc[(log.kind=='minutes')&((log.month<'2023')==(start==FIRST)),'month']
        counted=0
        with ThreadPoolExecutor(4) as pool:
            for record,five_min in pool.map(lambda d:five(cache,d),m):
                ij=(five_min[:,0].astype('int64')-start)//STEP
                use=(ij>=0)&(ij<len(x))
                j=ij[use]
                counted+=len(j)
                delta=np.abs(x[j]-five_min[use,1:])>1.e-7
                missing=~np.isfinite(x[j]).all(1)
                flow=delta[:,4:].any(1)
                px=delta[:,:4].any(1)
                for row in np.flatnonzero(missing|flow|px):
                    details.append(dict(t=start+int(j[row])*STEP,volume_unusable=missing[row],
                                        price_diff=px[row],volume_diff=flow[row]))
                rows.append(dict(**record,checked=len(j),price_diff=sum(px),excluded=sum(missing),
                                 volume_diff=sum(flow),buy_diff=sum(delta[:,5])))
        assert counted==len(x)
    out.mkdir(parents=True,exist_ok=False)
    result=pd.DataFrame(rows)
    result.to_csv(out/'five_minute.csv',index=False)
    pd.DataFrame(details).to_csv(out/'differences.csv',index=False)
    print(result.sum(numeric_only=True))


if __name__=='__main__':
    run(Path(sys.argv[1]),Path(sys.argv[2]))
