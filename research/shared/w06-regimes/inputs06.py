"""Verify upstream manifests and recreate the W05 mask, without using realized scores."""
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
W05 = HERE.parent/'w05-absorption'
sys.path.insert(0,str(W05))
from market import np,pd,D,N,F,T,old,prior,bars,market,read_csv,baseline,check,lag
from extend import complete
from run import measure,log_method,divide
from audit import ind,previous
sys.path.insert(0,str(HERE))

KEYS = ('bn','okx')
END = 367*D
PERIODS = dict(main=(275,365),earlier=(245,275),older=(95,245),extra=(365,367))


def checks():
    check()
    for f in ('SHA256SUMS','EXTENDED.sha256','AUDIT.sha256','SCALE.sha256'):
        subprocess.run(['sha256sum','-c','--quiet',f],cwd=W05,check=True)
    subprocess.run(['sha256sum','-c','--quiet','INPUTS.sha256'],cwd=HERE,check=True)


def extract(frame,k):
    part = frame.loc[frame.venue==k]
    b = part[['t','o','h','l','c','v']].to_numpy(float)
    good = np.isclose(part.total,b[:,5],rtol=1e-7,atol=1e-6)&part.buy.between(0,part.v)
    np.testing.assert_array_equal(good,part.ok)
    return b,np.where(good,part.buy,np.nan)


def source(k):
    sub,tape,_,_ = market(k)
    if k=='okx':
        complete(W05/'history',sub,tape)
    b = bars(k)
    extra,buy = extract(read_csv(HERE/'tail.csv'),k)
    np.testing.assert_allclose(extra,b[len(sub):],atol=1e-6,rtol=0)
    active = np.r_[tape[2].sum(1),buy]
    base = baseline(k).Neutral
    eligible = np.ones(len(b),bool)
    i = np.arange(275*D,N-12)
    eligible[i] = np.isin(i,base.index)
    return (b,active,eligible),base


def reference05(k):
    keys = ['venue','phase','i','seg','Neutral','ready','scale','ImpactUp','ImpactDown']
    files = ['results'] if k=='bn' else ['results','extended']
    z = pd.concat([pd.read_csv(W05/f/'decisions.csv.gz',usecols=keys,low_memory=False,
                               float_precision='round_trip') for f in files])
    z = z[z.venue==k].set_index('i').sort_index()
    assert z.index.is_unique
    return z


def attach(data,frame,k):
    b,active,eligible = data
    rows,buy = extract(frame,k)
    np.testing.assert_array_equal(rows[:,0],T+(END+np.arange(len(rows)))*F)
    return np.vstack([b,rows]),np.r_[active,buy],np.r_[eligible,np.ones(len(rows),bool)]
