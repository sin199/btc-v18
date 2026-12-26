"""Second decoder. Use byte-wise time bisection and integer decimal parsing, without pandas."""
import numpy as np


def lower(raw,first,ms):
    """Return first byte of first record at time >= ms. Caller checked time ordering."""
    lo,hi = first,len(raw)
    while lo<hi:
        mid = (lo+hi)//2
        line = raw.rfind(b'\n',lo,mid)
        i = lo if line<0 else line+1
        j = raw.find(b'\n',i)
        if j<0:
            j=len(raw)
        if int(raw[i:j].split(b',')[5])<ms:
            lo=min(j+1,len(raw))
        else:
            hi=i
    return lo


def integer(s,n):
    w,_,frac=s.partition(b'.')
    assert not frac[n:].strip(b'0') and int(w)>=0
    return int(w)*10**n+int((frac[:n]+b'0'*n)[:n])


def group(raw,start,slices,sorted_time=True):
    line=raw.split(b'\n',1)[0].strip().split(b',')
    first=0 if line[0].isdigit() else raw.index(b'\n')+1
    if first:
        assert line[0].lower()==b'agg_trade_id' and line[5:7]==[b'transact_time',b'is_buyer_maker']
    if not sorted_time:
        lines=sorted(raw[first:].splitlines(),key=lambda r:(int(r.split(b',')[5]),int(r.split(b',')[0])))
        raw=b'\n'.join(lines)+b'\n'
        first=0
    packed=[]
    for a,b,_,_ in slices:
        first_ms=start+1000*a
        begin=lower(raw,first,first_ms)
        finish=lower(raw,first,start+1000*b)
        result=[[0]*8 for _ in range(b-a)]
        last=(-1,-1)
        for row in raw[begin:finish].splitlines():
            x=row.split(b',')
            key=int(x[5]),int(x[0])
            assert key>last
            last=key
            offset=(key[0]-first_ms)//1000
            assert 0<=offset<len(result)
            s=result[offset]
            price=integer(x[1],2)
            qty=integer(x[2],3)
            assert price>0 and qty>0
            flag=x[6].lower()
            assert flag in (b'false',b'true')
            if s[0]==0:
                s[:4]=[key[0],price,price,price]
            s[2]=max(s[2],price)
            s[3]=min(s[3],price)
            s[4]=price
            s[5+(flag==b'true')]+=qty
            s[7]+=1
        packed.extend(result)
    return np.asarray(packed,dtype='<i8')
