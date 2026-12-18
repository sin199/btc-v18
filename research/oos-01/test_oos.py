"""Synthetic timestamp-shift replay, independent labels, fail-closed checks."""
import unittest,tempfile,subprocess,sys,json,csv
from pathlib import Path
import numpy as np
from evaluate import net,events,match,risk_metrics
from extras import build
from predict import check_freeze,ROOT,HERE
F=300000
class Tests(unittest.TestCase):
    def test_cost(self):
        self.assertAlmostEqual(net(100,100,1),-14)
        self.assertAlmostEqual(net(100,100,-1),-14)
    def test_event(self):
        b={i*F:dict(c=100.,o=100.) for i in range(48)}
        for i in range(34,48):b[i*F]['c']=101.1
        e=events(b,24*F,48*F)
        self.assertEqual([x['t'] for x in e],[34*F])
        alerts=[dict(t=24*F,side=1,hit=None),dict(t=25*F,side=1,hit=None)]
        a,e=match(b,alerts,e)
        self.assertEqual(e[0]['hit'],24*F);self.assertIsNone(a[1]['hit'])
    def test_freeze(self):
        f=check_freeze(ROOT.parent/'btc-history')
        self.assertFalse(f['v15_training_cutoff_verified'])
        for k in ['bn','okx']:
            self.assertTrue(0<f['models'][k]['neutral_cut']<1)
    def test_replay(self):
        with tempfile.TemporaryDirectory() as d:
            d=Path(d);start=1797379200000
            for k,width in [('bn',10),('okx',9)]:
                # Shift historical data solely to exercise post-cutoff pipeline.
                b=np.fromfile(ROOT/'research'/('binance.bin' if k=='bn' else 'okx.bin'),dtype='<f8').reshape(-1,width)[-5*288:]
                data=d/f'{k}.csv'
                with data.open('w') as f:
                    w=csv.writer(f);w.writerow('t o h l c v q buy index mark available_ms source_sha'.split())
                    for j,r in enumerate(b):
                        t=start+j*F;w.writerow([t,*r[1:7],r[7] if k=='bn' else '',*r[-2:],t+F+1000,'fixture'])
                out=d/f'{k}.jsonl';result=d/f'{k}.json'
                cmd=[sys.executable,str(HERE/'predict.py'),str(data),str(out),'--venue',k,'--mode','price']
                denied=subprocess.run(cmd,capture_output=True);self.assertNotEqual(denied.returncode,0)
                subprocess.run(cmd+['--fixture'],check=True)
                rec=[json.loads(x) for x in out.read_text().splitlines()]
                self.assertEqual(len(rec),len(b));self.assertTrue(all(r['status']=='ready' for r in rec))
                self.assertTrue(any(r['risk'] for r in rec))
                out2=d/f'{k}2.jsonl';cmd[3]=str(out2)
                subprocess.run(cmd+['--fixture'],check=True)
                self.assertEqual(out.read_bytes(),out2.read_bytes())
                subprocess.run([sys.executable,str(HERE/'evaluate.py'),str(data),str(out),str(result),'--venue',k,'--fixture'],check=True)
                subprocess.run([sys.executable,str(HERE/'verify.py'),str(data),str(result)],check=True)
                r=json.loads(result.read_text());self.assertFalse(r['minimum_neutral']);self.assertTrue(r['fixture'])
    def test_full_extra_parity(self):
        import os,pandas as pd
        cwd=Path.cwd()
        sys.path.insert(0,str(ROOT/'research'))
        from simulate import factors,load,okxdata
        try:
            os.chdir(ROOT/'research')
            for k in ['bn','okx']:
                b=load(k);_,_,x,valid=factors(b,k)
                if k=='bn':
                    z=np.load('minute.npz');minute=np.stack([z['v'],z['buy'],z['c']],axis=2)
                    m=pd.read_csv('micro.csv');d=pd.read_csv('depth.csv')
                    depth=np.column_stack([m.bid,m.ask,m.bid1,m.ask1,d.bid0,d.ask0,d.bid1,d.ask1])
                else:
                    arr=np.load('okx-minute.npz')['a'];minute=np.full((len(b),5,12),np.nan);minute[184*288:]=arr
                ready=[]
                for i in range(len(b)-1,len(b)-500,-1):
                    if valid[i] and valid[i-11:i+1].all():
                        rr=[];raw=[]
                        for j in range(i-12,i+1):
                            row=b[j];t=int(row[0]);rr.append(dict(t=t,o=row[1],h=row[2],l=row[3],c=row[4],v=row[5],buy=row[7] if k=='bn' else None))
                            q=dict(t=t,minute=minute[j].tolist(),available_ms=t+F+1000,source_sha='a'*64)
                            if k=='bn':q['depth']=depth[j].tolist()
                            raw.append(q)
                        out=build(k,rr,raw)
                        if out and out[-1]['t']==int(b[i,0]):
                            np.testing.assert_allclose(out[-1]['extra'],x[i,37:],rtol=1e-9,atol=1e-9)
                            ready.append(i)
                            if len(ready)>=3:break
                self.assertEqual(len(ready),3,k)
        finally:os.chdir(cwd)
    def test_missing_extra(self):
        self.assertEqual(build('bn',[],[]),[])
if __name__=='__main__':unittest.main(verbosity=2)
