import unittest,tempfile,time,sys
from pathlib import Path
import numpy as np
from . import features as f,labels as l,model as m,data,stats
P=Path(__file__).resolve().parents[1]
class Tests(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.b=np.fromfile(P/'binance.bin',dtype='<f8').reshape(-1,10)
    cls.b=np.delete(cls.b,7,axis=1)
    cls.x=f.matrix(cls.b);cls.y=l.labels(cls.b)
 def test_price_parity(self):
    sys.path.insert(0,str(P));import train
    u,z=train.features(self.b)
    z=np.column_stack([z,train.htf(self.b,np.arange(len(z)),12),train.htf(self.b,np.arange(len(z)),48)])
    ix=self.x['valid']
    self.assertEqual(self.x['z'].shape[1],37)
    np.testing.assert_allclose(self.x['u'][ix],u[ix],rtol=1e-10,atol=1e-10)
    np.testing.assert_allclose(self.x['z'][ix],z[ix],rtol=1e-10,atol=1e-10)
 def test_causal_append_and_full_field_perturbation(self):
    cut=288*280+9
    a=f.matrix(self.b[:cut+1]);b=self.b.copy();b[cut+1:,1:]*=1.031
    c=f.matrix(b)
    for key in ('z','u','g','sigma','valid'):
      np.testing.assert_allclose(a[key],c[key][:cut+1],rtol=1e-10,atol=1e-10,equal_nan=True)
    # A deliberately future-shifted feature must fail the same invariance check.
    future=lambda b:np.r_[b[1:,4],np.nan]
    self.assertFalse(np.allclose(future(self.b)[:cut+1],future(b)[:cut+1],equal_nan=True))
 def test_ledger_and_ties(self):
    b=np.tile([0,100,101,99,100,1,100,100,100],(20,1)).astype(float);b[:,0]=np.arange(len(b))*300000
    b[3,1]=101;b[13,4]=100
    y=l.labels(b)
    self.assertEqual(y['entry'][1],101);self.assertEqual(y['end'][1],100)
    self.assertAlmostEqual(l.net(y['r'][1],101,100,-1),10000*(1-100/101)-10*(1+100/101))
    self.assertEqual(y['d'][0],.5);self.assertEqual(l.brier(.5,.5),.25);self.assertFalse(l.right(np.array([.6]),np.array([.5]))[0])
 def test_fixed_opportunities(self):
    t=np.arange(20)*300000;v=np.ones(20)
    self.assertEqual(np.flatnonzero(m.candidates(t,v,1)).tolist(),[0,7,14])
    self.assertEqual(m.action(.55,21),1);self.assertEqual(m.action(.45,-21),-1);self.assertEqual(m.action(.55,20),0)
 def test_old_dev_fit_and_train_cut(self):
    begin=int(self.b[288*275,0]); a=m.fit(self.x,self.y,begin)
    self.assertLess(a['train_end'],begin-30*86400000);self.assertLess(a['cal_end'],begin)
    ix=np.array([288*275+10,288*275+11]);p=m.predict(self.x,ix,a)
    self.assertTrue(all(np.isfinite(p[k]).all() for k in ('pv0','pv1','pd1','pdref','m')))
    # Alter every future field, refit, assert earlier model/probabilities unchanged.
    b=self.b.copy();b[288*275:,1:]*=1.007
    alt=f.matrix(b);y=l.labels(b);a2=m.fit(alt,y,begin)
    for key in ('cut','prior','ref_ix','train_count','cal_count'):self.assertEqual(a[key],a2[key])
    p2=m.predict(self.x,ix,a2)
    for key in ('pv0','pv1','pd1','pdref','m'):np.testing.assert_allclose(p[key],p2[key],rtol=1e-10,atol=1e-10)
 def test_data_guard(self):
    t=1765843200000;bar=[t,100,102,99,101,1,101,100,100]
    with tempfile.TemporaryDirectory() as p:
      d=data.connect(Path(p)/'a.sqlite')
      with self.assertRaises(ValueError):data.insert(d,'x',bar,t+300000,'public_live','x')
      with self.assertRaises(ValueError):data.insert(d,'bn',bar,t+299999,'public_live','x')
      self.assertTrue(data.insert(d,'bn',bar,t+300001,'public_live','x'))
      self.assertFalse(data.insert(d,'bn',bar,t+300010,'public_live','x'))
      self.assertEqual(len(data.load(d,'bn',t+300000,t+300001)[0]),1)
      with self.assertRaises(ValueError):data.load(d,'bn',t+300000,t+300000)
      bad=bar.copy();bad[4]=100
      self.assertFalse(data.insert(d,'bn',bad,t+300020,'public_archive','y'))
      z,_=data.load(d,'bn',t+300000,t+300021)
      self.assertTrue(np.isnan(z[0,4]));d.close()
 def test_gap(self):
    b=self.b[:288*23].copy();b[-5,1:]=np.nan
    x=f.matrix(b);self.assertFalse(x['valid'][-5:].any())
    with self.assertRaises(ValueError):f.matrix(np.delete(b,1,0))
 def test_bootstrap(self):
    w=stats.weights()
    a=stats.stat(np.ones(180),np.arange(180),w);self.assertEqual(a['status'],'PASS');self.assertAlmostEqual(a['lo'],1)
    a=stats.stat(-np.ones(180),np.arange(180),w);self.assertEqual(a['status'],'FAIL')
    a=stats.stat(np.ones(180),np.arange(180),w,False);self.assertEqual(a['status'],'INCONCLUSIVE')
 def test_common_path(self):
    from . import paths
    i=275*288; a=m.fit(self.x,self.y,int(self.b[i,0]),self.b)
    pp=m.predict(self.x,np.array([i]),a)
    neutral,price=paths.scores(self.b,self.x,a['path_bank'],np.array([i]),pp['ref_all'][:,3])
    self.assertEqual(len(a['path_bank']),1024)
    self.assertTrue(np.isfinite([neutral,price]).all())
    sys.path.insert(0,str(P))
    import verify
    target=verify.brute(np.log(self.b[i-23:i+1,4]/self.b[i,4]),self.x['sigma'][i],a['path_bank'])
    np.testing.assert_allclose(neutral[0],target[:2]/2048)
    np.testing.assert_allclose(price[0],(target[:2]+(2*pp['ref_all'][0,3]-1)*target[2:])/2048)
 def test_final_stats_quality_and_sealed_calendar(self):
    start=1800000000000//86400000*86400000;rows=[]
    for day in range(180):
      for i in range(288-(12 if day==179 else 0)):
        t=start+(day*288+i+1)*300000
        y=float(i%2);g=int(i%20==0);side=(1 if y else -1) if g else 0
        rows.append(dict(t=t,pv0=.5,pv1=.8,v=1.,pd1=.8 if y else .2,pdref=.5,d=y,G=g,action=side,r=50 if y else -50,entry=100,end=100.5 if y else 99.5,first=1 if y else -1,first100=0))
    a=stats.evaluate(rows,start)
    self.assertEqual(a['status'],'VALID');self.assertEqual(a['tests']['P1']['status'],'PASS')
    self.assertEqual(a['tests']['P2']['status'],'PASS')
    self.assertEqual(stats.evaluate(rows[:20],start)['status'],'INVALID_DATA')
 def test_public_merge(self):
    t=1765843200000;r=[t,'100','102','99','101','1',t+299999,'101'];idx=[t,'100','100','100','100','0',t+299999]
    results=[('',t+300000,b'', [r]),('',t+300000,b'',[idx]),('',t+300000,b'',[idx])]
    self.assertEqual(len(list(data.merge('bn',results,t,t+300000,t+300000))),1)
    self.assertEqual(len(list(data.merge('bn',results,t,t+300000,t+299999))),0)
if __name__=='__main__':unittest.main()
