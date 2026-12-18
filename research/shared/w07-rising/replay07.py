"""Replay a rising-score rule and a calibrated lower cutoff on W06 readiness."""
import argparse
from collections import defaultdict
import os
from pathlib import Path
import subprocess
import sys

for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[variable] = "1"
HERE = Path(__file__).resolve().parent
W06 = HERE.parent / "w06-regimes"
sys.path.insert(0, str(W06))
from inputs06 import (checks, bars, old, read_csv, np, pd, D, prior, ind,
                      measure, log_method, divide)
from market import W03, neutral, reference
from baseline import fire

METHODS = ("Neutral", "Rising", "LowerCut")


def rising(z):
    return ((z.i.diff() == 1) & (z.i.diff().shift() == 1)
            & (z.choice != 0) & z.choice.eq(z.choice.shift())
            & z.choice.eq(z.choice.shift(2))
            & z.score.gt(z.score.shift()) & z.score.shift().gt(z.score.shift(2))
            & z.score.ge(.75*z.cut) & z.score.lt(z.cut))


def grid(k, phase, archive, frozen, table):
    ref = neutral(k, archive, phase)
    last = {method: -100 for method in METHODS}
    parts = []
    for seg, fold in ref.groupby("seg"):
        train, test = fold[fold.cal], fold[~fold.cal].copy()
        assert train.i.max()+12 < seg*D <= test.i.min()
        target = int(rising(train).sum())
        original = train.cut.iloc[0]
        below = train.loc[(train.choice!=0)&(train.score<original),"score"]
        threshold = float(below.nlargest(target).min()) if target else original
        actual = (below>=threshold).sum()
        assert actual>=target and threshold<=original
        table["calibration"].append(dict(venue=k,phase=phase,seg=seg,cal=len(train),
            last_cal=train.i.max(),first_test=test.i.min(),original=original,lower=threshold,
            rising_extra=target,lower_extra=actual))
        test["rising_extra"] = rising(test)
        test["lower"] = threshold
        pass_original = (test.score>=test.cut)&(test.choice!=0)
        raw = {"Neutral":pass_original, "Rising":pass_original|test.rising_extra,
               "LowerCut":(test.score>=threshold)&(test.choice!=0)}
        for method, mask in raw.items():
            sent, last[method] = fire(test.i.to_numpy(),test.choice.to_numpy(),mask.to_numpy(),
                                      np.ones(len(test),bool),last[method])
            if method == "Neutral":
                np.testing.assert_array_equal(sent,test.Neutral)
            test[method] = sent
            test[method+"_eligible"] = mask
        parts.append(test)
    frame = pd.concat(parts).set_index("i",drop=False)
    frame.index.name = None
    # Confirm exact input grid and decisions against the independent frozen W06 replay.
    names = ["i","seg","score","cut","choice","Neutral"]
    np.testing.assert_array_equal(frame[names],frozen[names])
    frame[["high","trending"]] = frozen[["high","trending"]].to_numpy()
    table["decisions"].append(frame.drop(columns="cal").assign(venue=k,phase=phase))
    return frame


def changes(table, key, g, result, why):
    a,e = result["Neutral"]
    by_i = g.set_index("i")
    for method in METHODS[1:]:
        x,y = result[method]
        z = e.merge(y,on=["e","d","first"],suffixes=("_ref",""),validate="one_to_one")
        assert len(z)==len(e)==len(y)
        new, displaced = x[~x.i.isin(a.i)],a[~a.i.isin(x.i)]
        extra = new[new.i.map(by_i.score)<new.i.map(by_i.cut)]
        new_early = ~z.early_ref & z.early
        lost_early = z.early_ref & ~z.early
        table["changes"].append(dict(**key,method=method,
            added_alerts=len(new),displaced_alerts=len(displaced),displaced_hits=displaced.hit.sum(),
            new_below=len(extra),new_below_hits=extra.hit.sum(),new_below_early=extra.early.sum(),
            new_hits=(~z.hit_ref&z.hit).sum(),lost_hits=(z.hit_ref&~z.hit).sum(),
            added_early=new_early.sum(),lost_early=lost_early.sum(),
            net_unmatched=(~x.hit).sum()-(~a.hit).sum()))
        table["event_changes"].append(z[["e","d","first","i_ref","i","hit_ref","hit","early_ref","early"]]
            .assign(base_reason=z.e.map(why),method=method,**key))


