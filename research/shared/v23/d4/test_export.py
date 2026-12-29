"""The temporary fixtures never leave the test directory."""
import csv
import json
import unittest
from unittest.mock import patch

import openpyxl
import export_d4
import test_evidence
import verify_d4 as v


class Display(unittest.TestCase):
    def test_fixed_window_coverage(self):
        from export_d4 import coverage_note
        self.assertIn('还可漏发 20 组',coverage_note(181))
        self.assertIn('已经达到漏发上限',coverage_note(201))
        self.assertIn('94.99%',coverage_note(202))
        self.assertIn('无法达到',coverage_note(202))
        self.assertIn('94.12%',coverage_note(237))
        self.assertIn('未满足复验条件',coverage_note(237,True))
        self.assertIn('达到 95%',coverage_note(201,True))

    def test_early_pairs(self):
        from export_d4 import paired_early
        def row(call,ref,actual,**opts):
            r=dict(d4=str(call),fade=str(ref),actual=str(actual),horizon='60',
                   state='verified',strong='False',before_30='True')
            r.update(opts)
            return r
        rows=[row(1,-1,1,strong='True'),row(-1,1,1),row(-1,1,0),
              row(-1,0,1),row(1,0,1),row(1,1,1,strong='True'),
              row(1,-1,1,before_30='False'),row(1,-1,1,horizon='30'),
              row(1,-1,'',state='pending'),row(1,-1,'',state='missing')]
        strict=dict(verified=6,d4=dict(n=6,correct=3),fade=dict(n=6,correct=2),strong=dict(n=2))
        self.assertEqual(paired_early(rows,60,'fade',strict),['60 分钟','逆上小时',6,5,2,1,2,1,'1/2'])
        with self.assertRaisesRegex(ValueError,'paired denominator'):
            paired_early(rows[:-5],60,'fade',strict)
        strict['d4']['correct']=4
        with self.assertRaisesRegex(ValueError,'paired net'):
            paired_early(rows,60,'fade',strict)
        empty=dict(verified=0,d4=dict(n=0,correct=0),fade=dict(n=0,correct=0),strong=dict(n=0))
        self.assertEqual(paired_early([],60,'fade',empty)[-2:],['—','—'])

    def test_zeroes(self):
        self.assertEqual(export_d4.pct(None),'—')
        self.assertEqual(export_d4.pct(0),'0.00%')
        self.assertEqual(export_d4.fmt(v.START+6),'2026-12-25 20:30:00.006')

    def test_pending_strong_is_not_zero_accuracy(self):
        from export_d4 import compact
        folder=test_evidence.snapshot_fixture(self)
        payload=json.loads((folder/'summary.json').read_text())
        audit=json.loads((folder/'audit.json').read_text())
        # Exercise the empty denominator and signed count independently of model calibration.
        payload['results']['60']['strong_issued']=1
        result=compact(payload,audit,[])['stats']['60']
        self.assertEqual(result['strong_issued'],1)
        self.assertEqual(result['strong']['n'],0)
        self.assertIsNone(result['strong']['accuracy'])
        self.assertEqual(result['strong_comparison'],dict(best=[],gain=None))

    def test_matched_controls_and_subsets(self):
        from describe_d4 import strong_summary
        from export_d4 import strong_comparison
        def rate(n,k):
            return dict(n=n,correct=k,accuracy=k/n if n else None)
        counts=[4,5,7,6,2,1,7]
        q=dict(strong=rate(8,6),strict={'strong':rate(7,5)},spaced={'strong':rate(1,0)},
               strong_controls={k:rate(8,n) for k,n in zip(v.CONTROLS,counts,strict=True)})
        self.assertEqual(strong_comparison(q),dict(best=['d3','fade'],gain=-1))
        self.assertEqual(strong_summary(q),['6/8']+counts+[-1,'5/7','0/1'])
        q['strong']=rate(8,7)
        self.assertEqual(strong_summary(q)[-3],0)
        q['strong_controls']['d2']=rate(9,5)
        with self.assertRaisesRegex(ValueError,'strong control denominator'):
            strong_comparison(q)

    def test_interim(self):
        folder=test_evidence.snapshot_fixture(self)
        out=folder.parent/'offline'
        with patch('builtins.print'):
            export_d4.export(folder,out)
        first=openpyxl.load_workbook(out/'V23-D4.xlsx',read_only=True,data_only=True)
        try:
            self.assertEqual(len(first.worksheets),5)
            sh=first['方向核验']
            self.assertEqual(sh['C4'].value,1)
            self.assertEqual(sh['C5'].value,1)
            self.assertEqual(sh['C6'].value,0)
            self.assertIn(sh['D6'].value,(None,''))
            self.assertEqual(sh['E6'].value,1)
            self.assertEqual(sh['A28'].value,60)
            self.assertEqual(sh['B28'].value,'—')
            self.assertIsNone(sh['J28'].value)
            self.assertEqual(sh['C33'].value,'—')
            self.assertIn('还可漏发',sh['A37'].value)
            pair_rows=[list(r[:9]) for r in first['多空与分歧'].iter_rows(min_row=26,max_row=37,values_only=True)]
            self.assertEqual(pair_rows[2][:4],['60 分钟','逆上小时',0,0])
            self.assertEqual(pair_rows[2][-2:],['—','—'])
            self.assertEqual(first['逐条']['E4'].value,'2026-12-25 20:30:04.600')
        finally:
            first.close()
        with (out/'V23-D4.csv').open(encoding='utf-8-sig') as f:
            lines=list(csv.reader(f))
        self.assertEqual(len(lines),31)
        self.assertEqual(lines[2][2:4],['45','已核验'])
        self.assertEqual(lines[3][2:4],['60','待核验'])
        html=(out/'V23-D4.html').read_text()
        data=json.loads(html.split('type="application/json">')[1].split('</script>')[0])
        self.assertIsNone(data['stats']['60']['d4']['accuracy'])
        self.assertEqual(data['pairs'],pair_rows)
        self.assertIn('hit_fade',data['cols'])
        self.assertIn('还可漏发',data['coverage_note'])
        self.assertFalse(data['coverage_blocked'])
        self.assertEqual(data['rows'][2][3],'待核验')


if __name__=='__main__':
    unittest.main()
