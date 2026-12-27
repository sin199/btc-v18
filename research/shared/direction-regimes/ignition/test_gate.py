import unittest
import numpy as np
import pandas as pd
from .gate import features,targets,rank,cooldown,screen,COLS,START,MIN,DAY


def series(n=200):
    return np.tile(np.array([100000,100000,100000,100000,100,50]),(n,1))


class DirectionFree(unittest.TestCase):
    def test_history_only(self):
        i=95
        t=np.array([START+i*MIN])
        k=series()
        k[i-60,1]=100500
        k[i,4:]=[200,125]
        x,a,v=features(k[:i+1],t)
        self.assertTrue(a[0])
        self.assertEqual(v[0],500000)
        np.testing.assert_allclose(x[0,:7],[np.log1p(50),0,0,np.log(2),np.log(3),0,.25])
        k[i+1:,:]=0
        k[i-61,4:]=0
        np.testing.assert_array_equal(x,features(k,t)[0])
        k[i-60,4:]=0
        self.assertFalse(features(k,t)[1][0])

    def test_entry_clock_boundary(self):
        k=series()
        i=60
        row=pd.DataFrame([dict(t=START+i*MIN,J3=1,E3=1,J6=1,E6=1)])
        k[i+11,1]=100200
        k[i+33,0]=k[i+36,0]=100100
        self.assertEqual(tuple(int(q[0]) for q in targets(k,row)),(1,1))
        k[i+10,1]=100200
        self.assertEqual(tuple(int(q[0]) for q in targets(k,row)),(0,1))
        k[i+10,1]=100000
        k[i+5,2]=99800
        self.assertEqual(tuple(int(q[0]) for q in targets(k,row)),(0,1))
        k[i+5,2]=100000
        self.assertEqual(tuple(int(q[0]) for q in targets(k,row.assign(J3=-1,E3=-1))),(0,1))
        self.assertEqual(tuple(int(q[0]) for q in targets(k,row.assign(J3=0))),(0,0))

    def test_only_current_and_past(self):
        t=START+np.array([0,*range(100,121),400])*DAY
        active=np.ones(len(t),bool)
        v=np.arange(len(t))
        v[21]=9
        self.assertEqual(rank(t,active,v,21),(21,10,0))
        v[0]=12345
        self.assertEqual(rank(t,active,v,21),(21,9,0))
        active[0]=False
        v[21]=10
        self.assertEqual(rank(t,active,v,21),(20,10,1))
        self.assertEqual(rank(t,active,v,22),(0,0,1))
        active[22]=False
        self.assertEqual(rank(t,active,v,22),(0,0,0))

    def test_interleaved(self):
        t=np.array([0,20,45,60,65,120])*MIN
        self.assertEqual(cooldown(t,[1,0,1,1,1,1]),
                         ['send','reject','cooldown','send','cooldown','send'])

    def test_change_input_sign_does_not_change_release(self):
        n=26
        t=START+np.arange(n)*DAY
        z=pd.DataFrame(dict(block=np.ones(n,int),t=t,panel='H',O=1))
        k=len(COLS)
        fits={1:dict(mu=np.zeros(k),sd=np.ones(k),W=np.ones(k+1),A=-np.ones(k+1))}
        args=(np.arange(k*n).reshape(n,k),np.ones(n,bool),np.arange(n),fits)
        a=screen(z,*args)
        b=screen(z.assign(O=-1),*args)
        pd.testing.assert_frame_equal(a.drop(columns='O'),b.drop(columns='O'))
        self.assertEqual(a.B_pass.to_list(),[1]*20+[1,0,1,0,1,0])
        self.assertEqual(a.A_pass.to_list(),[1]*20+[0]*6)
