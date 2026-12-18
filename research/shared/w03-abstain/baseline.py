"""W03 Neutral alert reconstruction. No outcome labels used."""
from pathlib import Path
from contextlib import chdir
import argparse
import os
import subprocess
import sys
import tempfile
import json

HERE = Path(__file__).resolve().parent
W01 = HERE.parent/'v19-window'
sys.path.insert(0,str(W01))
import model as old
from model import T,N,D,F,ROOT,np,pd
from simulate import native,makepaths

PERIODS = {'main':(275,365,(275,305,335)),
           'earlier':(95,275,(95,125,155,185,215,245)),
           'extra':(366,367,(365,))}
EARLY = PERIODS['earlier'][2]


def bars(k):
    with chdir(ROOT):
        base = old.load(k)[:,:6]
    parts = [base]
    for source in [W01,HERE]:
        x = pd.read_csv(source/'inputs/day.csv')
        parts.append(x.loc[x.venue==k].iloc[:,:6].values)
    b = np.vstack(parts)
    np.testing.assert_array_equal(b[:,0],T+np.arange(N+2*D)*F)
    assert np.isfinite(b).all() and (b[:,1:]>0).all()
    return b


def checks():
    if not __debug__:
        raise RuntimeError('Enable assertions')
    for root,files in [(ROOT,['CHECKSUMS']),(W01,['INPUTS.sha256','SHA256SUMS','AUDIT.sha256']),
                       (HERE,['INPUTS.sha256']),(ROOT/'codex-b',['SHA256SUMS']),
                       (ROOT/'codex-b/versions',['SHA256SUMS'])]:
        for file in files:
            subprocess.run(['sha256sum','--quiet','-c',file],cwd=root,check=True)


def run_path_bank(k,b):
    c = b[:,4]
    ret = np.r_[np.nan,np.log(c[1:]/c[:-1])]
    v = np.sqrt(.5*(old.roll(ret*ret,12)+old.roll(ret*ret,D)))
    for d in [*EARLY,365]:
        cal = np.arange((d-30)*D,d*D-12)
        end = 367*D-12 if d==365 else min((d+30)*D,275*D-12)
        query = np.r_[cal,np.arange(d*D,end)]
        if d==365:
            bank = json.loads((ROOT.parent/'web'/f'{k}.json').read_text())
            assert bank['venue']==k and bank['start']==T+N*F and bank['expires']>=b[-1,0]+F
            past = np.log(c[query[:,None]+np.arange(-23,1)]/c[query,None])
            args = past,v[query],np.array(bank['bank'])
        else:
            train = np.arange((d-90)*D,(d-30)*D-12)
            ids = np.sort(np.random.default_rng(181500+d).choice(train,1024,replace=False))
            assert ids[-1]+12<cal[0] and cal[-1]+12<d*D
            args = makepaths(b,v,ids,query)
        vals = native(*args)[:,:2]
        print(k,d,'path counts',len(query),flush=True)
        yield pd.DataFrame(dict(k=k,seg=d,i=query,up=vals[:,0],down=vals[:,1]))


def build(out):
    checks()
    if out.exists():
        raise FileExistsError(out)
    # Each output row is independent. Parallelize the existing outer loop only.
    src = (ROOT/'paths.cpp').read_text()
    loop = 'for(int r=0;r<rows;++r)'
    assert src.count(loop)==1
    parallel = src.replace(loop,'#pragma omp parallel for num_threads(3)\n '+loop)
    result = []
    with tempfile.TemporaryDirectory() as temp,chdir(temp):
        Path('calc.cpp').write_text(parallel)
        subprocess.run(['g++','-O3','-std=c++17','-fopenmp','-fPIC','-shared','calc.cpp','-o','calc.so'],check=True)
        for k in ['bn','okx']:
            result.extend(run_path_bank(k,bars(k)))
    out.parent.mkdir(exist_ok=True,parents=True)
    pd.concat(result).to_csv(out,index=False,compression={'method':'gzip','mtime':0})


def reference(k,bank):
    x = pd.read_csv(ROOT/'ref/scores.csv',float_precision='round_trip')
    main = x.loc[x.k==k,['k','seg','i','c0','c1']].rename(columns={'c0':'up','c1':'down'})
    return pd.concat([main,bank[bank.k==k]],ignore_index=True)


def fire(i,s,score,threshold,last=-100):
    out = np.zeros(len(i),int)
    for j in np.flatnonzero((score>=threshold)&(s!=0)):
        if i[j]>last+6:
            out[j] = s[j]
            last = i[j]
    return out,last


def neutral(k,ref,phase):
    start,end,days = PERIODS[phase]
    rows = []
    last = -100
    for d in days:
        z = ref.loc[ref.seg==d].sort_values('i')
        i = z.i.to_numpy()
        assert len(np.unique(i))==len(i)
        s = np.sign(z.up-z.down).to_numpy(int)
        score = np.maximum(z.up,z.down).to_numpy()/2048
        cal = i<d*D
        assert i[cal].max()+12<i[~cal].min()
        cut = np.quantile(score[cal],.98)
        sent = np.zeros(len(z),int)
        sent[cal],_ = fire(i[cal],s[cal],score[cal],cut)
        sent[~cal],last = fire(i[~cal],s[~cal],score[~cal],cut,last)
        rows.append(pd.DataFrame(dict(i=i,seg=d,cal=cal,score=score,cut=cut,choice=s,Neutral=sent)))
    trace = pd.concat(rows,ignore_index=True)
    if phase=='main':
        w = pd.read_csv(W01/'results/decisions.csv.gz',float_precision='round_trip')
        w = w[(w.venue==k)&(w.phase=='archive')&w.ready]
        test = trace[~trace.cal]
        np.testing.assert_array_equal(test[['i','choice','Neutral']],w[['i','choice','Neutral']])
        np.testing.assert_allclose(test.score,w.Neutral_score)
    return trace


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    build(args.output.resolve())
