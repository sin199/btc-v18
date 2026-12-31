"""Controlled raw-trade and aggregate mutations, without network or any issuance."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from copy import deepcopy

import independent as audit
import score
from test_score import example


class Verify(unittest.TestCase):
    def test_counts_and_interval(self):
        items = {score.SLOTS[i]:example(i) for i in range(50)}
        for i,item in enumerate(items.values()):
            item.points[60]['price'] = 49800 if i%2 else 50300
            item.issue['calls'][0]['g3'] = 1 if i%3 else 0
            if i%5==0:
                del item.points[2]
        report,table = score.statistics(items,{}, {},score.CUTOFF,True,bootstrap=False)
        self.assertFalse(report['outcome']['passed'])
        for (h,clock),records in table.items():
            rows=[]
            for r in records:
                v=r['votes']
                rows.append(dict(vote=(v['d1'],v['g2'],v['d7'],v['g3'],v['trend']),
                                 actual=r['actual'],raw=r['gross'],after=r['gross'] if r['funding']==0 else None,
                                 early=r['exit15'],after_early=r['exit15'] if r['cost15']==0 else None,
                                 peak=None if not r['path'] else max(r['path']),
                                 trough=None if not r['path'] else min(r['path']),state=r['state']))
            for k in score.MODELS:
                result=report['comparisons'][str(h)][clock]['all'][k]
                audit.verify_summary(rows,k,result)
                bad=deepcopy(result)
                bad['checked']+=1
                with self.assertRaises(ValueError):
                    audit.verify_summary(rows,k,bad)
        frame=table[30,'display']
        samples=score.intervals(frame,score.resample(len(items)))
        self.assertEqual(samples['g3']['low'],1)
        self.assertEqual(samples['g3_minus_g2']['high'],1)

    def test_final_mark(self):
        with TemporaryDirectory() as d:
            folder=Path(d)
            f=folder/'final-funding-mark.json'
            event=1798790400000
            p=dict(purpose='fees only',event=event,status=200,requested=event+120000,
                   received=event+121000,url=audit.ROOT+'market/mark-price-candles?instId=BTC-USDT-SWAP&bar=5m&after=1798790400000&limit=1')
            self.assertIsNone(score.extra_mark(folder,score.CUTOFF))
            for close,confirm,stamp in [(10,'1',event),(10,'0',event),(25,'1',event),(10,'1',event-300000)]:
                body=json.dumps(dict(code='0',data=[[str(stamp-300000),'10','11','8',str(close),confirm]]))
                value=dict(p,body=body,sha256=hashlib.sha256(body.encode()).hexdigest())
                f.write_text(json.dumps(value))
                if stamp==event and confirm=='1' and close==10:
                    self.assertEqual(score.extra_mark(folder,score.CUTOFF),(event,10))
                    self.assertIsNone(score.extra_mark(folder,event))
                else:
                    with self.assertRaises(ValueError):
                        score.extra_mark(folder,score.CUTOFF)
            f.write_text(json.dumps(dict(value,sha256='0'*64)))
            with self.assertRaises(ValueError):
                score.extra_mark(folder,score.CUTOFF)

    def test_adjacent(self):
        t=score.FIRST+2000
        origin=dict(issued=t,bar=score.FIRST,quote={'trade_id':35})
        def trade(i,dt):
            return dict(instId=audit.SYMBOL,tradeId=str(i),ts=str(t+dt),px='50000.1',sz='1')
        previous,first=trade(37,-1),trade(38,1)
        pages=[]
        for path,data in [(f'2&after={t}&limit=1',[previous]),('1&after=39&limit=2',[previous, first]),
                          ('1&before=36&after=39&limit=2',[first, previous])]:
            body=json.dumps(dict(code='0',data=data))
            pages.append(dict(url=audit.HISTORY+path,body=body,sha256=audit.digest(body.encode()),
                              status=200,requested=t+20000,received=t+20000))
        p=dict(pages=pages,offset=0,issued=t,bar=score.FIRST,due=t,issueSha256='synthetic',
               previous=dict(id=37,t=t-1,price=50000.1),next=dict(id=38,t=t+1,price=50000.1))
        self.assertEqual(audit.check_pair(p,origin,0,'synthetic')[0],38)
        for key,value in [('id',39),('t',t),('price',51000)]:
            bad=deepcopy(p)
            bad['next'][key]=value
            with self.assertRaises(ValueError):
                audit.check_pair(bad,origin,0,'synthetic')


if __name__=='__main__':
    unittest.main()
