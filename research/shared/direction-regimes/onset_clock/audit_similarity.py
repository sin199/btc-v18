"""How many distinct directional decisions did the trigger generate? Descriptive only."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def run(file,dest):
    if sha256(file.read_bytes()).hexdigest()!=json.loads((HERE/"months.json").read_text())["hashes"]["perp.npy"]:
        raise ValueError("perpetual input")
    a = np.load(file,mmap_mode="r",allow_pickle=False)
    log = pd.read_csv(HERE/"locked/states.csv.gz")
    i = (log.t.values-1638316800000)//60000
    # Direct close comparisons, no scaled changes and no fitted weights.
    current = a[i,3]
    flow = sum(a[i-j,4]-2*a[i-j,5] for j in range(5))
    controls = {"fade15":np.sign(a[i-15,3]-current),"fade1":np.sign(a[i-1,3]-current),
                "counter5":np.sign(flow),"U":np.sign(log.score_U)}
    for key,value in controls.items():
        np.testing.assert_array_equal(log[key],value)
    sent = log.loc[(log.reason=="send")&(log.clock=="K")].set_index("t").direction.sort_index()
    table = pd.read_csv(HERE/"locked/selected.csv")
    np.testing.assert_array_equal(sent.values,table.loc[table.clock=="K"].sort_values("t").direction)
    reports = []
    for (w,m,status),g in log.groupby(["window","clock","reason"]):
        for name in controls:
            same = int(g.direction.eq(g[name]).sum())
            opp = int((g.direction*g[name]<0).sum())
            reports.append(dict(window=w,clock=m,stage=status,control=name,n=len(g),
                                same=same,opposite=opp,unclassified=len(g)-same-opp,
                                agreement=same/len(g)))
    frame = pd.DataFrame(reports)
    frame.to_csv(dest,mode="x",index=False,float_format="%.15g")
    print(frame.query('stage=="send" and clock=="K"').to_string(index=False))


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
