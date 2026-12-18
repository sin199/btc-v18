"""Price paths in bar time. All outcome fields are measured after taking a decision."""
from source22 import np, pd, net, D

HOLDS = (5,15,30,55,60,120)
RULES = [f'h{h}' for h in HOLDS]+['bracket','reverse','combo']
COSTS = [(0,0),(5,2),(10,5)]
LABEL = ['timeout','stop','target','reverse']


def risk(b):
    hi,lo,c = b[:,2:5].T
    prev = np.r_[c[0],c[:-1]]
    tr = np.maximum(hi,prev)-np.minimum(lo,prev)
    atr = pd.Series(tr).rolling(14).mean().to_numpy()
    return np.maximum(14.,2e4*atr/c)


def close_paths(b,d,ix,side,delay,risk_bp):
    """Yield rule, end boundary, execution price, reason code, ambiguous, full-horizon MFE/MAE."""
    start = ix+1+delay//5
    entry = b[start,1]
    best, worst = entry.copy(),entry.copy()
    zeros = np.zeros(len(ix),int)
    for n in range(1,25):
        j = start+n-1
        hi,lo = b[j,2],b[j,3]
        best = np.where(side>0,np.maximum(best,hi),np.minimum(best,lo))
        worst = np.where(side>0,np.minimum(worst,lo),np.maximum(worst,hi))
        if 5*n in HOLDS:
            yield f'h{5*n}',start+n,b[j,4],zeros,zeros,best.copy(),worst.copy()

    # First eligible barrier during 11 bars. No price improvement for a target gap.
    stop = entry*(1-side*risk_bp/1e4)
    target = entry*(1+side*2*risk_bp/1e4)
    finish = start+11
    stop_at,rev_at = finish.copy(),finish.copy()
    price = b[finish-1,4].copy()
    reason,ambig = zeros.copy(),zeros.copy()
    for n in range(11):
        j = start+n
        op,hi,lo = b[j,1],b[j,2],b[j,3]
        down = np.where(side>0,lo<=stop,hi>=stop)
        up = np.where(side>0,hi>=target,lo<=target)
        fresh = (reason==0)&(up|down)
        gap_up = (side*(op-target)>=0)
        gap_down = (side*(op-stop)<=0)
        lose = down&~gap_up
        price[fresh] = np.where(lose,np.where(gap_down,op,stop),target)[fresh]
        reason[fresh] = np.where(lose,1,2)[fresh]
        ambig[fresh] = (down&up&~gap_up&~gap_down)[fresh]
        stop_at[fresh] = j[fresh]+1
        if 1<=n<=8:
            # Second contrary close is at j+1. Wait another full bar to execute.
            flip = (d[j-1]==-side)&(d[j]==-side)
            rev_at[flip] = np.minimum(rev_at[flip],j[flip]+2)
    yield 'bracket',stop_at,price,reason,ambig,None,None
    reverse = rev_at<finish
    rev_price = np.where(reverse,b[rev_at,1],b[finish-1,4])
    yield 'reverse',rev_at,rev_price,3*reverse,zeros,None,None
    # A barrier in the last waiting bar precedes the scheduled open.
    first = (reason!=0)&(stop_at<=rev_at)
    y = np.where(first,price,rev_price)
    why = np.where(first,reason,3*reverse)
    # At a simultaneous opening gap honor the resting order before the reversal.
    on_open = ~first&reverse
    tp = on_open&(side*(y-target)>=0)
    sl = on_open&(side*(y-stop)<=0)
    y[tp],why[tp],why[sl] = target[tp],2,1
    yield 'combo',np.minimum(stop_at,rev_at),y,why,ambig*first,None,None


def funding(cash,start,end,entry,side):
    """Price reference at settlement. A non-crossing position has zero funding by definition."""
    step = D//3
    next_at = (start//step+1)*step
    cross = next_at<=end
    value = np.zeros(len(start))
    value[cross] = -1e4*side[cross]*cash[next_at[cross]]/entry[cross]
    return value,cross


def serial(ix,end):
    """One open or pending position per venue. No use of the next direction while occupied."""
    reserved = -1
    keep = np.zeros(len(ix),bool)
    for a,t in enumerate(ix):
        if t+1>=reserved:
            keep[a] = True
            reserved = end[a]
    return keep
