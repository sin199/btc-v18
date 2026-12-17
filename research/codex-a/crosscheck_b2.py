"""Post-hoc alignment with Codex B's second submission. Reads a pinned Git object only."""
import io
import subprocess
from modules import HERE, features, ev, D
from score import pairing, ledger, events
import pandas as pd
import numpy as np
import sys

SHA = "aab9cf1dbda1292f8f6d646b75af01750e328712"


def peer(name):
    blob = f"{SHA}:research/codex-b/versions/results/{name}.csv.gz"
    data = subprocess.check_output(["git","show",blob],cwd=HERE)
    return pd.read_csv(io.BytesIO(data),compression="gzip")


def align():
    remote=peer("alerts")
    other_events=peer("events")
    local=pd.read_csv(HERE/"results/alerts.csv")
    tape=pd.read_csv(HERE/"results/decisions.csv.gz")
    table=[]
    for venue in ("bn","okx"):
        t=tape[tape.venue==venue]
        bars=features.load(venue)
        universe=events(bars)
        common=universe[(universe.e-275*D)%(30*D)>=12]
        assert np.array_equal(universe.e,common.e)
        b=remote[remote.venue==venue]
        a=local[local.venue==venue]
        for method in ("V15","V17.1","V18","Neutral","Combined","P","A"):
            if method in ("P","A"):
                raw=a[a.method==method][["i","side"]].rename(columns={"side":"s"})
            else:
                raw=b[b.method==method][["i","s"]]
                remote_e=other_events[(other_events.venue==venue)&(other_events.method==method)]
                np.testing.assert_array_equal(remote_e.e,common.e)
            g=raw[raw.i.isin(t.i)]
            if method in ("V15","V17.1"):
                ours=a[a.method==method.split(".")[0]]
                np.testing.assert_array_equal(g.i,ours.i)
                np.testing.assert_array_equal(g.s,ours.side)
            ref=ledger(bars,g.i,g.s)
            matched=pairing(bars,common,ref)
            if method in ("V15","V17.1"):
                np.testing.assert_array_equal(ours.hit,ref.hit)
            if method in ("V18","Neutral"):
                upstream=pd.read_csv(HERE.parent/"ref/alerts.csv")
                src=upstream[(upstream.k==venue)&(upstream.method==("R15" if method=="V18" else "Neutral"))]
                np.testing.assert_array_equal(raw.i,src.i)
                np.testing.assert_array_equal(raw.s,src.s)
            _,_,_,net=ev.fills(bars,g.i.to_numpy(int),g.s.to_numpy(int),5,5,2)
            table.append(dict(venue=venue,method=method,before=len(raw),removed=len(raw)-len(g),
                alerts=len(g),hits=int(matched.hit.sum()),events=len(matched),unmatched=len(g)-int(ref.hit.sum()),
                correct=int(ref.right.sum()),net_bp=net.mean()))
    return pd.DataFrame(table)


if __name__=="__main__":
    frame=align()
    print(frame.round(3).to_string(index=False))
    frame.to_csv(sys.argv[1],index=False,lineterminator="\n",float_format="%.12g")
