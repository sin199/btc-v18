"""Verify all contribution identities against serialized weights, term by term."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from premium.files import check,dump
from .source import ROOT,verify


def audit(dest):
    verify("LOCK","DRIFT","DRIFT_PLAN")
    obj=json.loads((ROOT/"locked/fits.json").read_text())
    feat=pd.read_csv(ROOT/"locked/features.csv.gz").query("version=='X'").set_index("t")
    votes=pd.read_csv(ROOT/"locked/votes.csv.gz")
    grouped=pd.read_csv(ROOT/"drift/blocks.csv").set_index(["panel","block","side"])
    pieces=pd.read_csv(ROOT/"drift/decomposition.csv.gz").set_index("t")
    hist=pd.read_csv(ROOT/"locked/training.csv.gz").query("used==1")
    checks=0
    for w in obj["fits"]:
        key=w["panel"],w["block"],w["side"]
        s=key[2]
        f=grouped.loc[key]
        tr=hist[(hist.panel==key[0])&(hist.block==key[1])&(hist.O==s)]
        g=votes[(votes.panel==key[0])&(votes.block==key[1])&(votes.O==s)]
        np.testing.assert_allclose([tr.strength.median(),abs(g.orig).median()*1e-8,w["upper"][0],
                                    w["X"][0][1]-w["X"][1][1]],
                                   [f.train_median,f.test_median,f.upper,f.strength_slope],atol=1e-12)
        check(len(tr)==f.train and len(g)==f.n and (abs(g.orig)*1e-8>f.upper+1e-13).sum()==f.above
              and tr.support.sum()==f.support and tr.oppose.sum()==f.oppose,"population")
        g=g[g.X_used==1]
        hits=[(g.X!=s),(g.C!=s),(g.M!=s),(g.M!=g.X),(g.M!=s)&(g.C!=s)&(g.X!=s),
              (g.M==s)&(g.C==s)&(g.X!=s)]
        check([int(x.sum()) for x in hits]==[f.flips,f.C_flip,f.M_flip,f.net_change,f.all_flip,f.X_only],
              "flip counts")
        names=["intercept","strength","latest","aligned","interest","position"]
        expected=[]
        for row in g.itertuples():
            values=feat.loc[row.t,obj["fields"]["X"]].values.astype(float)
            terms=[]
            for direction in w["X"]:
                z=[direction[0]]
                for i,a in enumerate(values):
                    entry=min(max(a,w["lower"][i]),w["upper"][i])
                    z.append(direction[i+1]*(entry-w["mean"][i])/w["scale"][i])
                terms.append(z)
            u=np.subtract(*terms)
            parts=[u[0],u[1],sum(u[2:6]),sum(u[6:8]),sum(u[8:11]),sum(u[11:14])]
            rec=pieces.loc[row.t]
            np.testing.assert_allclose(parts,rec[names].values.astype(float),atol=1e-11)
            check(round(sum(u)*1e8)==row.X_margin==rec.X_margin and (row.X!=s)==rec.flip,"margin")
            for i,name in [(1,"still_strength"),(5,"still_position")]:
                keep=bool(row.X!=s and round(sum(parts[:i]+parts[i+1:])*1e8)<0)
                check(keep==rec[name], "counterfactual term")
            expected.append(parts)
            checks+=1
        np.testing.assert_allclose(np.mean(expected,axis=0),f[names].values.astype(float),atol=1e-11)
        check(len(g)==f.used and pieces.loc[g.t,"still_strength"].sum()==f.still_strength and
              pieces.loc[g.t,"still_position"].sum()==f.still_position, "conditional counts")
    check(checks==len(pieces)==votes.X_used.sum(),"membership")
    dump(dict(folds=len(grouped), decompositions=checks, unconditional=len(votes)-checks,
              restored_terms=checks*2),dest)


if __name__=="__main__":
    audit(Path(sys.argv[1]))
