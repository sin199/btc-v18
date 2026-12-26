from unittest import TestCase
import pandas as pd
import numpy as np
from tape.source import TRAIN_STOP, TEST, WIDTH
from tape.windows import fill, make_inputs, labels, OFFSETS
from tape.predict import features, logistic, compute


class TestCausality(TestCase):
    def test_timeout_and_absent_archive(self):
        x=np.zeros((4,15,8),dtype='int64')
        x[:,[10,12],:2]=[10888,225]
        x[1,1,:2]=[1000,100]
        x[2,5]=-1
        x[3,11,:2]=[11500,140]
        x[3,10]=0
        np.testing.assert_array_equal(fill(x,1),[[10888,225],[1000,100],[0,0],[0,0]])

    def test_90_seconds_only(self):
        x=np.zeros((2,100,8),dtype='int64')
        x[:,59]=[59112,99,104,99,102,3,1,2]
        x[0,60]=[60005,102,102,102,102,1,2,2]
        x[0,89]=[89000,102,103,102,103,1,4,3]
        x[:,90]=[90000,4,5,1,1,8000,400,4]
        f=pd.DataFrame({'t':[0,1000],'G':[120,-20],'direction':[1,-1],'screen':[1,1]})
        with self.assertRaises(AssertionError):
            make_inputs(f,x,np.full(2,100))
        input_90=make_inputs(f,x[:,:90],np.full(2,100))
        self.assertEqual(input_90.ready.tolist(),[1,0])
        z=features(input_90)
        np.testing.assert_allclose(z.return90,[300,0])
        np.testing.assert_allclose(z.imbalance60,[.5,0])
        np.testing.assert_allclose(z.imbalance30,[-.5,0])

    def test_purge_embargo_and_incomplete_label(self):
        t=np.array([TRAIN_STOP-7000000,TRAIN_STOP-4000000,TRAIN_STOP-2140000,
                    TRAIN_STOP-2139999,TRAIN_STOP,TEST])
        f=pd.DataFrame({'t':t,'ready':1})
        data=np.zeros((len(t),WIDTH,8),dtype='int64')
        data[3:]=-2
        for d,p in zip(OFFSETS,[100,101,110,120]):
            data[:3,d,0]=t[:3]+d*1000
            data[:3,d,1]=p
        data[1,2130]=0
        data[2,2130,1]=110
        out=labels(f,data)
        self.assertEqual(out.t.tolist(),[t[0],t[2]])
        self.assertEqual(out.up.tolist(),[1,0])
        self.assertEqual(out.down.tolist(),[0,0])

    def test_scaler_and_weights_ignore_future(self):
        a=np.arange(48).reshape(12,4).astype(float)
        a[:,3]=5.
        ix=np.arange(9)
        targets=np.eye(3,dtype=int)[ix%3,:2]
        d,w=logistic(a,ix,targets,np.ones(12,dtype=bool))
        a[9:]=1_000
        alt,u=logistic(a,ix,targets,np.ones(12,dtype=bool))
        self.assertEqual(w,u)
        self.assertEqual(w['sd'][-1],1.)
        np.testing.assert_array_equal(d[:9],alt[:9])

    def test_reject_label_from_future(self):
        with self.assertRaises(AssertionError):
            compute(pd.DataFrame({'t':[TEST]}),pd.DataFrame({'t':[TEST],'ms2130':[TEST+2130000]}))
