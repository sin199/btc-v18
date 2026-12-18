"""Score a candidate's frozen decisions against the Price archive. No network or state."""
import argparse
import csv
from pathlib import Path
import struct
import subprocess
from delivery import (HERE, STEP, N, checked, price_grid, windows, send, rematch,
                      ledger, summarize, paired, pd, np)


def read_candidate(path):
    rows = []
    with path.open(encoding="utf-8-sig",newline="") as f:
        for r in csv.DictReader(f):
            rows.append((r["venue"],int(r["t"]),int(r["s"])))
    sample = pd.DataFrame(rows,columns=["venue","t","s"])
    if set(sample.venue)!={"bn","okx"} or not sample.s.isin((-1,1)).all():
        raise ValueError("Expected both bn and okx with sides -1 or 1")
    if sample.duplicated(["venue","t"]).any():
        raise ValueError("Duplicate decision")
    return sample


def run(path, dest):
    if not __debug__:
        raise RuntimeError("Enable assertions")
    for filename in ("INPUTS.sha256","SHA256SUMS"):
        subprocess.run(["sha256sum","--quiet","-c",filename],cwd=HERE,check=True)
    if dest.exists():
        raise FileExistsError(dest)
    data = read_candidate(path)
    scores = pd.read_csv(checked("ref/scores.csv"),float_precision="round_trip")
    rows,tests,matched = [],[],[]
    reference = pd.read_csv(HERE/"results/summary.csv").query("policy=='Price' and delay_s==15")
    for k,name,width in (("bn","binance.bin",10),("okx","okx.bin",9)):
        bars = list(struct.iter_unpack(f"<{width}d",checked(name).read_bytes()))
        assert len(bars)==N
        grid,raw = price_grid(scores,k)
        clock = {int(bars[i][0])+STEP:i for i in grid}
        selection = data[data.venue==k].sort_values("t")
        if not selection.t.isin(clock).all():
            raise ValueError(f"{k} contains unavailable or out-of-period closes")
        decisions = {clock[row.t]:row.s for row in selection.itertuples()}
        events = list(windows(bars))
        reports = {}
        for method,sent in (("Price",send(raw,"Price")),("Candidate",decisions)):
            ev = rematch(events,sent)
            a = ledger(bars,sent,ev)
            reports[method] = a,ev
            for row in summarize(k,method,a,ev):
                if row["delay_s"]!=15:
                    continue
                if method=="Price":
                    old = reference[(reference.venue==k)&(reference.side==row["side"])].iloc[0]
                    for col in ("sent","early","hits","unmatched","net_bp","early_f1"):
                        np.testing.assert_allclose(old[col],row[col],atol=1e-10)
                rows.append(row)
            matched.append(ev.assign(venue=k,method=method,available_s=ev.lead_s-15))
        tests.append(paired(k,reports,"Candidate"))
    dest.mkdir(parents=True)
    pd.DataFrame(rows).to_csv(dest/"summary.csv",index=False)
    pd.concat(matched,ignore_index=True).to_csv(dest/"events.csv",index=False)
    pd.DataFrame(tests).to_csv(dest/"tests.csv",index=False)
    print(pd.DataFrame(tests).to_string(index=False))


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--calls",type=Path,required=True,help="CSV: venue,t,s. Unix close ms, side +/-1")
    p.add_argument("--output",type=Path,required=True)
    args = p.parse_args()
    run(args.calls,args.output)
