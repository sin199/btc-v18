"""Offline A06 backtest. New output directories only."""
from collections import defaultdict
from pathlib import Path
import argparse
from a06 import checks,source,forecasts,WINDOWS,pd
from ledger06 import score,evaluation,test


def main(out):
    checks()
    table = defaultdict(list)
    calls = []
    for k in ("bn","okx"):
        b,v,buy = source(k)
        predictions,folds = forecasts(k,b,v,buy)
        g = score(k,b,predictions)
        g["state"] = g.pressure+"_"+g.go
        g.loc[~g.ready,"state"] = "unavailable"
        calls.append(g)
        table["folds"].extend(folds)
        valid = {}
        for phase in WINDOWS:
            valid[phase] = evaluation(table,g[g.phase==phase],k,phase)
        table["tests"].append(test(k,valid["earlier"],valid["main"],g))
        print(k,len(g),"archived opportunities",flush=True)
    out.mkdir(exist_ok=False,parents=True)
    for name,rows in table.items():
        pd.DataFrame(rows).to_csv(out/(name+".csv"),index=False)
    pd.concat(calls,ignore_index=True).to_csv(out/"calls.csv",index=False)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output",required=True,type=Path)
    main(parser.parse_args().output)