def early_f1(result):
    a,e = result
    return divide(2*e.early.sum(),len(a)+len(e))


def compare(table, k, periods):
    rng = np.random.default_rng(190707)
    draw = ((rng.integers(90,size=(10000,13,1))+np.arange(7))%90).reshape(10000,-1)[:,:90]

    def rate(a,e):
        def days(x):
            return np.bincount(x//D-275,minlength=90)[draw].sum(1)
        denom = days(a.i)+days(e.e)
        return 2*days(e.loc[e.early,"e"])/np.where(denom,denom,np.nan)

    earlier, main = periods["earlier"],periods["main"]
    a,e = main["Rising"]
    old_a,old_e = main["Neutral"]
    for comparator in ("Neutral","LowerCut"):
        x,y = main[comparator]
        diffs = rate(a,e)-rate(x,y)
        lo,hi = np.nanquantile(diffs,[.0125,.9875])
        n = np.isfinite(diffs).sum()
        prev = early_f1(earlier["Rising"])-early_f1(earlier[comparator])
        coverage = e.hit.sum()>=old_e.hit.sum() and e.early.sum()>=old_e.early.sum()
        false_rate = (~a.hit).mean()<=(~old_a.hit).mean()
        table["tests"].append(dict(venue=k,comparator=comparator,
            delta=early_f1(main["Rising"])-early_f1(main[comparator]),lo=lo,hi=hi,valid=n,
            earlier_delta=prev,better=n>=9900 and lo>0 and prev>0,coverage=coverage,
            false_rate=false_rate,alert_gate=n>=9900 and lo>0 and prev>0 and coverage and false_rate,
            net_positive=a.net_bp.mean()>0))


def run(out):
    checks()
    subprocess.run(["sha256sum","--quiet","-c","TIMING.sha256"],cwd=W06,check=True)
    subprocess.run(["sha256sum","--quiet","-c","INPUTS.sha256"],cwd=HERE,check=True)
    paths = read_csv(W03/"results/paths.csv.gz")
    frozen = read_csv(W06/"timing/decisions.csv.gz")
    reasons = read_csv(W06/"timing/why.csv").query("method=='Neutral' and minutes==10")
    base = read_csv(W06/"timing/events.csv.gz").query("method=='Neutral'")
    table = defaultdict(list)
    for k in ("bn","okx"):
        archive, b = reference(k,paths), bars(k)
        truth = dict(ind.events(b))
        cash,gap = prior.funding(k,len(b))
        reports = {}
        for phase,(first,end,days) in prior.PERIODS.items():
            if phase=="extra":
                first = 365
            key = dict(venue=k,phase=phase)
            g = grid(k,phase,archive,frozen.query("venue==@k and phase==@phase"),table)
            boundary = first*D+12
            universe = [r for r in old.targets(b[:,4],b[:,1],end*D) if r[0]>=boundary]
            raw = {j:x for j,x in truth.items() if boundary<=j<end*D}
            reports[phase] = ledgers = {}
            for method in METHODS:
                a,e = measure(b,g,method,universe,cash)
                a.loc[gap[a.i+13]>gap[a.i+2],"funded_bp"] = np.nan
                ind.reconcile(g,a,e,raw,method)
                if method=="Neutral":
                    cols = ["e","d","first","hit","early","i"]
                    np.testing.assert_array_equal(e[cols].fillna(-1),base.query(
                        "venue==@k and phase==@phase")[cols].fillna(-1))
                log_method(b,a,e,table,dict(**key,method=method),days)
                for row in table["summary"][-3:]:
                    row["early_f1"] = divide(2*row["early"],row["events"]+row["n"])
                ledgers[method] = a,e
            why = reasons.query("venue==@k and phase==@phase").set_index("e").reason
            assert set(why.index) == set(ledgers["Neutral"][1].e)
            changes(table,key,g,ledgers,why)
        compare(table,k,reports)
    out.mkdir(parents=True,exist_ok=False)
    for name,records in table.items():
        frame = pd.concat(records,ignore_index=True) if isinstance(records[0],pd.DataFrame) else pd.DataFrame(records)
        zipped = name in ("decisions","alerts","events")
        file = name+(".csv.gz" if zipped else ".csv")
        frame.to_csv(out/file,index=False,compression={"method":"gzip","mtime":0} if zipped else None)
    print(pd.DataFrame(table["tests"]).to_string(index=False))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    run(p.parse_args().output)
