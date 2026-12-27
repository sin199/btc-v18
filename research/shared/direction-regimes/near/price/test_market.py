"""Synthetic boundary tests. No market data is manufactured for the reported scores."""
import unittest
import numpy as np
import pandas as pd
from near.price.inputs import TEST,FIRST,MIN,DAY,START,training,make
from near.price.predict import decide
from near.price.outcomes import compare_minutes
from spot.prints.quote import next_price


def quiet_data(n):
    return np.tile([100000,100001,99999,100000,100,50,2],(n,1))


class Timing(unittest.TestCase):
    def test_exact_20bp_and_only_second_minute(self):
        k=quiet_data(22)
        t=np.array([START+16*MIN])
        a=make(k,t)
        k[17]=[100000,100200,100000,100150,100,90,2]
        b=make(k,t)
        for name in ('move15','flow15','move1','flow1','quiet','before','prior_close'):
            self.assertEqual(a.at[0,name],b.at[0,name])
        self.assertEqual((a.at[0,'untouched'],b.at[0,'untouched']),(1,0))
        k[17,4:6]=0
        c=make(k,t)
        self.assertEqual((c.at[0,'before'],c.at[0,'later']),(1,0))

    def test_label_end_plus_gap(self):
        a=TEST-DAY-37*MIN
        t=np.array([FIRST-15*MIN,FIRST,a,a+MIN])
        k=quiet_data((TEST-START)//MIN)
        result=training(make(k,t),k,TEST)
        self.assertEqual(result.t.tolist(),[FIRST,a])
        k[(a-START)//MIN+36,4]=0
        self.assertEqual(training(make(k,t),k,TEST).t.tolist(),[FIRST])

    def test_rejection_does_not_use_other_cooldown(self):
        f=pd.DataFrame(dict(t=TEST+np.arange(7)*15*MIN,hist=400,le_count=[391,392,392,392,392,392,392],
                            P=10,J=[10,-10,10,10,10,10,0],before=1,later=1,quiet=1,untouched=1))
        r=decide(f)
        self.assertEqual(r.P_act.tolist(),[0,1,-1,-1,-1,1,-1])
        self.assertEqual(r.Q_act.tolist(),[0,0,1,-1,-1,-1,0])
        self.assertEqual(r.renew.tolist(),[1,-1,1,1,1,1,1])

    def test_tick_at_ten_seconds_is_not_available(self):
        x=np.zeros((2,60,14),dtype=np.int64)
        x[0,9,0:2]=[9999,425]
        x[1,10,0:2]=[10000,471]
        _,price,_=next_price(x,0,0)
        self.assertEqual(price.tolist(),[425,0])

    def test_missing_minute_retained(self):
        k=quiet_data(38)
        f=pd.DataFrame(dict(t=[START+MIN],prior_close=[100000]))
        x=np.zeros((1,2220,14),dtype=np.int64)
        x[0,::60,1:8]=[100000,100001,99999,100000,50,50,2]
        x[0,60]=0
        audit,diff=compare_minutes(f,x,k)
        self.assertEqual(audit.input_unmatched.tolist(),[1])
        self.assertEqual(diff.offset.tolist(),[1])
        self.assertEqual(diff.at[0,'at'],START+2*MIN)
