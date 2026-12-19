"""Replay each R9 decision with the live feed's 999 candles and 199 settlements."""
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"v21-consensus"))
from market6 import PERIODS, SLOT, venue_data
from regime import classify

# Feed the public module at both possible 4h boundaries. Model input series are
# sliced in Node so that each archive crosses the process boundary only once.
RUN = """
import {readFileSync} from 'node:fs'
import {evaluate} from './public/model.mjs'
const {start,end,data} = JSON.parse(readFileSync(0,'utf8'))
const bar = 14400000
const output = []
for (let now = start; now < end; now += bar) {
  const feed = {asOf: now}
  for (const [key,{bars,rates}] of Object.entries(data)) {
    const i = (now-bars[0][0])/bar
    const j = Math.floor((now-rates[0][0])/(2*bar))+1
    feed[key] = {bars: bars.slice(Math.max(0,i-999),i), rates: rates.slice(Math.max(0,j-199),j)}
  }
  const {t,window,trend,fund,prior,chosen,signal,bn,by} = evaluate(feed).at(-1)
  output.push([t,window,trend,fund,prior,chosen,signal,feed.bn.bars.length,
               bn.close,by.close,bn.ema200,by.ema200,bn.adx,by.adx,bn.gap,by.gap])
}
process.stdout.write(JSON.stringify(output))
"""


def verify(period, start, end, ref):
    data = venue_data(period)
    common = max(bars.t.iat[0] for bars,_ in data.values())
    ref = ref.reset_index(drop=True).copy()
    ref["trend"] = ref.side
    ref["fund"] = np.where(ref.bn_tilt==ref.by_tilt,ref.bn_tilt,0)
    ref["signal"] = np.where(ref.chosen & (ref.prior>0) & ref.window.eq("open"),ref.side,0)
    inputs = {}
    for v,(bars,rates) in data.items():
        # Compare finite-history EMA to the original, separately seeded venue history.
        idx = (ref.t-bars.t.iat[0])//300000-1
        ref[v+"_ema200"] = classify(bars).loc[idx,"ema200"].to_numpy()
        settles = np.array([rates[t][0] for t in range(start-93*SLOT,end,SLOT)])
        w = np.lib.stride_tricks.sliding_window_view(settles,93)[:len(ref)]
        ref[v+"_gap"] = w[:,-3:].mean(axis=1)*10000-np.median(w[:,:90],axis=1)*10000
        x = bars[bars.t>=common]
        four = x.groupby(np.arange(len(x))//48).agg(
            dict(t="first",o="first",h="max",l="min",c="last",v="sum"))
        inputs[v] = dict(bars=four.to_numpy().tolist(),rates=sorted([t,r[0]] for t,r in rates.items()))
    proc = subprocess.run(["node","--input-type=module","-e",RUN],cwd=HERE,check=True,
                          input=json.dumps(dict(start=start,end=end,data=inputs)),text=True,
                          stdout=subprocess.PIPE)
    signals = ["trend","fund","prior","chosen","signal"]
    columns = ["t","window",*signals,"bars"]+[v+"_"+k for k in ("close","ema200","adx14","gap")
                                               for v in ("bn","by")]
    rows = pd.DataFrame(json.loads(proc.stdout),columns=columns)
    for offset in (0,1):
        x = rows.iloc[offset::2].reset_index(drop=True)
        for key in ("t","window","fund","bn_close","by_close"):
            np.testing.assert_array_equal(x[key],ref[key])
        for v in ("bn","by"):
            np.testing.assert_allclose(x[v+"_gap"],ref[v+"_gap"],atol=1e-12,rtol=0)
        ema_bp = np.maximum(*[abs(x[v+"_ema200"]/ref[v+"_ema200"]-1)*1e4 for v in ("bn","by")])
        adx = np.maximum(*[abs(x[v+"_adx14"]-ref[v+"_adx14"]) for v in ("bn","by")])
        for full in (False,True):
            keep = x.bars.eq(999)==full
            diff = (x.loc[keep,signals]!=ref.loc[keep,signals]).sum()
            print(period,offset*4,"hours", "999 bars" if full else "<999 bars",
                  int(keep.sum()),"decisions",int(x.signal[keep].ne(0).sum()),"signals",
                  "mismatches",diff.to_dict(),"max EMA200 bp",round(ema_bp[keep].max(),6),
                  "max ADX error",f"{adx[keep].max():.3g}")
        np.testing.assert_array_equal(x[signals],ref[signals])


if __name__=="__main__":
    grid = pd.read_csv(HERE.parent/"v21-repeat/results/grid.csv.gz",float_precision="round_trip")
    for p,(first,last) in PERIODS.items():
        verify(p,first,last,grid[(grid.period==p)&(grid["shift"]==0)])
