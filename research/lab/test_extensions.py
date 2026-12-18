import unittest,tempfile,subprocess,copy
from pathlib import Path
from core import *
import data,registry,risk,micro_capture
from test_lab import fixtures,spec
HERE=Path(__file__).parent
class Extensions(unittest.TestCase):
    def test_risk_label_and_mapping(self):
        t=ARCHIVE_END;bars={t+j*F:{'c':100. if j!=3 else 98.} for j in range(6)}
        q=dict(side=1,limit=99.,reference=100.,origin_t=t-F,review_t=t,horizon_bars=5,danger=.4,base_log_odds=risk.BASE['bn'],
               probability=risk.sigmoid(.4+risk.BASE['bn']),threshold_high=True,invalid=False)
        d=[dict(t=t,risk_candidate=q)]
        x=risk.evaluate_risk(bars,d,'bn',t,t+6*F)
        self.assertEqual(x['metrics']['hits'],1);self.assertEqual(x['metrics']['n'],1);self.assertFalse(x['minimum_samples'])
        bad=dict(q,probability=.5)
        with self.assertRaises(ValueError):risk.validate(bad,'bn',t)
        del bars[t+2*F]
        self.assertEqual(risk.evaluate_risk(bars,d,'bn',t,t+6*F)['censored'],1)
        inv=dict(q,limit=100.,invalid=True)
        self.assertEqual(risk.evaluate_risk(bars,[dict(t=t,risk_candidate=inv)],'bn',t,t+6*F)['invalid_at_review'],1)
    def test_okx_complete_and_rejection(self):
        t=ARCHIVE_END
        def trade(i,u,p='100'):
            return dict(instId='BTC-USDT-SWAP',tradeId=str(i),ts=str(u),px=p,sz='100',side='buy')
        raw=[trade(10,t-1)]+[trade(11+i,t+i*60000) for i in range(5)]+[trade(16,t+F)]
        bar=dict(t=t,o=100.,h=100.,l=100.,c=100.,v=5.,q=500.)
        x=micro_capture.okx_minutes(raw,bar);self.assertEqual(len(x),5);self.assertEqual(x[0][9],1.)
        self.assertIsNone(micro_capture.okx_minutes(raw[1:],bar))
        self.assertIsNone(micro_capture.okx_minutes(raw[:3]+raw[4:],bar))
        self.assertIsNone(micro_capture.okx_minutes(raw,dict(bar,q=501.)))
        bad=raw+[dict(raw[2],px='101')]
        with self.assertRaises(ValueError):micro_capture.okx_minutes(bad,bar)
    def test_bn_minute(self):
        t=ARCHIVE_END;raw=[[t+i*60000,'100','100','100','100','1',t+(i+1)*60000-1,'100',1,'0.5'] for i in range(5)]
        p={'responses':{'minute':{'body':raw,'received_ms':t+F}}};bar=dict(t=t,o=100.,h=100.,l=100.,c=100.,v=5.,buy=2.5)
        self.assertEqual(len(micro_capture.bn_minute(p,bar)),5)
        self.assertIsNone(micro_capture.bn_minute(p,dict(bar,buy=2.4)))
        p['responses']['minute']['body']=raw[:-1];self.assertIsNone(micro_capture.bn_minute(p,bar))
    def test_risk_registration_block(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'pkg';p.mkdir();put(p/'provenance.json',{'kind':'conditional-v17-risk'});new(p/'model.py',b'')
            s=spec(ARCHIVE_END+DAY,ARCHIVE_END+2*DAY,mode='prospective')
            with self.assertRaisesRegex(ValueError,'cutoff unverified'):registry.register(Path(d)/'lab',s,p,clock=lambda:ARCHIVE_END)
    def test_readiness(self):
        from readiness import check
        t=ARCHIVE_END;rows=fixtures(t,1,'observed')
        self.assertTrue(check(rows,t,t+DAY,clock=lambda:t+DAY)['passed'])
        rows[0]['available_ms']=rows[0]['t']+F+60001
        self.assertFalse(check(rows,t,t+DAY,clock=lambda:t+DAY)['passed'])
    def test_breakout(self):
        h=[dict(t=i*F,c=100.,h=101.,l=99.,v=10.) for i in range(25)]
        h[-1].update(c=102.,h=102.,v=20.)
        q=dict(venue='bn',history={'bn':h})
        raw=subprocess.check_output(['python',str(HERE/'models/breakout/model.py')],input=canonical(q));self.assertEqual(__import__('json').loads(raw)['side'],1)
if __name__=='__main__':unittest.main(verbosity=2)
