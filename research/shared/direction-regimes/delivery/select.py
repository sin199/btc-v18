"""Filtration on locked predictions only. No input to this module contains a test outcome."""
from fractions import Fraction
from pathlib import Path
import sys
import pandas as pd
from inputs import DAY

ROOT = Path(__file__).resolve().parents[1]


def alignment(record, key):
    value = int(record[key])
    size = int(record[key+'_n'])
    ge = int(record[key+'_ge'])
    assert 0<=ge<=size
    if value==0 or size==0:
        return Fraction(0)
    return Fraction((1 if value*record['D']>0 else -1)*(size-ge),size)


def decide(ledger):
    history = []
    rows = []
    last = 0
    for data in ledger:
        now = int(data['t'])
        assert now>last and data['D']!=0
        last = now
        scores = [alignment(data,k) for k in ['D','B0','G','Y']]
        joint,single = min(scores),scores[0]
        history = [row for row in history if row[0]>=now-120*DAY]
        n = len(history)
        a = sum(item[1]<=joint for item in history)
        b = sum(item[2]<=single for item in history)
        agrees = all(data[k]*data['D']>0 for k in ['G','B0','Y'])
        rows.append(dict(t=now,direction=1 if data['D']>0 else -1,
                    joint_num=joint.numerator,joint_den=joint.denominator,
                    own_num=single.numerator,own_den=single.denominator,n=n,at_most=a,own_at_most=b,
                    screen=int(n<40 or a*5>n),single=int(n<40 or b*5>n),unanimous=int(agrees)))
        history.append((now,joint,single))
    return pd.DataFrame(rows)


def source():
    base = pd.read_csv(ROOT/'depth/locked/calls.csv.gz')
    old = pd.read_csv(ROOT/'locked/calls.csv.gz',usecols=['t','G','G_n','G_ge','G_act'])
    inputs = base[(base.G_act==1)&(base.available==1)].merge(
             old,on=['t','G','G_act'],how='left',validate='one_to_one')
    assert len(inputs)==927 and not inputs.isna().any().any()
    return inputs.to_dict('records')


if __name__=='__main__':
    assert __debug__
    table = decide(source())
    print(table[['screen','single','unanimous']].sum())
    table.to_csv(sys.argv[1],index=False,mode='x')
