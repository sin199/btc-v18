"""Synthetic settlement tests. Production ledgers are always opened read-only."""
import unittest
import tempfile
from unittest.mock import patch
import subprocess
import json
from pathlib import Path
import numpy as np
import pandas as pd
import model
import observe as o
from model import HERE

class Prospective(unittest.TestCase):
    def test_horizon(self):
        self.assertTrue(np.all(model.targets(np.arange(330),30)[1]==1))
        for h in model.HORIZONS:
            x=np.arange(365,dtype=float)
            x[model.HISTORY+h//5]=x[model.HISTORY]
            i,y=model.targets(x,h)
            self.assertNotIn(model.HISTORY,i)
            self.assertEqual(i[-1]+h//5,len(x)-1)
            self.assertTrue(np.array_equal((x[i+h//5]>x[i]).astype(int),y))

    def test_first_trade(self):
        r=dict(issued=1234000,directions=[1,-1,1],price=100.)
        for j,h in enumerate(model.HORIZONS):
            due=r['issued']+h*60_000
            data=dict(previous_t=due-20,t=due+200,received=due+10000,
                      previous_trade_id=10,trade_id=11,price=101.)
            self.assertEqual(o.adjudicate(r,j,data)['correct'],j!=1)
            self.assertFalse(o.adjudicate(r,j,{**data,'price':100.})['correct'])
            for bad in [dict(t=due-1),dict(t=due+15001,received=due+20000),
                        dict(previous_t=due),dict(trade_id=15),dict(received=due)]:
                with self.assertRaises(ValueError):
                    o.adjudicate(r,j,{**data,**bad})

    def test_ledger(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            p=next((HERE/'ledger/issues').glob('okx-*.json'))
            r=o.read_call(p)
            dest=folder/'issues'/p.name
            o.create(dest,r)
            with self.assertRaises(FileExistsError):
                o.create(dest,{'issued':r['issued']+1})
            due=r['issued']+1800000
            q=dict(t=due,previous_t=due-1,received=due+1,price=r['price']+1,
                   trade_id=200,previous_trade_id=199)
            with patch.object(o.feeds,'settlement',return_value=q) as call:
                with patch.object(o,'now',return_value=due-1):
                    self.assertEqual(o.rows(folder,True)[0]['results'],[None]*3)
                    call.assert_not_called()
                with patch.object(o,'now',return_value=due+1000):
                    for _ in range(2):
                        stats=o.summary(o.rows(folder,True))
                    self.assertEqual(call.call_count,1)
                    by_h=[a for a in stats if a['venue']=='okx']
                    self.assertEqual([a['verified'] for a in by_h],[1,0,0])
                    self.assertEqual([a['pending'] for a in by_h],[0,1,1])
                    self.assertIsNone(by_h[2]['accuracy'])
                with patch.object(o,'now',return_value=due+1900000):
                    self.assertTrue(o.rows(folder)[0]['results'][2]['missing'])

    def test_browser_parity(self):
        js=(HERE/'features.js').read_text()+(HERE/'direction.js').read_text()+"""
const {m,sets}=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
console.log(JSON.stringify(sets.map(b=>predict(m,b))))
"""
        for k in model.SYMBOL:
            m=model.load(k)
            tape=model.archive(k,model.END)
            samples=[tape.iloc[i:i+289].reset_index(drop=True)
                     for i in range(0,len(tape)-289,5800)]
            for p in (HERE/'ledger/issues').glob(k+'-*.json'):
                r=o.read_call(p)
                b=pd.DataFrame(r['bars'])
                self.assertEqual(b.t.iat[-1],r['bar'])
                forecast=model.predict(m,b)
                self.assertEqual(forecast['directions'],r['directions'])
                np.testing.assert_allclose(forecast['scores'],r['scores'],rtol=0,atol=1e-12)
                samples.append(b)
            payload=json.dumps(dict(m=m,sets=[x.to_dict('records') for x in samples]))
            out=json.loads(subprocess.check_output(['node','-e',js],input=payload,text=True))
            for b,obs in zip(samples,out,strict=True):
                ref=model.predict(m,b)
                for field in ['agreement','directions']:
                    self.assertEqual(ref[field],obs[field])
                np.testing.assert_allclose(ref['scores'],obs['scores'],rtol=0,atol=1e-11)

if __name__=='__main__':
    unittest.main()
