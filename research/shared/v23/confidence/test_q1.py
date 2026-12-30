"""Direct path labels and browser parity against real, closed historical candles."""
import argparse
import subprocess
from pathlib import Path
import json
from opportunity import (np,pd,HERE,D,STEP,base,features,oriented,apply,labels,H)
from outcome import simulate
from c1_model import structure
from walk import data_for


def test_labels(v):
    rng=np.random.default_rng(2301)
    b=base(v).iloc[:D*50].copy()
    x=features(b).iloc[D:]
    cols=list(x)
    np.testing.assert_array_equal(oriented(oriented(x.values,cols,-1),cols,-1),x)
    y=labels(b)
    stops=structure(b)
    data=b[['open','high','low','close']].values
    close=b.close.to_numpy()
    for j in rng.choice(np.arange(D,len(b)-H),1000,replace=False):
        for s in (1,-1):
            z=simulate(s,close[j],stops[s][j],data[j+1:j+13])
            expected=z['status']=='filled' and z['net']>0 and (close[j+6]-close[j])*s>0
            assert y[s][j]==expected
    print('Q1 label replay',v,2000,flush=True)


def compare(folder,v):
    b,_=data_for('recent',v)
    q=pd.read_csv(folder/f'{v}-recent.csv.gz',float_precision='round_trip')
    m=json.loads((HERE/'q1weights'/(v+'.json')).read_bytes())
    z=apply(b,q,m)
    z['idx']=q.idx
    z['shown']=q.g2_30
    payload=dict(venue=v,rows=z.to_dict(orient='records'),
        bars=b[['t','open','high','low','close','volume']].values.tolist())
    subprocess.run(['node',str(HERE/'test_q1.mjs')],check=True,text=True,
                   input=json.dumps(payload,allow_nan=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    parser.add_argument('venue',choices=('okx','bn'))
    a=parser.parse_args()
    test_labels(a.venue)
    compare(a.folder,a.venue)
