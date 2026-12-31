"""Synthetic signs and terminal trades only. Tests never reach the exchange."""
from copy import deepcopy
import csv
import json
from pathlib import Path
import tempfile
import unittest

import audit_diagnostics as audit
import diagnostics as diag
import score
from test_score import example


def one(i=0, vote=1, truth=1, hour=-20, first=50100):
    box=example(i)
    quote=box.issue['quote']
    quote['trade_id']+=1000*i
    box.issue['context']={'hour':hour}
    for p in box.points.values():
        p['id']+=1000*i
    for c in box.issue['calls']:
        c['g3']=vote
        if vote is None:
            c['d7']=None
            box.issue['g3']=None
    box.points[5]['price']=first
    if truth is None:
        del box.points[30]
    else:
        box.points[30]['price']=50000+truth*40
    return box


def result(*items):
    orig={a.bar:a for a in items}
    frames=score.table(orig,{},score.CUTOFF)
    data,rows=diag.create(orig,frames)
    return data['30']['g3'],[r for r in rows if r['horizon']==30 and r['model']=='g3']


class Checks(unittest.TestCase):
    def test_missing_and_outages(self):
        s, rows=result(one(0,None),one(1,0),one(2,1,None),one(3,-1,0))
        self.assertEqual(s['all']['absent'],1)
        self.assertEqual(s['all']['watch'],1)
        self.assertEqual(s['all']['checked'],1)
        self.assertEqual(s['all']['correct'],0)
        self.assertEqual(s['realised']['flat']['down'],1)
        self.assertEqual(s['realised']['unknown']['up'],1)
        self.assertEqual(s['longest']['wrong'],dict(n=1,start=4,end=4))
        self.assertEqual(s['longest']['down'],dict(n=1,start=4,end=4))
        self.assertEqual(s['consecutive']['bothCalled'],1)
        self.assertIsNone(rows[2]['correct'])
        self.assertIsNone(rows[2]['triple'])
        self.assertIsNone(rows[2]['firstTouch'])
        empty, _=result()
        self.assertEqual(empty['longest']['up'],dict(n=0,start=None,end=None))
        self.assertEqual(empty['matched']['correct'],[0,0,0])
        self.assertIsNone(empty['legs']['remainingBp'])

    def test_sides_and_price(self):
        s, rows=result(one(0,-1,1,20),one(1,-1,1,34),one(2,0,1,5),
                       one(4,1,-1,-20),one(5,1,-1,-30),one(7,1,1,0))
        self.assertEqual(s['hour']['rising']['down'],2)
        self.assertEqual(s['hour']['rising']['opposedChecked'],2)
        self.assertEqual(s['hour']['falling']['opposedCorrect'],0)
        self.assertEqual(s['hour']['middle']['n'],2)
        self.assertEqual(s['hour']['middle']['opposed'],0)
        self.assertEqual(s['realised']['up']['down'],2)
        self.assertEqual(s['consecutive'],dict(n=3,samePrice=3,sameId=0,bothCalled=2,sameSide=2,repeatedPrice=2))
        self.assertEqual(s['longest']['up'],dict(n=2,start=5,end=6))
        self.assertEqual(s['longest']['wrong'],dict(n=2,start=1,end=2))
        changed=deepcopy(rows)
        changed[1]['id']=changed[0]['id']
        with self.assertRaisesRegex(ValueError,'origin'):
            diag.aggregate(changed)

    def test_remaining_and_delayed(self):
        a=one()
        a.points[32]['price']=50100  # Flat vs the delayed entry, wrong.
        a.points[35]['price']=50020
        s, rows=result(a)
        self.assertEqual(s['matched'],dict(n=1,correct=[1,0,0],allCorrect=0,firstOnly=1))
        self.assertEqual(s['legs']['early14Spent'],1)
        self.assertEqual(s['legs']['correctSpent'],1)
        self.assertAlmostEqual(s['legs']['firstLegBp'],20)
        self.assertAlmostEqual(rows[0]['remainingBp'],-60/50100*10000)
        self.assertEqual(s['firstTouch']['favourable'],1)
        del a.points[35]
        s,_=result(a)
        self.assertEqual(s['matched']['n'],0)
        self.assertEqual(s['legs']['n'],1)
        del a.points[5]
        s,_=result(a)
        self.assertEqual(s['legs']['n'],0)
        self.assertEqual(s['all']['correct'],1)
        self.assertEqual(s['firstTouch']['n'],0)

    def test_first_sample_ties_and_short(self):
        self.assertEqual(diag.event([0,1,-14,16],1),'adverse')
        self.assertEqual(diag.event([0,1,-14,16],-1),'favourable')
        self.assertEqual(diag.event([0,13.9,-13.9],1),'neither')
        self.assertIsNone(diag.event(None,-1))
        s,_=result(one(0,-1,-1,10,49930))
        self.assertEqual(s['legs']['early14Spent'],1)
        self.assertEqual(s['firstTouch']['favourable'],1)
        self.assertEqual(s['legs']['correctSpent'],1)

    def test_csv_interop_and_tamper(self):
        # Construct a tiny already-scored comparison in an isolated temp dir.
        obs={}
        hours=[20,40,-20,-40,0,10,-10]
        for i,hour in enumerate(hours):
            item=one(i*2 if i>3 else i,[1,None,-1,0,1,-1,1][i],[-1,1,0,None,1,-1,0][i],hour)
            if i==4:
                del item.points[15]
            if i==5:
                del item.points[32]
            obs[item.bar]=item
        core,groups=score.statistics(obs,{}, {},score.CUTOFF,False)
        data,items=diag.create(obs,groups)
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            (base/'issues').mkdir()
            for b,o in obs.items():
                rows=[[str(b-13*300000),'','','','50000'],[str(b-300000),'','','',str(50000+5*o.issue['context']['hour'])]]
                src={'source':[{},dict(body=json.dumps({'data':rows}))]}
                (base/f'issues/okx-{b}.json').write_text(json.dumps(src))
            score.export(base/'score',core,groups,obs,{})
            with (base/'directions.csv').open('w',newline='') as f:
                w=csv.DictWriter(f,fieldnames=list(items[0]))
                w.writeheader()
                for x in items:
                    w.writerow({**x,'triple':json.dumps(x['triple'])})
            summary=dict(metrics=data,asOf=score.CUTOFF,final=False,rows=len(items))
            doc=base/'diagnostics.json'
            doc.write_text(json.dumps(summary))
            self.assertEqual(audit.audit(base,base/'score',base)['matched_diagnostics'],len(items))
            data['30']['g3']['matched']['n']+=1
            doc.write_text(json.dumps(summary))
            with self.assertRaisesRegex(ValueError,'clocks'):
                audit.audit(base,base/'score',base)


if __name__=='__main__':
    unittest.main()
