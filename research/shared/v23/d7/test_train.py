"""Run from d7 using Python, numpy, pandas and Node. No internet or forward results."""
import hashlib
import json
from pathlib import Path
import subprocess
import unittest

import train as t
import numpy as np

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[2]/'okx.bin'


class D7(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = t.archive(DATA)
        cls.x = t.features(cls.b)

    def test_archive(self):
        model = json.loads((HERE/'d7-okx.json').read_bytes())
        self.assertEqual(model['archiveSha256'], hashlib.sha256(DATA.read_bytes()).hexdigest())
        self.assertEqual(model['trainedThrough'], t.END)
        fitted = t.fit(self.b)
        for h, h2 in zip(fitted['heads'], model['heads'], strict=True):
            self.assertEqual(h['rows'], len(self.b)-t.WARMUP-h['minutes']//5-1)
            self.assertAlmostEqual(h['cut'], h2['cut'], places=10)
            np.testing.assert_allclose(h['coef'], h2['coef'], atol=2e-11, rtol=0.)

    def test_causal_and_node(self):
        idx = [96, 97, 812, 20001, 50407, 60587, 105100, 105119]
        windows = []
        for i in idx:
            sample = self.b.iloc[i-96:i+1].reset_index(drop=True)
            np.testing.assert_allclose(t.features(sample)[-1], self.x[i], atol=1.1e-8, rtol=0.)
            windows.append(sample.to_dict(orient='records'))
        script = """import {features} from './d7.mjs';
            import {readFileSync} from 'node:fs';
            console.log(JSON.stringify(JSON.parse(readFileSync(0)).map(features)));"""
        result = subprocess.check_output(['node', '--input-type=module', '-e', script],
                                         cwd=HERE, input=json.dumps(windows).encode())
        np.testing.assert_allclose(json.loads(result), self.x[idx], atol=1.1e-8, rtol=0.)

    def test_cutoff_and_bad_input(self):
        b = self.b.tail(100).reset_index(drop=True)
        for k, bad in [('open', 0), ('t', b.t.iloc[-2]), ('close', 0), ('high', 1),
                       ('index_px', np.nan), ('mark_px', np.inf), ('turnover', 1), ('volume', 0)]:
            corrupt = b.copy()
            corrupt.loc[len(b)-1, k] = bad
            with self.assertRaises(ValueError):
                t.features(corrupt)
        with self.assertRaises(ValueError):
            t.fit(b)
        with self.assertRaises(ValueError):
            t.learn(self.x[:109], self.b.close.to_numpy()[:109], 60)

    def test_delayed_label_boundary(self):
        # Changing only the very last close can change head +5, never T.
        n = 212
        close = self.b.close.to_numpy()[:n].copy()
        for h in t.HORIZONS:
            close[-1] = 1.
            a = t.learn(self.x[:n], close, h)
            close[-1] = 1e6
            b = t.learn(self.x[:n], close, h)
            self.assertEqual(a['coef'][0], b['coef'][0])
            self.assertNotEqual(a['coef'][1], b['coef'][1])


if __name__ == '__main__':
    unittest.main()
