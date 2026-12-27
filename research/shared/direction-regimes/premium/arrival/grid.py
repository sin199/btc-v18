"""Market paths only. Keep missing samples and all ties, independent of the alert direction."""
import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view
from pathlib import Path
import sys
from ..files import check,HERE,require_files,csv
from ..tape import windows
from ..pace.parent import legacy
from spot.prints.collect import windows as earlier
from near.archive import pinned

SLOTS=np.arange(180,361)
SPAN=2170
FIELDS=['t','lag','entry','end','entry_ms','end_ms','hit_sec','side']


def lookup(x):
    """Map every market second to the first print in [j, j+10). No backward fill."""
    n=x.shape[1]
    indices=np.arange(n)
    f=np.minimum.accumulate(np.where(x[:,:,0]>0,indices,n)[:,::-1],axis=1)[:,::-1]
    def leg(offset):
        start=SLOTS+offset
        nxt=f[:,start]
        valid=(nxt<n)&(nxt<start+10)
        j=np.minimum(nxt,n-1)
        def field(i):
            return np.where(valid,np.take_along_axis(x[:,:,i],j,axis=1),0)
        return field(0),field(1)
    return leg(0),leg(1800)


def first(x,price):
    """Find both barriers on full one-second windows, excluding offsets 1800 and later."""
    def view(a):
        return sliding_window_view(a,1800,axis=1)[:,180:361]
    high=view(x[:,:,2]*500)
    low=view(np.where(x[:,:,7]!=0,x[:,:,3]*500,np.iinfo('int64').max))
    up=high>=price[:,:,None]*501
    down=low<=price[:,:,None]*499
    hit=(up|down)&(price[:,:,None]>0)
    pos=hit.argmax(2)
    active=hit.any(2)
    def there(a):
        return np.take_along_axis(a,pos[:,:,None],axis=2)[:,:,0].astype('int8')
    return np.where(active,pos,-1),np.where(active,there(up)-there(down),0)


def section(times,x):
    check(x.shape[1]>=SPAN and len(times)==len(x),'complete number of seconds')
    (tm,entry),(te,end)=lookup(x)
    crossing,side=first(x,entry)
    values=[entry,end,tm,te,crossing,side]
    return pd.DataFrame(dict(zip(FIELDS,[np.repeat(times,len(SLOTS)),np.tile(SLOTS,len(times)),
                                         *[v.ravel() for v in values]],strict=True)))


def grids(tape,legacy_cache):
    f,x=windows(tape)
    step=32
    for i in range(0,len(x),step):
        yield section(f.t.to_numpy()[i:i+step],x[i:i+step,:SPAN])
    del f,x
    old,_=legacy()
    stamps,a=earlier(legacy_cache,pinned('spot/prints/rollup.csv'),'perp',SPAN)
    j=np.searchsorted(stamps,old.t)
    check(np.array_equal(np.asarray(stamps)[j],old.t),'H matches')
    for i in range(0,len(j),step):
        yield section(old.t.to_numpy()[i:i+step],a[j[i:i+step]])


def run(tape,legacy_cache,out):
    require_files('MARKET','H_CHECK','RECEIPTS','ARRIVAL_PLAN')
    z=pd.concat(grids(tape,legacy_cache),ignore_index=True).sort_values(['t','lag']).reset_index(drop=True)
    check(not z.duplicated(['t','lag']).any() and np.all(z.groupby('t').size()==len(SLOTS)),'complete grid')
    _,h=legacy()
    q=pd.read_csv(HERE/'market/quotes.csv.gz')
    expected=pd.concat([h[FIELDS],q.loc[q.lag<=360,FIELDS]]).sort_values(['t','lag']).reset_index(drop=True)
    actual=z.merge(expected[['t','lag']],on=['t','lag'],validate='1:1')
    pd.testing.assert_frame_equal(actual,expected,check_dtype=False)
    csv(z,out)
    print('Grid',len(z),'matched original quotes',len(actual),'anchors',z.t.nunique())


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
