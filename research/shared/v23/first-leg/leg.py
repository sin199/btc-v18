"""Data adapter and symmetric first-passage labels for direction-only experiments."""
from pathlib import Path
import subprocess
import sys
import json
from concurrent.futures import ProcessPoolExecutor

ROOT = Path(__file__).resolve().parent
PREVIOUS = ROOT.parent/'final-reach'
sys.path.insert(0,str(PREVIOUS))
import reach_data as src
from reach_data import pd,np,read,market,D,MIN,TAIL,GZIP

DAY = MIN*1440
HOLDOUT = (2024,2025,2026,TAIL)
PERIODS = {'main':(2024,2025),'first':(2024,),'second':(2025,),'recent':(2026,),'extra':(TAIL,)}
SPECS = [(89,20),(15,20),(89,10),(89,30)]


def verify(*names):
    src.check('FORECAST','STRICT')
    for name in ['INPUTS',*names]:
        subprocess.run(['sha256sum','--quiet','-c',name+'.sha256'],cwd=ROOT,check=True)


def samples(b,v):
    j = np.arange(275*D,len(b)-12)
    # v[i] covers bars i..i+12. Ending this mask at j is causal.
    return j[v[j-12]]


def first(m,j,offset,bp):
    """1 = up, -1 = down, 0 = neither, 2 = ambiguous. Prices scaled by 10,000."""
    ids = (j+1)*5+offset
    p = m[ids,0].astype(np.int64)
    block = ids[:,None]+np.arange(30)
    high = m[block,1].astype(np.int64)
    low = m[block,2].astype(np.int64)
    up = (high-p[:,None])*10000>=bp*p[:,None]
    dn = (p[:,None]-low)*10000>=bp*p[:,None]
    left = np.where(up.any(1),up.argmax(1),30)
    right = np.where(dn.any(1),dn.argmax(1),30)
    pos = np.minimum(left,right)
    direction = np.select([pos==30,left==right,left<right],[0,2,1],-1)
    return p,direction,pos,left,right


def design(b,m,idx):
    # Every row ends at the last minute of the just closed bar, including that minute.
    result = []
    for j in np.array_split(idx,8):
        end = 5*(j+1)
        ix = end[:,None]+np.arange(-60,0)
        o,h,l,c = [m[ix,i].astype('int64') for i in range(4)]
        features = []
        def safe(a,b):
            return np.divide(a,b,out=np.zeros(len(a)),where=b!=0)
        for width in (1,5,15,60):
            start = o[:,-width]
            close = c[:,-1]
            top = h[:,-width:].max(1)
            bottom = l[:,-width:].min(1)
            features.extend([10000*(close-start)/start,10000*(top-bottom)/start,
                             safe(2*close-top-bottom,top-bottom)])
            if width!=1:
                path = np.c_[start,c[:,-width:]]
                length = np.abs(np.diff(path,axis=1)).sum(1)
                hi = h[:,-width:][:,::-1].argmax(1)
                lo = l[:,-width:][:,::-1].argmin(1)
                features.extend([safe(close-start,length),(lo-hi)/width])
        vol = b.volume.values[j[:,None]+np.arange(-11,1)]
        phase = (b.t.values[j]%DAY)*2*np.pi/DAY
        features.extend([vol[:,-1]/vol.sum(1),np.sin(phase),np.cos(phase)])
        result.append(np.column_stack(features).round(8))
    x = np.vstack(result)
    assert x.shape==(len(idx),21) and np.isfinite(x).all()
    return x
