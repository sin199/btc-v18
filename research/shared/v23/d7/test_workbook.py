"""Synthetic export / display tests. No public publication or actual predictions."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import openpyxl
import audit_workbook
import diagnostics
import evidence_rows
import reading
import score
from test_score import example
import workbook


def demo(root,positions=(0,1,3,9)):
    ledger=root/'synthetic'
    items={}
    def save(name,data):
        file=ledger/name
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text(json.dumps(data)+'\n',encoding='utf8')
        return evidence_rows.typed(file)[1]
    for j in positions:
        x=example(j,side=1 if j%2 else -1)
        b=x.bar
        issue=x.issue
        issue.update(venue='okx',bar=b,context={'hour':0},asOf=b+3500,attempt=1)
        issue['quote'].update(receivedAt=b+8700,trade_id=700+2000*j)
        issue['quote']['price']=50000+j
        if j==1:
            for c in issue['calls']:
                c.update(g2=0,g2Reason='split')
            del x.points[30]
        if j==3:
            issue['g3']=None
            for c in issue['calls']:
                c.update(g3=None,d7=None,g3Reason='unavailable')
            del x.points[2]
        h=save(f'issues/okx-{b}.json',issue)
        save(f'receipts/okx-{b}.json',dict(bar=b,hash=h,valid=True,issued=issue['issued'],
                                       savedExchange=issue['issued']+15,saved=issue['issued']+10))
        for k,p in x.points.items():
            due=issue['issued']+k*60000
            p['id']+=2000*j
            save(f'pairs/{b}-{k:02d}.json',{'bar':b,'issued':issue['issued'],'offset':k,
                  'due':due,'issueSha256':h,'next':p,'previous':dict(id=p['id']-1,t=due-50,price=50000),
                  'pages':[{'received':due+25000}]})
        x.digest=h
        items[b]=x
    report,groups=score.statistics(items,{}, {},score.CUTOFF,True,bootstrap=False)
    metrics,_=diagnostics.create(items,groups)
    exports,states=evidence_rows.tables(ledger,score.CUTOFF)
    score.export(root/'score',report,groups,items,{})
    return dict(obs=items,report=report,brief=dict(metrics=metrics),exports=exports,states=states)


class Workbook(unittest.TestCase):
    def test_time_boundaries(self):
        self.assertEqual(reading.beijing(1798707611686).isoformat(timespec='milliseconds'),
                         '2026-12-31T17:00:11.686')
        self.assertEqual(reading.beijing(1798732800000).isoformat(timespec='milliseconds'),
                         '2027-01-01T00:00:00.000')
        self.assertEqual(reading.label(1,0,'verified'),'持平计错')
        self.assertEqual(reading.label(-1,None,'missing'),'缺测')
        self.assertEqual(reading.label(None,1,'verified'),'缺输入')
        self.assertEqual(reading.label(0,None,'missing'),'观望')

    def test_extraction(self):
        with TemporaryDirectory() as td:
            root=Path(td)
            d=demo(root)
            slots=reading.signals(d)
            self.assertEqual(len(slots),265)
            self.assertEqual(slots[2]['status'],'missed')
            self.assertNotIn('issued',slots[2])
            self.assertEqual(reading.clocks(slots[0],'30','display')[2],1)
            self.assertEqual(reading.clocks(slots[0],'30','first')[2],-1)
            self.assertEqual(reading.clocks(slots[0],'30','delay2')[2],0)
            self.assertEqual(reading.clocks(slots[1],'30','display')[-1],'missing')
            self.assertEqual(reading.clocks(slots[3],'45','delay2')[-1],'missing')

    def test_print_and_change(self):
        with TemporaryDirectory() as td:
            root=Path(td)
            d=demo(root)
            f=root/'test.xlsx'
            names=workbook.build(f,d)
            self.assertEqual(names,audit_workbook.SHEETS)
            self.assertEqual(audit_workbook.audit(root/'synthetic',root/'score',f)['pairs'],70)
            with self.assertRaises(ValueError):
                workbook.build(f,d)
            edited=openpyxl.load_workbook(f)
            edited['核验结论']['C7']=200
            edited.save(root/'bad.xlsx')
            edited.close()
            with self.assertRaisesRegex(ValueError,'overview'):
                audit_workbook.audit(root/'synthetic',root/'score',root/'bad.xlsx')


if __name__=='__main__':
    unittest.main()
