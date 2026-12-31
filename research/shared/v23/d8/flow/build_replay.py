"""Write a self-contained, retrospective signal viewer from immutable F8 evidence."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent


def payload():
    scores = pd.read_csv(HERE/'results'/'summary.csv')
    votes = pd.read_csv(HERE/'votes.csv.gz').query("period=='recent'")
    ledger = pd.read_csv(HERE/'results'/'recent.csv.gz')
    data = {}
    for v in ('okx','bn'):
        tape = pd.read_csv(HERE/'inputs'/f'{v}.csv.gz')
        px = tape.close.to_numpy()
        np.testing.assert_array_equal(tape.t.diff().iloc[1:],300000)
        group = votes[votes.venue==v].sort_values(['t','h'])
        assert len(group)==4169*3
        ix = np.arange(288,len(px)-13)
        np.testing.assert_array_equal(group.t,np.repeat(tape.t.to_numpy()[ix],3))
        np.testing.assert_array_equal(group.h,np.tile([30,45,60],len(ix)))
        for d in (0,5):
            ref = ledger[(ledger.venue==v)&(ledger.delay==d)].sort_values(['t','h'])
            np.testing.assert_array_equal(ref[['t','h','g2','f8']],group[['t','h','g2','f8']])
            np.testing.assert_array_equal(ref.entry,np.repeat(px[ix+d//5],3))
            end = px[ix[:,None]+d//5+np.array([6,9,12])]
            np.testing.assert_array_equal(ref.exit_px,end.ravel())
        cases = group[['g2','f8','strong','flow_ok']].to_numpy().reshape(-1,3,4)
        table = scores[(scores.venue==v)&(scores.model=='f8')]
        data[v]=dict(t=int(tape.t.iloc[0]), prices=px.tolist(),cases=cases.tolist(),
                     stats=table[['period','h','delay','n','hits','net_hits','net14']].values.tolist())
    return json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':'))


if __name__=='__main__':
    template = (HERE/'replay.template.html').read_text()
    assert template.count('/*DATA*/')==1
    Path(sys.argv[1]).write_text(template.replace('/*DATA*/',payload()))
