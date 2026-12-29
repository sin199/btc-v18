"""Read-only RG21 reproduction. Run with -S for the standard-library entry point."""
from bisect import bisect_right
from collections import Counter
from contextlib import redirect_stdout
import csv
from decimal import Decimal
import gzip
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HOME = Path(__file__).resolve().parent
REFERENCE = HOME.parent/"onset_clock"
ANCHORS = {"paired_impact":"0960f43611c8e3fe7e14c6d44293a67cffb2de9dd5318219c153d0c6ba3f7c45",
           "onset_clock":"f3256b5ea68750bb0528e70ba5a1e56c72245aeeec23ca1cd146ed8211532076"}


def require(fact,message):
    if not fact:
        raise ValueError(message)


def manifest(index):
    base = index.parent
    used = set()
    for line in index.read_text().splitlines():
        expected,name = line.split()
        file = base/name
        require(name not in used and base in file.resolve().parents and
                sha256(file.read_bytes()).hexdigest()==expected,name)
        used.add(name)
    require(used,index)
    return used


def verify_files():
    included = manifest(HOME/"REVIEW.sha256")
    indices = sorted(p for p in HOME.glob("*.sha256") if p.name!="REVIEW.sha256")
    nested = set()
    for file in indices:
        nested.update(manifest(file))
    require(nested<=included,"unbound file")
    # The final two documents and the SHA lists are covered by REVIEW itself.
    require(included-nested=={f.name for f in indices}|{"README.md","REPLAY.md"},
            "missing or unbound stage")
    for name,h in ANCHORS.items():
        path = HOME.parent/name/"REVIEW.sha256"
        require(sha256(path.read_bytes()).hexdigest()==h,"unrecognized predecessor")
        manifest(path)
    print("RG21 files",len(included),"stage manifests",len(indices),"predecessors",len(ANCHORS))


def read(file):
    with (gzip.open(file,"rt") if file.suffix==".gz" else file.open()) as f:
        yield from csv.DictReader(f)


def primary():
    # Use only locked calls, direction-independent quotes and published funding history.
    history = list(read(REFERENCE/"settlements.csv"))
    events = [int(x["event_ms"]) for x in history]
    charges = [Decimal(x["rate"])*Decimal(x["mark"])*100 for x in history]
    calls = {int(x["t"]):(x["window"],int(x["W"])) for x in read(HOME/"locked/calls.csv")
             if x["clock"]=="15:50"}
    expected = {(t,k) for t in calls for k in (180,360)}
    totals = {}
    for quote in read(HOME/"market/quotes.csv.gz"):
        t,k = int(quote["t"]),int(quote["lag"])
        if t not in calls or k not in (180,360):
            continue
        expected.remove((t,k))
        w,d = calls[t]
        require(d in (1,-1),"primary abstention")
        x,y,a,b = (int(quote[col]) for col in ("entry","end","entry_ms","end_ms"))
        pre,h,sign = (int(quote[col]) for col in ("pre_sec","hit_sec","first_side"))
        record = dict(sent=1,first_correct=int(sign==d),first_opposite=int(sign==-d),
                      no_touch=int(h<0 and x>0),decisive=int(sign!=0 and x>0),
                      lead=int(pre<0 and 300<=h<1800 and sign==d),
                      right=int(x>0 and y>0 and (y-x)*d>0),priced=int(bool(x and y)))
        if x and y:
            cost = sum(charges[bisect_right(events,a):bisect_right(events,b)],Decimal(0))
            gain = Decimal(d)*(Decimal(y-x)-cost)
            record["net_bp"] = (gain*10000-7*(x+y))/x
            record["stress_bp"] = (gain*10000-15*(x+y))/x
        for side in ("all","long" if d>0 else "short"):
            totals.setdefault((w,k,side),Counter()).update(record)
    require(not expected and len(totals)==12,"coverage")
    for k in (180,360):
        a = totals["primary",k,"all"]
        print(f"15:50 NY | {k-60}s | n={a['sent']} end={a['right']} "
              f"first={a['first_correct']} lead={a['lead']} net={a['net_bp']/a['priced']:.4f} bp")
    for row in read(HOME/"results/summary.csv"):
        key = row["window"],int(row["lag"]),row["group"]
        if row["method"]!="W" or row["clock"]!="15:50" or key not in totals:
            continue
        a = totals.pop(key)
        for field,v in a.items():
            if field.endswith("_bp"):
                require(abs(Decimal(row[field])-v/a["priced"])<Decimal("0.00000001"),(key,field))
            else:
                require(v==int(row[field]),(key,field))
    require(not totals,"missing summary rows")
    print("Direction and Decimal cost check passed")


def compare(a,b):
    if a.is_dir():
        require({p.name for p in a.iterdir()}=={p.name for p in b.iterdir()},a.name)
        for path in a.iterdir():
            compare(path,b/path.name)
    elif a.read_bytes()!=b.read_bytes():
        if ".csv" in a.name:
            import pandas as pd
            pd.testing.assert_frame_equal(pd.read_csv(a),pd.read_csv(b),rtol=1e-10,atol=1e-10)
        else:
            raise ValueError(a.name)


def reproduce(tmp):
    from . import (training,coverage,measure,comparison,limits,audit_limits,audit_ledger,
                   audit_comparison,transfer,discrimination,audit_discrimination,mechanism,joint)
    import pandas as pd
    def task(call,source,*args):
        output = tmp/source
        with redirect_stdout(StringIO()):
            call(*args,output)
        compare(HOME/source,output)
        print("Verified",source,flush=True)
    market = HOME/"market"
    task(training.verify_replay,"retrained.json",HOME/"targets.csv.gz")
    task(coverage.run,"coverage")
    task(measure.run,"results",market)
    task(comparison.run,"comparison.csv",tmp/"results")
    task(limits.run,"limits.csv",market)
    task(joint.run,"joint.csv",market)
    task(audit_limits.audit,"limit-check.json",market,tmp/"limits.csv")
    task(audit_ledger.run,"ledger-check.json",market,tmp/"results")
    task(audit_comparison.run,"comparison-check.json",tmp/"results",tmp/"comparison.csv")
    task(transfer.current,"observed",market)
    task(discrimination.run,"discrimination",market)
    task(audit_discrimination.audit,"discrimination-check.json",market,tmp/"discrimination")
    table = pd.read_csv(HOME/"mechanism/dates.csv.gz")
    pd.testing.assert_frame_equal(pd.read_csv(HOME/"mechanism/effects.csv"),mechanism.contrasts(table),
                                  atol=1e-9,rtol=1e-10)
    print("Verified clock contrasts")
    from .history import grade as prior_grade, audit_grade as prior_audit
    (tmp/"history").mkdir()
    task(prior_grade.run,"history/results",HOME/"history/market")
    task(prior_audit.run,"history/results-check.json",HOME/"history/market",tmp/"history/results")


def main():
    require(sys.argv[1:] in ([],["full"],["book"]),"optional argument: full or book")
    verify_files()
    primary()
    if sys.argv[1:]==["full"]:
        with TemporaryDirectory(prefix="ny21-") as folder:
            reproduce(Path(folder))
    if sys.argv[1:]==["book"]:
        from . import book
        r = book.verify_workbook(HOME/"RG21.xlsx",book.tables(HOME))
        require(r==json.loads((HOME/"book-check.json").read_text()),"workbook mismatch")
        print("Workbook cells verified",r["checked_cells"])


if __name__=="__main__":
    main()
