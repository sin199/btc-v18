"""Older price-only grid. Rebuild the baseline and reuse the exact Onset policy."""
import argparse
from contextlib import chdir
from pathlib import Path
import subprocess
import sys
import tempfile

from onset import (HERE, ROOT, D, N, build, checked, lag, load, makepaths,
                   native, np, pd, process, roll)
from simulate import features, htf, fit
from delivery import rematch, ledger
sys.path.insert(0,str(HERE.parent/"v19-window"))
from model import targets

SEGMENTS = range(95,275,30)
STOP = 275*D


def baseline(k,b,temp):
    c = b[:,4]
    r = np.log(c/lag(c))
    sigma = np.sqrt(.5*(roll(r*r,12)+roll(r*r,D)))
    _,z = features(b)
    X = np.column_stack([z,htf(b,np.arange(N),12),htf(b,np.arange(N),48)])
    assert X.shape==(N,37) and np.isfinite(X[5*D:]).all()
    # Both reference folds below have a complete training mask.
    ref = pd.read_csv(checked("ref/scores.csv"),float_precision="round_trip")
    seg = 335 if k=="okx" else 275
    ref = ref[(ref.k==k)&(ref.seg==seg)]
    train = np.arange((seg-90)*D,(seg-30)*D-12)
    np.testing.assert_allclose(fit(X,train,ref.i.to_numpy(),b),ref.Pricep,atol=1e-10,rtol=0)
    prior = pd.read_csv(HERE.parent/"w03-abstain/results/paths.csv.gz")
    folds,banks,rows = [],[],[]
    for seg in SEGMENTS:
        tr = np.arange((seg-90)*D,(seg-30)*D-12)
        cal = np.arange((seg-30)*D,seg*D-12)
        te = np.arange(seg*D,min((seg+30)*D,STOP-12))
        ix = np.r_[cal,te]
        ids = np.sort(np.random.default_rng(181500+seg).choice(tr,1024,replace=False))
        p = fit(X,tr,ix,b)
        with chdir(temp):
            counts = native(*makepaths(b,sigma,ids,ix))
        ref = prior[(prior.k==k)&(prior.seg==seg)]
        np.testing.assert_array_equal(np.column_stack([ix,counts[:,:2]]),ref[["i","up","down"]])
        scores = (counts[:,:2]+(2*p[:,None]-1)*counts[:,2:])/2048
        cut = np.quantile(scores[:len(cal)].max(1),.98)
        folds.append(dict(k=k,seg=seg,trainLast=tr[-1]+12,cal=len(cal),test=len(te),cut=cut))
        banks.append(pd.DataFrame(dict(k=k,seg=seg,i=ids)))
        rows.append(pd.DataFrame(dict(k=k,seg=seg,i=ix,test=ix>=seg*D,sigma=sigma[ix],
                    Pricep=p,PriceUp=scores[:,0],PriceDn=scores[:,1],
                    **{f"c{j}":counts[:,j] for j in range(4)})))
    return pd.DataFrame(folds).set_index(["k","seg"]),pd.concat(banks),pd.concat(rows)


def summarize(k,b,test):
    universe = [x for x in targets(b[:,4],b[:,1],STOP) if x[0]>=95*D+12]
    for policy in ("Price","Onset"):
        sent = dict(test.loc[test[policy]!=0,["i",policy]].to_numpy())
        events = rematch(universe,sent)
        a = ledger(b,sent,events)
        # Segment counts follow issue time for messages and endpoint time for events.
        for seg in [0,*SEGMENTS]:
            lo,hi = (seg*D,(seg+30)*D) if seg else (95*D,STOP)
            for s in (0,1,-1):
                alerts = a[(a.i>=lo)&(a.i<hi)&((s==0)|(a.side==s))]
                ev = events[(events.e>=lo)&(events.e<hi)&((s==0)|(events.side==s))]
                n,hits,early = len(alerts),ev.i.count(),(ev.lead_s>=615).sum()
                yield dict(k=k,seg=seg,policy=policy,side=s,sent=n,events=len(ev),
                    hits=hits,early=early,early_f1=2*early/(n+len(ev)),unmatched=alerts.lead_s.isna().sum(),
                    accuracy=alerts.correct.mean(),net_bp=alerts.net_bp.mean())


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError("Enable assertions and use a new directory")
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)
    dest.parent.mkdir(exist_ok=True,parents=True)
    logs,alerts,stats = [],[],[]
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        temp = Path(folder).resolve()
        candidate = temp/"onset"
        candidate.mkdir()
        build(candidate)
        subprocess.run(["g++","-O3","-std=c++17","-shared","-fPIC",str(checked("paths.cpp")),
                        "-o",str(temp/"calc.so")],check=True)
        for k,name in [("bn","binance.bin"),("okx","okx.bin")]:
            checked(name)
            with chdir(ROOT):
                b = load(k)
            records,_,test = process(k,b,*baseline(k,b,temp),candidate,SEGMENTS)
            assert len(test)==180*D-12
            logs.extend(records)
            alerts.append(test.loc[(test.Price!=0)|(test.Onset!=0),["venue","i","t","Price","Onset"]])
            stats.extend(summarize(k,b,test))
            print(k,"verified",flush=True)
    dest.mkdir()
    pd.DataFrame(logs).to_csv(dest/"calibration.csv",index=False)
    pd.concat(alerts).to_csv(dest/"alerts.csv",index=False)
    pd.DataFrame(stats).to_csv(dest/"summary.csv",index=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    main(parser.parse_args().output.resolve())
