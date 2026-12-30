"""Check published older periods against the two five-minute archives without fitting a model."""
import csv
import hashlib
import json
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from sensitivity import control, path

ROOT = Path(__file__).resolve().parent
STUDY = ROOT / 'transfer'
STEP, YEAR = 300000, 365 * 288


def obj(file):
    return json.loads(file.read_bytes())


def read_csv(file):
    return pd.read_csv(file, float_precision='round_trip')


class CheckReport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        early = read_csv(ROOT / 'inputs/early/bars.csv.gz')
        extra = read_csv(ROOT / 'inputs/okx-730.csv.gz').iloc[:YEAR]
        cls.source = pd.concat([early, extra], ignore_index=True)
        cls.cover = obj(STUDY / 'coverage.json')
        cls.folder = STUDY / '2024'
        cls.report = obj(cls.folder / 'summary.json')
        cls.z = read_csv(cls.folder / 'rows.csv.gz')

    def test_exclusions(self):
        b = self.source
        self.assertEqual(len(b), 4 * YEAR)
        self.assertTrue((np.diff(b.t) == STEP).all())
        self.assertEqual(b.t[b.volume == 0].tolist(), self.cover['zero_closes'])
        self.assertEqual(len(self.cover['zero_closes']), 306)
        expected = []
        for year, label in enumerate(('2022', '2023', '2024'), 1):
            record = self.cover['windows'][label]
            self.assertEqual(record['scheduled'], 104976)
            self.assertFalse(record['complete'])
            self.assertEqual(len(record['folds']), 12)
            for k, fold in enumerate(record['folds']):
                start = year * YEAR + k * 30 * 288
                end = (year + 1) * YEAR if k == 11 else start + 30 * 288
                self.assertEqual(fold['start'], b.t.iat[start])
                self.assertEqual(fold['end'], b.t.iat[end - 1])
                good = bool((b.volume.iloc[start - YEAR:end] > 0).all())
                self.assertEqual(good, fold['eligible'])
                if good:
                    self.assertEqual(label, '2024')
                    expected.extend(b.t.iloc[start:end - 12])
            if label != '2024':
                empty = obj(STUDY / label / 'summary.json')
                self.assertEqual(empty['n'], 0)
                for key in ('entries', 'directions', 'comparisons'):
                    self.assertIsNone(empty[key])
        self.assertEqual(len(expected), 70464)
        np.testing.assert_array_equal(expected, self.z.t)

    def test_direction_and_benchmark(self):
        b, z = self.source, self.z
        ref = b.set_index('t').close
        np.testing.assert_array_equal(ref.loc[z.t].values, z.ref)
        for fit, block in z.groupby('fit_end', sort=False):
            self.assertEqual(fit, block.t.iat[0] - STEP)
            self.assertTrue((block.t > fit).all())
            end = b.t.searchsorted(fit, side='right')
            p = b.close.to_numpy()[end - 30 * 288 - 12:end]
            q = np.quantile(abs(np.log(p[12:] / p[:-12])), .90)
            np.testing.assert_allclose(block.threshold, q, rtol=0, atol=1e-14)
        delta = np.log(z.ref.to_numpy() / ref.loc[z.t - 12 * STEP].to_numpy())
        basic = (abs(delta) >= z.threshold) & (z.g2_30 * delta < 0)
        np.testing.assert_array_equal(basic, z.simple)
        benchmark = self.report['comparisons']['simple']
        self.assertEqual(int(basic.sum()), benchmark['n'])
        self.assertEqual(int((basic & (z.g2_30 == z.actual_30)).sum()), benchmark['hits'])
        for h in (30, 45, 60):
            result = self.report['directions'][str(h)]['all']
            self.assertIsNone(result['select']['supported'])
            side, pick = z[f'g2_{h}'], z[f'group_{h}'] == 'select'
            target = ref.loc[z.t + h * 60000].to_numpy()
            np.testing.assert_array_equal(target, z[f'end_{h}'])
            truth = np.sign(target - z.ref)
            np.testing.assert_array_equal(truth, z[f'actual_{h}'])
            self.assertTrue((z.loc[pick, f'bin_{h}'] >= 3).all())
            self.assertFalse(((side == 0) & pick).any())
            for key, mask in [('select', pick), ('g2', side != 0), ('other', (side != 0) & ~pick)]:
                self.assertEqual(int(mask.sum()), result[key]['n'])
                self.assertEqual(int(((side == truth) & mask).sum()), result[key]['hits'])
        for name, checksum in self.report['checksums'].items():
            self.assertEqual(checksum, hashlib.sha256((self.folder / name).read_bytes()).hexdigest())

    def test_complete_paths(self):
        b = self.source
        ohlc = b[['open', 'high', 'low', 'close']].to_numpy()
        with (self.folder / 'p98.csv').open() as f:
            rows = list(csv.DictReader(f))
        calls = self.z[self.z.entry_gate == 4]
        self.assertEqual([int(r['t']) for r in rows], calls.t.tolist())
        net = []
        for r, vote in zip(rows, calls.g2_30):
            j = b.t.searchsorted(int(r['t']), side='right')
            args = control(r, ohlc[j - 12:j])
            self.assertEqual(vote, args[0])
            sim = path(ohlc[j:j + 12], *args)
            self.assertEqual(sim['state'], r['status'])
            if sim['state'] != 'filled':
                self.assertEqual(r['net'], '')
                continue
            self.assertEqual(sim['reason'], r['reason'])
            self.assertEqual(sim['correct'], r['hit30'] == 'True')
            self.assertEqual(sim['end'], float(r['exit_minutes']))
            for a, c in [('entry', 'opening'), ('price', 'exit'), ('gross', 'gross'), ('net', 'net')]:
                self.assertAlmostEqual(sim[a], float(r[c]), places=7)
            net.append(sim['net'])
        observed = self.report['entries']
        self.assertEqual(len(net), observed['fills'])
        self.assertEqual(sum(n > 0 for n in net), observed['wins'])
        self.assertAlmostEqual(sum(net) / len(net), observed['net'], places=7)


if __name__ == '__main__':
    unittest.main()
