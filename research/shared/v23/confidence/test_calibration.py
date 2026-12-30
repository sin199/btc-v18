"""Independent archived frequency and paired-loss checks."""
import csv
import gzip
import json
import math
import unittest
import numpy as np
from calibration import cells, assess, reference, BANDS, FROZEN, HERE, digest


class CalibrationTests(unittest.TestCase):
    def test_bands_and_quiet(self):
        band,hit=cells([0,1,1,1,-1,1,-1,-1],[1,-1,0,1,-1,1,-1,-1],
                       [4,4,0,0,1,2,3,4],[0,-1,1,1,0,0,-1,1])
        self.assertEqual(list(band),[-1,0,0,1,2,3,4,5])
        result=assess(band,hit)
        self.assertEqual(result['quiet'],1)
        self.assertEqual(result['counts']['g2']['n'],7)
        self.assertEqual(result['counts']['g2']['hits'],3)
        self.assertEqual(result['counts']['split']['hits'],1)
        self.assertEqual(result['counts']['1']['hits'],0)

    def test_missing_and_smoothing(self):
        prior=assess(np.array([1,1,5]),np.array([True,True,False]))
        p,qs=reference(prior['counts'])
        self.assertEqual(p,3/5)
        self.assertEqual(list(qs),[p,3/4,p,p,p,1/3])
        result=assess(np.array([0,1,5,-1]),np.array([True,True,False,False]),prior)
        self.assertAlmostEqual(result['brier_band'],(.4**2+.25**2+1/9)/3)
        self.assertAlmostEqual(result['brier_flat'],(.4**2*2+.6**2)/3)
        self.assertAlmostEqual(result['ece'],(.4+.25+1/3)/3)
        empty=assess(np.array([-1]),np.array([False]),prior)
        self.assertNotIn('brier_flat',empty)
        with self.assertRaises(ValueError):
            reference(empty['counts'])

    def test_inconsistencies(self):
        for row in ([1,-1,4,0,'select'],[1,0,0,1,'weak'],[1,1,7,0,'select'],
                    [1,float('nan'),2,1,'aligned'],[0,1,4,1,'select']):
            with self.assertRaises(ValueError):
                cells(*([i] for i in row))

    def test_standalone_history(self):
        path=HERE/'bands.json'
        self.assertEqual(digest(path),FROZEN)
        report=json.loads(path.read_bytes())
        for tag in ['okx-year','okx-recent','bn-hold90']:
            counts={h:{key:[0,0] for key in BANDS} for h in ('30','45','60')}
            table=HERE/'results'/tag/'rows.csv.gz'
            self.assertEqual(digest(table),report[tag]['rows_sha256'])
            with gzip.open(table,'rt') as f:
                for row in csv.DictReader(f):
                    for h,summ in counts.items():
                        side=int(row['g2_'+h])
                        if not side:
                            continue
                        key=row['bin_'+h] if side*float(row['score_'+h])>0 else 'split'
                        summ[key][0]+=1
                        summ[key][1]+=int(side==int(row['actual_'+h]))
            for h,summ in counts.items():
                r=report[tag]['scores'][h]
                flat=[]
                binned=[]
                for key,(n,hits) in summ.items():
                    self.assertEqual(n,r['counts'][key]['n'])
                    self.assertEqual(hits,r['counts'][key]['hits'])
                    if report[tag]['train']:
                        trainer=report[report[tag]['train']]['scores'][h]['counts']
                        for label,target in (('g2',flat),(key,binned)):
                            p=(trainer[label]['hits']+1)/(trainer[label]['n']+2)
                            target.append(hits*(1-p)**2+(n-hits)*p**2)
                if flat:
                    self.assertAlmostEqual((math.fsum(flat)-math.fsum(binned))/r['counts']['g2']['n'],
                                           r['improvement'],places=13)


if __name__=='__main__':
    unittest.main()
