"""Regression tests for causality, identical clocks and immutable live evidence."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import audit_forward
import forward_q as f
import replay
import v23q as q


class V23QTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bars=pd.read_csv(q.HERE/"inputs"/"okx.csv",float_precision="round_trip")
        cls.model=q.load("okx")

    def test_causal_features_and_recent_window_equal(self):
        b=self.bars
        all_features, state=q.features(b)
        for end in (295,330,len(b)-10):
            window=b.iloc[end-288:end+1].reset_index(drop=True)
            observed, tagged=q.features(window)
            np.testing.assert_allclose(observed.iloc[-1],all_features.iloc[end],atol=5e-12,rtol=0)
            self.assertEqual(tagged[-1],state[end])
        with self.assertRaises(ValueError):
            q.features(b.drop(index=300))

    def test_cutoff_embargo(self):
        end=np.array(self.model["calendar"])
        t=np.arange(end[0]-q.DAY,end[-1]+q.GAP,q.STEP)
        parts=q.utc_splits(t,*end)
        for j,index in enumerate(parts):
            self.assertLessEqual(t[index].max()+2*q.GAP,end[j])
        self.assertGreaterEqual(t[parts[1]].min(),end[0])
        self.assertGreaterEqual(t[parts[2]].min(),end[1])

    def test_probabilities_ranges_and_frozen_hash(self):
        b=self.bars
        x,_=q.features(b)
        for h in q.HORIZONS:
            m=self.model["bundles"][str(h)]
            data=x.iloc[-20:]
            for head in m["heads"].values():
                p,e,span,up,down,inner,outer=q.distribution(m,head,data.to_numpy(),
                                                            data.ewvol.to_numpy()*np.sqrt(h//5))
                np.testing.assert_allclose(p.sum(axis=1),1)
                self.assertTrue(np.isfinite(e).all())
                self.assertTrue((span[:,0]<=span[:,1]).all())
                self.assertTrue((np.abs(up+down-1)<.1).all())
                self.assertTrue((inner>=q.COST).all() and (outer>=2*inner).all())
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            (d/"lock.json").write_bytes((q.HERE/"frozen"/"lock.json").read_bytes())
            (d/"okx.json").write_text("{}")
            with self.assertRaises(ValueError):
                q.load("okx",d)

    def test_raw_inputs_and_paired_inference(self):
        folder=q.HERE/"inputs"
        manifest=json.loads((folder/"lock.json").read_text())
        for file,digest in manifest.items():
            self.assertEqual(q.digest(folder/file),digest)
        for venue in q.VENUES:
            pages=json.loads((folder/(venue+"-responses.json")).read_text())
            raw=[]
            for page in pages:
                self.assertEqual(page["params"].get("instId",page["params"].get("symbol")),f.SYMBOL[venue])
                for r in page["items"]:
                    t=int(r[0])+q.STEP
                    self.assertTrue(r[8]=="1" if venue=="okx" else r[6]==t-1)
                    raw.append([t,*map(float,r[1:5]),float(r[6 if venue=="okx" else 5])])
            b=pd.read_csv(folder/(venue+".csv"),float_precision="round_trip")
            np.testing.assert_array_equal(np.array(sorted(raw)),b[q.COLS].to_numpy())
            np.testing.assert_array_equal(b.t,np.arange(q.NEW_START-288*q.STEP,q.NEW_END+q.STEP,q.STEP))
        for frame in replay.calls("okx",self.bars,q.NEW_START,self.model):
            self.assertEqual(len(frame),118)
            self.assertTrue(((frame.q_l1==0)|(frame.q_l1==frame.l1)).all())
            self.assertTrue(((frame.g2==0)|(frame.g2==frame.l1)).all())
            self.assertTrue((frame.target_t-frame.t==frame.h*60_000).all())
            p=replay.paired(frame,"q_gate","g2")
            self.assertEqual(p["more_correct"],p["changed_right"]-p["changed_wrong"]+
                             p["added_right"]-p["dropped_right"])

    def test_static_results_and_pilot_issues(self):
        lock=json.loads((q.HERE/"results"/"lock.json").read_text())
        for path in (q.HERE/"results").glob("*.csv"):
            self.assertEqual(q.digest(path),lock[path.name])
        rows=list(audit_forward.rows(q.HERE/"pilot",q.HERE/"frozen",q.NEW_END+3*q.DAY))
        self.assertEqual(len(rows),6)
        for row in rows:
            self.assertEqual(row["first_visible"]+row["h"]*60_000,row["due"])
            self.assertIn(row["status"],("missing","verified"))

    def test_foreground_time_and_never_overwrite(self):
        t=q.NEW_START
        sample=dict(bar=t,venue="bn",prior_quote=dict(venue="bn",t=t+900),
                    prepared_at=t+950,calls=[])
        class Clock:
            def now(self):
                return t+1000
        clock_vars=Clock()
        with tempfile.TemporaryDirectory() as folder:
            dest=Path(folder)/"bn-1.json"
            with self.assertRaises(ValueError):
                f.first_visible(sample,clock_vars,t+800,dest)
            with self.assertRaises(ValueError):
                f.first_visible(sample,clock_vars,t+90_000,dest)
            f.first_visible(sample,clock_vars,t+1000,dest)
            original=dest.read_bytes()
            with self.assertRaises(FileExistsError):
                f.first_visible(sample,clock_vars,t+1010,dest)
            self.assertEqual(original,dest.read_bytes())

    def test_only_same_venue_adjacent_due(self):
        t=q.NEW_START+1200
        horizon=30
        due=t+horizon*60_000
        original=dict(venue="okx",bar=q.NEW_START,first_visible_at=t,calls=[
            dict(h=horizon,**{m:1 for m in replay.METHODS})])
        good=lambda n:dict(t=n+10,price=100 if n==t else 101,previous_t=n-1,trade_id=n+1,
                           previous_trade_id=n,received=n+15)
        with patch.object(f,"settlement",side_effect=lambda _,n:{**good(n),"previous_t":n}):
            with self.assertRaises(ValueError):
                f.matched("okx",due)
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"okx-1.json"
            f.exclusive(path,original)
            with patch.object(f,"settlement",side_effect=lambda _,n:good(n)):
                f.settle_one(original,path,due-1,f.matched)
                self.assertFalse(path.with_suffix(".30m.json").exists())
                f.settle_one(original,path,due+20,f.matched)
                row=json.loads(path.with_suffix(".30m.json").read_text())
                self.assertEqual(row["due"],due)
                self.assertEqual(row["actual"],1)
                self.assertAlmostEqual(row["net_bp"]["g2"],100-q.COST)
                f.settle_one(original,path,due+2000,f.matched)


if __name__=="__main__":
    unittest.main()
