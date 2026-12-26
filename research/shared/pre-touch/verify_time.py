"""Independent integer event scan. Recreate prices, fund charges, delays and confirmation ordering."""
import json
import math
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from check_inputs import series, utc, M, ROOT

ZERO=utc('2021-11-01')
TEST=utc('2023-12-01')


def eq(x,y):
    assert x==y or (math.isnan(x) and math.isnan(y)) or abs(x-y)<1e-8,(x,y)


class History:
    def __init__(self,cache):
        p=series(cache,'perp')
        self.o,self.h,self.l,self.c=np.rint(p[:,1:5]*100).astype('int64').T
        self.active=p[:,5]>0
        marks=series(cache,'mark')
        fee=series(cache,'fee')
        self.funds={int(t):value*marks[int((t-ZERO)//M)-1,1] for t,value in fee[1:]}

    def first(self,i,j,x):
        for k in range(i,j):
            up=self.h[k]*10000>=x*10020
            down=self.l[k]*10000<=x*9980
            if up or down:
                return k-i,int(up)-int(down)
        return -1,0

    def val(self,i):
        return self.o[i] if i<len(self.o) and self.active[i] else 0

    def fee(self,i,j,x):
        first=ZERO+M*i
        due=(first//(480*M)+1)*480*M
        if due<=ZERO+j*M:
            return 1,self.funds[due]/(x/100)*1e4
        return 0,0.

    def when(self,k,s,level):
        return next((j for j in range(k,k+30)
                     if (self.h[j] if s==1 else self.l[j])*s>=level*s),None)

    def candidates(self,book,q):
        assert len(q)==3*len(book)
        assert set(q.delay)=={1,2,5} and not q.duplicated(['t','delay']).any()
        for r in q.itertuples():
            b=book[r.t]
            k=b.i
            i=k+r.delay
            j=i+30
            assert (r.entry,r.end)==(self.val(i),self.val(j))
            assert r.ok==int(self.active[i] and self.active[j])
            assert r.whole==int(all(self.active[k:j+1]))
            assert (r.first_minute,r.first_side)==self.first(i,j,self.o[i])
            assert bool(r.moved_before)==(self.first(k,i,b.close)[0]>=0)
            level=b.H if b.a==1 else b.L
            first=self.when(k,b.a,level)
            assert bool(r.touched_before)==(first is not None and first<i)
            next_hit=self.when(i,b.a,level)
            assert r.level_minute==(-1 if next_hit is None else next_hit-i)
            paid,value=self.fee(i,j,self.o[i])
            assert r.settlement==paid
            eq(r.fund_bp,value)

    def monitor(self,z,book,signals):
        assert z.t.tolist()==list(book)
        assert np.array_equal(z.watch,signals)
        ready=[]
        for r in z.itertuples():
            b=book[r.t]
            bound=b.H if b.a>0 else b.L
            assert (r.line,r.side,r.prior)==(bound,b.a,b.M_side)
            i=b.i
            crossing=np.flatnonzero((self.h[i:i+32]>=b.H) if b.a==1 else (self.l[i:i+32]<=b.L))
            gap=np.flatnonzero(~self.active[i:i+32])
            step=crossing[0] if len(crossing) else 32
            if len(gap) and gap[0]<=step:
                assert r.state=='missing' and r.u==0
            elif step<7:
                assert r.state=='early' and r.u==0
            elif step==32:
                assert r.state=='expires' and r.u==0
            else:
                assert r.state=='ready' and r.u==r.t+(step+1)*M
                assert r.wait==step and r.outside==int((self.c[i+step]-bound)*b.a>=0)
                ready.append(r)
            assert bool(r.C)==(r.state=='ready' and r.watch==1)
        for key in ['C60','All60']:
            prior=0
            for r in sorted(ready,key=lambda x:(x.u,x.t)):
                if key=='C60' and not r.C:
                    assert r.C60==0
                    continue
                ok=r.u-prior>=60*M
                assert getattr(r,key)==(1 if ok else -1)
                if ok:
                    prior=r.u
        return ready

    def checked_confirmation(self,ready,ledger):
        assert len(ledger)==3*len(ready) and set(ledger.delay)=={1,2,5}
        assert not ledger.duplicated(['t','delay']).any()
        events={r.t:r for r in ready}
        for r in ledger.itertuples():
            b=events[r.t]
            for field in ('side','line','prior','watch','state','wait','u','outside','C','C60','All60'):
                assert getattr(r,field)==getattr(b,field)
            k=(r.t-ZERO)//M
            u=(r.u-ZERO)//M
            i=u+r.delay
            j=i+30
            x,y=self.val(i),self.val(j)
            assert r.entry==x and r.end==y and r.ok==bool(x*y)
            assert r.ok  # This frozen ledger has a price at both ends for all confirmations.
            v0,v1=self.val(k+2),self.val(k+32)
            s=b.side
            assert r.old_ok==bool(v0*v1)
            assert r.old_hit==bool(v0*v1 and s*(v1-v0)>0)
            assert r.first_leg==bool(v0 and s*(x-v0)>0)
            assert r.room==bool(i<k+32 and v1)
            assert r.rest==bool(r.room and s*(v1-x)>0)
            assert r.old_room_hit==bool(r.room and r.old_hit)
            eq(r.old_bp,1e4*s*(v1/v0-1) if v0*v1 else np.nan)
            eq(r.first_leg_bp,1e4*s*(x/v0-1) if v0 else np.nan)
            eq(r.rest_bp,1e4*s*(v1/x-1) if r.room else np.nan)
            assert r.right==(s*(y-x)>0) and r.flat==(x==y) and r.fade==(s*(y-x)<0)
            assert r.up==(y>x) and r.down==(x>y) and r.original_M==(b.prior*(y-x)>0)
            assert r.response==(r.right if b.outside else r.fade)
            funded,payment=self.fee(i,j,x)
            assert r.funded==funded
            eq(r.fund_bp,s*payment)
            gross=1e4*s*(y/x-1)
            eq(r.gross,gross)
            for unit,cost in [(7,r.net),(15,r.stress)]:
                eq(cost,gross-s*payment-unit-unit*y/x)
            start=self.first(u,i,self.c[u-1])[0]
            first,way=self.first(i,j,x)
            assert r.lead==bool(r.right and start<0 and first>=5 and way==s and all(self.active[u:j+1]))

    def market(self):
        # Independent anchor replay using earliest offsets and a 60 minute time lock.
        t0=(TEST-ZERO)//M
        valid=[]
        for start in range(t0,len(self.o)-30,5):
            delta=self.o[start+30]-self.o[start]
            if abs(delta)*500<self.o[start] or not all(self.active[start:start+31]):
                continue
            f,s=self.first(start,start+30,self.o[start])
            if f>=5 and s*delta>0:
                valid.append((start+f,start,s))
        waves=[]
        for hit,start,s in sorted(valid):
            if not waves or ZERO+hit*M>=waves[-1][2]+60*M:
                waves.append([ZERO+start*M,s,ZERO+hit*M])
        np.testing.assert_array_equal(pd.read_csv(ROOT/'observed/waves.csv').values,waves)
        return len(waves)


def verify(cache):
    h=History(cache/'raw')
    book={r.t:r for r in pd.read_csv(ROOT/'calls.csv.gz').itertuples() if r.t>=TEST}
    q=pd.read_csv(ROOT/'observed/outcomes.csv.gz')
    h.candidates(book,q)
    x=pd.read_csv(ROOT/'cross-calls.csv.gz').query('t>=@TEST')
    assert x.t.tolist()==list(book)
    ready=h.monitor(pd.read_csv(ROOT/'confirms.csv.gz'),book,x.C.values)
    ledger=pd.read_csv(ROOT/'confirm-results/ledger.csv.gz')
    h.checked_confirmation(ready,ledger)
    return dict(candidates=len(book),windows=len(q),ready=len(ready),watch_ready=sum(r.C for r in ready),
                confirmation_windows=len(ledger),waves=h.market())


if __name__=='__main__':
    assert __debug__
    result=verify(Path(sys.argv[1]))
    print(result)
    with Path(sys.argv[2]).open('x') as f:
        print(json.dumps(result,sort_keys=True,indent=2),file=f)
