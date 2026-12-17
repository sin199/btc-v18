"""Synthetic tests only, never a market result."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pandas as pd
import oos_r16 as r
import score
import simulate as sim


def bars(n, k="bn"):
    rng = np.random.default_rng(20261218)
    c = 10000 * np.exp(np.cumsum(rng.normal(0, .0015, n)))
    o = np.r_[c[0], c[:-1]]
    high, low = np.maximum(o,c)*1.0003, np.minimum(o,c)*.9997
    v = rng.uniform(5, 15, n)
    cols = [r.T + np.arange(n)*r.F, o, high, low, c, v, v*c]
    if k == "bn":
        cols.append(v*rng.uniform(.1,.9,n))
    return np.column_stack(cols + [c*1.0001,c*.9999])


def fixture(p,b,k):
    n = len(b)
    if k == "bn":
        v = np.repeat(b[:,5,None]/5,5,axis=1)
        s = np.repeat(b[:,7,None]/5,5,axis=1)
        c = np.repeat(b[:,4,None],5,axis=1)
        np.savez(p/"minute.npz",v=v,buy=s,c=c)
        z = np.arange(n)
        d = 10 + np.sin(z*.02)
        pd.DataFrame(dict(bid=d,ask=10.,bid1=d*2,ask1=20.)).to_csv(p/"micro.csv",index=False)
        pd.DataFrame(dict(bid0=d,ask0=10.,bid1=d*1.01,ask1=10.1)).to_csv(p/"depth.csv",index=False)
    else:
        # Original OKX input begins at archive day 184; test a shifted fixture
        # with data before that point omitted (not filled with fake trades).
        a = np.zeros((n,5,12))
        a[:,:,0] = 1
        a[:,:,1] = a[:,:,2] = np.arange(n*5).reshape(n,5)
        a[:,:,3] = b[:,1,None]
        a[:,:,4] = b[:,2,None]
        a[:,:,5] = b[:,3,None]
        a[:,:,6] = b[:,4,None]
        a[:,:,7] = b[:,5,None]/5
        a[:,:,8] = b[:,5,None]/10
        a[:,:,9] = b[:,5,None]/20
        a[:,:,10] = b[:,5,None]/30
        np.savez(p/"okx-minute.npz",a=a[184*r.D:])


class Verification(unittest.TestCase):
    def test_frozen_manifest_guards(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/"x.json"
            r.write_json(p,{"version":"R16-OOS"})
            with self.assertRaisesRegex(ValueError,"digest"):
                r.verified_manifest(p,"0"*64)
            with self.assertRaisesRegex(ValueError,"version"):
                r.verified_manifest(p,r.sha(p))
            with self.assertRaises(FileExistsError):
                r.write_json(p,{"no":"overwrite"})

    def test_bar_gap_and_bad_ohlc(self):
        b=bars(300)
        r.validate_bars(b,r.T)
        x=b.copy();x[1,0]+=r.F
        with self.assertRaisesRegex(ValueError,"gap"):
            r.validate_bars(x,r.T)
        x=b.copy();x[1,2]=1
        with self.assertRaisesRegex(ValueError,"OHLC"):
            r.validate_bars(x,r.T)

    def test_event_match_cross_day_and_cost(self):
        # Alert at day 0's last bar; event at day 1's fifth bar.
        begin=288;stop=begin+90*r.D
        b=bars(stop+12)
        b[:,1:5]=100
        j=begin+287
        b[j+1:j+5,4]=100.1
        b[j+5,4]=101.1
        b[j+6:,1:5]=101.1
        # Entry after five minutes is row j+2 open, not reminder close.
        b[j+2,1]=100.1
        signals={"R15":(np.array([j]),np.array([1])),
                 "R9":(np.array([j]),np.array([-1])),
                 "R13":(np.array([j]),np.array([-1])),
                 "R14":(np.array([j]),np.array([-1]))}
        ledgers=r.outcomes(b,begin,stop,signals)
        a,x=ledgers["R15"]
        self.assertEqual(int(a.hit.sum()),1)
        self.assertEqual(int(x.hit.sum()),1)
        self.assertEqual(int(a.day.iloc[0]),275)
        self.assertEqual(int(x.loc[x.hit,"day"].iloc[0]),276)
        self.assertEqual(x.loc[x.hit,"hitLead"].iloc[0],25)
        self.assertAlmostEqual(a.net.iloc[0],(101.1/100.1-1)*10000-10*(1+101.1/100.1))
        self.assertFalse(ledgers["R9"][0].hit.iloc[0])
        report=r.analyze(ledgers,b,np.array([j]),{"R15":np.array([.5])},begin,stop)
        self.assertEqual(len(report["tests"]),5)
        self.assertTrue(all(t["status"]=="computed" for t in report["tests"]))
        # Day-resampling must permit undefined ratios for empty samples.
        self.assertLess(report["tests"][0]["valid"],9900)
        self.assertFalse(report["tests"][0]["passed"])
        report=r.analyze({"R15":ledgers["R15"]},b,np.array([j]),{},begin,stop)
        self.assertEqual(sum(t["passed"] is None for t in report["tests"]),4)
        self.assertIsNone(report["r9_retention_gate"])

    def test_one_to_one_and_earliest(self):
        b=bars(600)
        b[:,1:5]=100
        b[310,4]=101.1
        with patch.object(score,"A",288),patch.object(score,"N",len(b)):
            x=pd.DataFrame(dict(e=[310,311],d=[1,1],end=[101.1,101.1],first=[308,308],t=[1,2]))
            a=score.ledger(b,np.array([300,307]),np.array([1,1]))
            z=score.pairing(b,x,a)
            self.assertEqual(a.hit.tolist(),[True,True])
            self.assertEqual(z.hitLead.tolist(),[50.,20.])
            a=score.ledger(b,np.array([300]),np.array([1]))
            z=score.pairing(b,x,a)
            self.assertEqual(z.hit.tolist(),[True,False])

    def test_freeze_replay_and_future_mutation(self):
        # Training, calibration and 90 days from deterministic synthetic prices.
        j=90
        begin=j*r.D;stop=begin+90*r.D
        b=bars(stop+12)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            r.compiler(p)
            fixture(p,b,"bn")
            with r.working(p,len(b)):
                sigma,price,full,valid=sim.factors(b,"bn")
                model=r.fit_frozen(b[:begin],sigma[:begin],price[:begin],full[:begin],valid[:begin],j)
                self.assertLess(model["train_last_label"],(j-30)*r.D)
                self.assertLess(model["cal_last_label"],begin)
                a,ix,probs=r.replay(b,sigma,price,full,valid,model,begin,stop)
                self.assertTrue(all(np.diff(i).min()>6 for i,s in a.values() if len(i)>1))
                self.assertEqual(len(ix),90*r.D)
                ledgers=r.outcomes(b,begin,stop,a)
                result=r.analyze(ledgers,b,ix,probs,begin,stop)
                self.assertEqual(len(result["tests"]),5)
                self.assertEqual(len(result["segments"]["R15"]),3)
                self.assertEqual(result["direction"]["Neutral"]["brier"],.25)
                self.assertEqual(len(result["costs"]["R15"]),36)
                # Outcome changes cannot change feature vectors or alerts before cutoff.
                cut=begin+500
                alt=b.copy()
                alt[cut+1:,1:5]*=1.1
                alt[cut+1:,6]*=1.1
                alt[cut+1:,-2:]*=1.1
                fixture(p,alt,"bn")
                sv,pp,xx,ok=sim.factors(alt,"bn")
                np.testing.assert_array_equal(ok[:cut+1],valid[:cut+1])
                np.testing.assert_allclose(xx[:cut+1],full[:cut+1],equal_nan=True)
                aa,_,_=r.replay(alt,sv,pp,xx,ok,model,begin,cut+1)
                for name,(i,s) in a.items():
                    np.testing.assert_array_equal(aa[name][0],i[i<=cut])
                    np.testing.assert_array_equal(aa[name][1],s[i<=cut])

    def test_capture_and_legacy_provenance_guards(self):
        begin,stop=288,291
        base=r.T+np.arange(begin,stop)*r.F
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            records=[dict(venue=k,open_ms=t,ready_ms=t+r.F+offset)
                     for k in r.MARKETS for t,offset in zip(base,(0,90000,90001))]
            pd.DataFrame(records).to_csv(p/"capture.csv",index=False)
            np.testing.assert_array_equal(r.capture_mask(p/"capture.csv","bn",begin,stop),
                                          [True,True,False])
            records[0]["ready_ms"]=base[0]
            pd.DataFrame(records).to_csv(p/"capture.csv",index=False)
            with self.assertRaisesRegex(ValueError,"before close"):
                r.capture_mask(p/"capture.csv","bn",begin,stop)
            for k in r.MARKETS:
                for m in r.LEGACY:
                    (p/f"{k}-{m}.zip").write_bytes(f"synthetic {k} {m}".encode())
            lock=r.legacy_hashes(p)
            rows=[dict(venue=k,model=m,open_ms=t,recorded_ms=t+r.F+1,
                       side=side,artifact_sha256=lock[k][m])
                  for k in r.MARKETS for m in r.LEGACY
                  for t,side in zip(base,[1,0,0])]
            pd.DataFrame(rows).to_csv(p/"legacy.csv",index=False)
            a=r.legacy_signals(p/"legacy.csv","bn",begin,stop,lock)
            self.assertEqual(set(a),set(r.LEGACY))
            np.testing.assert_array_equal(a["R13"][0],[begin])
            rows[0]["artifact_sha256"]="0"*64
            pd.DataFrame(rows).to_csv(p/"legacy.csv",index=False)
            with self.assertRaisesRegex(ValueError,"artifact mismatch"):
                r.legacy_signals(p/"legacy.csv","bn",begin,stop,lock)

    def test_two_exchange_all_ten_positive_control(self):
        # Controlled synthetic daily statistics: a pass here verifies the
        # decision rule, not any claim about market performance.
        n=90
        day=np.arange(275,365)
        begin=288;stop=begin+n*r.D
        b=bars(stop+12)
        b[:,1:5]=100.
        all_i=[]
        for j in range(n):
            i=begin+j*r.D+40
            b[i+4,4]=101.1
            b[i+5:i+13,4]=101.1
            all_i.append(i)
            q=i+100
            b[q+4,4]=98.9
            b[q+5:q+13,4]=98.9
            all_i.append(q)
        i=np.array(all_i)
        sides=np.tile([1,-1],n)
        signals={"R15":(i,sides),**{m:(i,-sides) for m in r.LEGACY}}
        l=r.outcomes(b,begin,stop,signals)
        for k in r.MARKETS:
            out=r.analyze(l,b,i,{},begin,stop)
            self.assertEqual(len(out["tests"]),5)
            self.assertTrue(all(t["passed"] and t["valid"]==10000 for t in out["tests"]),k)
            self.assertTrue(out["segment_gate"])

    def test_okx_replay_90_days(self):
        j=275;begin=j*r.D;stop=begin+90*r.D
        b=bars(stop+12,"okx")
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);fixture(p,b,"okx");r.compiler(p)
            with r.working(p,len(b)):
                sv,pp,xx,ok=sim.factors(b,"okx")
                model=r.fit_frozen(b[:begin],sv[:begin],pp[:begin],xx[:begin],ok[:begin],j)
                sig,ix,probs=r.replay(b,sv,pp,xx,ok,model,begin,stop)
                self.assertEqual(len(ix),90*r.D)
                report=r.analyze(r.outcomes(b,begin,stop,sig),b,ix,probs,begin,stop)
                self.assertEqual(len(report["segments"]["R15"]),3)
                self.assertEqual(len(report["tests"]),5)

    def test_okx_integrity_masks_bad_trade_ids(self):
        n=185*r.D+300
        b=bars(n,"okx")
        with tempfile.TemporaryDirectory() as td:
            p=Path(td);fixture(p,b,"okx")
            with r.working(p,n):
                _,_,_,valid=sim.factors(b,"okx")
                self.assertTrue(valid[-1])
                with np.load(p/"okx-minute.npz") as f:
                    a=f["a"]
                a[-1,2,1]+=5
                np.savez(p/"okx-minute.npz",a=a)
                _,_,_,v=sim.factors(b,"okx")
                self.assertFalse(v[-1])


if __name__=="__main__":
    unittest.main(verbosity=2)
