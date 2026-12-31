"""Test clock slots, blank denominators, flat losses and export consistency off the network."""
import csv
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import patch

import review_export as export
from field_audit import GRID, TERMS, direction_report
from verify_window import tables


class TestExport(TestCase):
    def setUp(self):
        t = GRID[1]
        observations = [dict(t=GRID[0], batch=1, missing=True)]
        signals = [(1, 'select', 'agree', 0), (0, 'quiet', 'trend', 1), (-1, 'weak', 'agree', -1)]
        calls = [dict(h=h, level=3 if s==1 else 1, g2=s, c1=1 if not s else s,
                      d1=1, reverse=-1, reason=reason, group=group, truth=truth, end_id=100+h,
                      end_price=100.+truth, due=t+5000+h*60000, end=t+5001+h*60000)
                 for h,(s,group,reason,truth) in zip(TERMS,signals,strict=True)]
        observations.append(dict(t=t, batch=1, issued=t+5000, quoted=t+4000, price=100.,
                                 timely=True, before=False, trade=1, tag='strength', calls=calls))
        self.batch = dict(commit='e'*40, push=t+340000)
        self.field = dict(observations=observations, plans=[], batches=[self.batch], partial=False)

    @patch.object(export, 'GRID', GRID[:2])
    def test_chinese(self):
        csv_bytes = export.render(self.field)
        self.assertTrue(csv_bytes.startswith(b'\xef\xbb\xbf'))
        blank, row = csv.DictReader(StringIO(csv_bytes.decode('utf-8-sig')))
        self.assertEqual(blank['签发状态'], '缺测')
        self.assertEqual(blank['30分精选命中'], '')
        self.assertEqual(row['签发时刻'], '2026-12-31 01:05:05.000')
        self.assertEqual(row['30分精选方向'], '多')
        self.assertEqual(row['30分精选命中'], '0')
        self.assertEqual(row['30分实际涨跌'], '平')
        self.assertEqual(row['30分G2方向扣费变动(bp)'], '-14.000000')
        self.assertEqual(row['45分G2命中'], '')
        self.assertEqual(row['60分G2命中'], '1')
        self.assertEqual(row['60分精选命中'], '')
        self.assertEqual(row['早于下次开盘'], '否')
        self.assertEqual(row['早于最短到期'], '是')
        with self.assertRaises(ValueError):
            export.render({**self.field, 'partial':True})

    def test_duplicate_or_inconsistent(self):
        observed = self.field['observations'][1]
        rows = [dict(t=observed['t'], issued=observed['issued'], price=100., trade_id=1,
                     batch=1, **self.batch, before_open=False, in_time=True, **call)
                for call in observed['calls']]
        summary = dict(observed=1, plans=[], directions={
            str(c['h']):dict(all=direction_report([c])) for c in observed['calls']})
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'plans.csv').write_bytes(b'')
            def check(data):
                with (root/'directions.csv').open('w', newline='', encoding='utf8') as f:
                    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                    writer.writeheader()
                    writer.writerows(data)
                tables(root, self.field, summary)
            check(rows)
            for corrupted in (rows[:-1], rows+[rows[0]], [rows[0], *rows[:2]],
                              [{**rows[0], 'end_price':102.}, *rows[1:]],
                              [{**rows[0], 'in_time':False}, *rows[1:]]):
                with self.assertRaises(ValueError):
                    check(corrupted)


if __name__ == '__main__':
    main()
