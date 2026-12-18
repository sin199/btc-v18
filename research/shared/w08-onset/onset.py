"""Re-score the archived Price path banks for a delivery-aware trigger."""
import argparse
from contextlib import chdir
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DELIVERY = HERE.parent/"price-delivery"
sys.path[:0] = [str(ROOT), str(DELIVERY)]
from simulate import makepaths, native, np, pd, D, N, load, lag, roll
from delivery import checked, send, STEP
from compare import run as compare


def build(temp):
    # Reuse V18's first-hit logic. A rejected first hit still blocks later
    # hits of the same sign on that projected path.
    code = checked("paths.cpp").read_text()
    guards = {
        "if(ku[j] &&": "if(j>=3 && ku[j] && std::max(p[0]*v,p[1]*v)-q[j-12]<A &&",
        "if(kd[j] &&": "if(j>=3 && kd[j] && std::min(p[0]*v,p[1]*v)-q[j-12]>B &&",
    }
    for old, new in guards.items():
        assert code.count(old)==1
        code = code.replace(old,new)
    (temp/"onset.cpp").write_text(code)
    subprocess.run(["g++","-O3","-std=c++17","-shared","-fPIC","onset.cpp","-o","calc.so"],
                   cwd=temp,check=True)


def fire(indices, side, scores, cut):
    allowed = (scores>=cut)&(side!=0)
    return send(dict(zip(indices[allowed],side[allowed])), "Price")


def calibrate(indices, side, scores, budget):
    """Greedy fixed-gap scheduling has nonincreasing size as the cut increases."""
    cuts = np.unique(scores[(side!=0)&(scores>0)])
    assert len(cuts) and budget>0
    cuts = np.append(cuts,np.nextafter(cuts[-1],np.inf))
    def count(j):
        return len(fire(indices,side,scores,cuts[j]))

    def last_at_least(n):
        left,right = -1,len(cuts)
        while right-left>1:
            mid = (left+right)//2
            if count(mid)>=n:
                left = mid
            else:
                right = mid
        return left

    high_count = last_at_least(budget)
    low_count = last_at_least(count(high_count+1))
    choices = [j for j in (low_count,high_count) if j>=0]
    best = min(choices,key=lambda j:(abs(count(j)-budget),-j))
    return cuts[best],count(best)


def process(venue, bars, folds, banks, scores, temp, segments=(275,305,335)):
    close = bars[:,4]
    r = np.log(close/lag(close))
    sigma = np.sqrt(.5*(roll(r*r,12)+roll(r*r,D)))
    logs, rows = [], []
    for seg in segments:
        fold = folds.loc[(venue,seg)]
        ids = banks[(banks.k==venue)&(banks.seg==seg)].i.to_numpy()
        part = scores[(scores.k==venue)&(scores.seg==seg)].sort_values("i")
        indices = part.i.to_numpy()
        cal = ~part.test.to_numpy()
        assert len(ids)==len(set(ids))==1024 and ids.max()+12<=fold.trainLast<indices[cal].min()
        assert indices[cal].max()+12<seg*D<=indices[~cal].min()
        assert (cal.sum(),(~cal).sum())==(fold.cal,fold.test)
        assert np.all(np.diff(indices)>0) and indices.max()+12<N
        np.testing.assert_allclose(sigma[indices],part.sigma,rtol=1e-13)
        past, scales, history = makepaths(bars,sigma,ids,indices)
        with chdir(temp):
            counts = native(past,scales,history)
        old = part[["c0","c1","c2","c3"]].to_numpy()
        assert (counts[:,:2]<=old[:,:2]).all()
        assert (abs(counts[:,2:])<=counts[:,:2]).all()
        weight = 2*part.Pricep.to_numpy()[:,None]-1
        price = (old[:,:2]+weight*old[:,2:])/2048
        np.testing.assert_allclose(price,part[["PriceUp","PriceDn"]],atol=1e-14)
        onset = (counts[:,:2]+weight*counts[:,2:])/2048
        assert ((onset>=0)&(onset<=price+1e-14)).all()
        base_side = np.sign(price[:,0]-price[:,1]).astype(int)
        side = np.sign(onset[:,0]-onset[:,1]).astype(int)
        budget = len(fire(indices[cal],base_side[cal],price[cal].max(1),fold.cut))
        cut, n = calibrate(indices[cal],side[cal],onset[cal].max(1),budget)
        logs.append(dict(venue=venue,seg=seg,bank_last_end=ids.max()+12,
            cal_start=indices[cal].min(),cal_last_end=indices[cal].max()+12,
            test_start=indices[~cal].min(),budget=budget,cal_n=n,price_cut=fold.cut,cut=cut))
        rows.append(pd.DataFrame(dict(venue=venue,seg=seg,i=indices,cal=cal,
            price_side=base_side,price_score=price.max(1),price_cut=fold.cut,
            up=onset[:,0],down=onset[:,1],side=side,score=onset.max(1),cut=cut)))
    frame = pd.concat(rows,ignore_index=True)
    test = frame[~frame.cal].copy()
    # Each policy has its own clock and carries the last alert across fold boundaries.
    for label,side_col,score_col,cut_col in (("Price","price_side","price_score","price_cut"),
                                            ("Onset","side","score","cut")):
        allowed = test[(test[score_col]>=test[cut_col]) & (test[side_col]!=0)]
        issued = send(dict(zip(allowed.i,allowed[side_col])), "Price")
        test[label] = test.i.map(issued).fillna(0).astype(int)
    test["Retimed"] = np.where((test.Onset!=0)&(test.price_side!=0),test.price_side,test.Onset)
    test["t"] = bars[test.i,0].astype("int64")+STEP
    return logs,frame,test


def main(dest):
    if not __debug__ or dest.exists():
        raise RuntimeError("Use assertions and a new output directory")
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)
    scores = pd.read_csv(checked("ref/scores.csv"),float_precision="round_trip")
    banks = pd.read_csv(checked("ref/banks.csv"))
    folds = pd.read_csv(checked("ref/folds.csv"),float_precision="round_trip")
    folds = folds[folds.method=="Price"].set_index(["k","seg"])
    original = pd.read_csv(checked("ref/alerts.csv"))
    logs,frames,tests = [],[],[]
    dest.parent.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        temp = Path(folder).resolve()
        build(temp)
        for k,filename in (("bn","binance.bin"),("okx","okx.bin")):
            checked(filename)
            with chdir(ROOT):
                bars = load(k)
            meta,frame,test = process(k,bars,folds,banks,scores,temp)
            sent = test[test.Price!=0]
            ref = original[(original.k==k)&(original.method=="Price")]
            np.testing.assert_array_equal(sent[["i","t","Price"]],ref[["i","t","s"]])
            logs.extend(meta)
            frames.append(frame)
            tests.append(test)
    dest.mkdir()
    pd.DataFrame(logs).to_csv(dest/"calibration.csv",index=False)
    pd.concat(frames).to_csv(dest/"scores.csv.gz",index=False,compression=dict(method="gzip",mtime=0))
    all_test = pd.concat(tests)
    for label in ("Onset","Retimed"):
        alerts = all_test.loc[all_test[label]!=0,["venue","t",label]].rename(columns={label:"s"})
        path = dest/(label+".csv")
        alerts.to_csv(path,index=False)
        print(label,flush=True)
        compare(path,dest/label)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    main(parser.parse_args().output.resolve())
