"""Prices are exact integers. A close test stays on the original five-minute clock."""
from feed import np


def classify(ticks,idx,offset,earliest):
    # idx is a zero-based 5m candle index. k is the open minute of the next candle.
    k=(np.asarray(idx)+1)*5
    assert k.min()>=5 and k.max()+60<=len(ticks)
    ref=(ticks[k+offset,0] if offset else ticks[k-1,3]).astype('int64')
    j=np.arange(len(k))
    def future(col,skip):
        windows=np.lib.stride_tricks.sliding_window_view(ticks[:,col],60-skip)
        return windows[k+skip].astype('int64')
    up=future(1,offset)*400>=ref[:,None]*401
    down=future(2,offset)*400<=ref[:,None]*399
    touch=up|down
    first=touch.argmax(axis=1)
    side=up[j,first].astype(int)-down[j,first].astype(int)
    when=np.where(touch.any(axis=1),first+offset,-1)
    closes=ticks[k[:,None]+np.arange(4,60,5),3].astype('int64')
    delta=closes-ref[:,None]
    hit=np.abs(delta)*2000>=ref[:,None]*7
    which=hit.argmax(axis=1)
    direction=np.where(hit.any(axis=1),np.sign(delta[j,which]),0)
    end=np.where(direction!=0,which+1,0)
    ok=(when>=earliest)&(side==direction)&(side!=0)
    return np.where(ok,side,0),when,side,direction,end


def persistent(ticks,idx,delay=15):
    assert delay in (15,89)
    offset=1 if delay==15 else 2
    orig=classify(ticks,idx,0,10+offset)
    later=classify(ticks,idx,offset,10+offset)
    both=np.where(orig[0]==later[0],orig[0],0)
    return both,orig,later
