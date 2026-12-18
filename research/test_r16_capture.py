"""Deterministic synthetic fixtures only; no network or real trading."""
import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import r16_capture as c
import oos_r16 as r

T=c.ARCHIVE_END
F=c.F
M=c.M


def bn_candle(t,step=F,qty=5):
    return [t,"100","100","100","100",str(qty),t+step-1,str(qty*100),1,
            str(qty*.5),str(qty*50),0]


def ok_candle(t):
    return [str(t),"100","100","100","100","500","5","500","1"]


def trade(t,i,source="0",side="buy"):
    return dict(instId=c.INST,tradeId=str(i),ts=str(t),px="100",sz="100",
                side=side,source=source)


def trades(t,i=100):
    return [trade(t+j*M,i+j,source="1" if j==0 else "0",
                  side="buy" if j%2==0 else "sell") for j in range(5)]


def book(ts):
    return {"T":ts,"E":ts,"lastUpdateId":1,
            "bids":[["99.99","2"],["99.8","3"],["99.1","4"],["98","5"]],
            "asks":[["100.01","2"],["100.2","3"],["100.9","4"],["102","5"]]}


def put_obj(store,kind,t,data,receipt):
    return store.put(kind,t,"synthetic-test-only",json.dumps(data),received=receipt)


def put_fixture(store,t,i,*,missing_depth=False,late=False,missing_trade=False):
    stamp=t+F+1000
    put_obj(store,"bn-5m",t,[bn_candle(t)],stamp)
    put_obj(store,"bn-1m",t,[bn_candle(t+j*M,M,1) for j in range(5)],stamp)
    for k in ("bn-index","bn-mark"):
        put_obj(store,k,t,[bn_candle(t)],stamp)
    put_obj(store,"okx-5m",t,{"code":"0","data":[ok_candle(t)]},stamp)
    for k in ("okx-index","okx-mark"):
        put_obj(store,k,t,{"code":"0","data":[[str(t),"100","100","100","100","1"]]},stamp)
    ts=trades(t,1000+5*i)
    if missing_trade:
        ts.pop(2)
    frames=[dict(received_ms=(t+F+100_000 if late else int(x["ts"])+100),
                 text=json.dumps({"arg":{"channel":"trades-all","instId":c.INST},"data":[x]}))
            for x in ts]
    store.put("okx-trades-live",t,"synthetic-test-only",frames,
              received=t+F+100_000 if late else stamp)
    for j in range(10):
        if missing_depth and j==8:
            continue
        tick=t+j*30_000+2000
        put_obj(store,"bn-depth-live",t,book(tick),tick+300)
    for venue in ("bn","okx"):
        before=t+F+1100
        after=t+F+1300
        server=(before+after)//2
        raw={"serverTime":server} if venue=="bn" else {"data":[{"ts":str(server)}]}
        store.put(venue+"-clock",t,"synthetic-test-only",
                  dict(raw=json.dumps(raw),before=before,server=server,rtt=200,offset=0),
                  received=after)


class CollectorTests(unittest.TestCase):
    def test_archive_epoch_and_90_day_grid(self):
        self.assertEqual(c.utc_day(T),"2026-12-16")
        self.assertEqual((90*c.DAY)//F,25920)
        self.assertEqual((90*c.DAY+12*F)//F,25932)

    def test_bands_full_and_truncated(self):
        x=book(T)
        self.assertEqual(c.snapshot_bands(x),[5,9,5,9])
        x["asks"].pop()
        with self.assertRaisesRegex(ValueError,"truncated"):
            c.snapshot_bands(x)

    def test_depth_medians_slot_gap_and_conflict(self):
        z=[[T+j*30_000+2000,j+1,2*(j+1),j+2,2*(j+2)] for j in range(10)]
        m,d=c.depth_aggregate(z,T)
        np.testing.assert_allclose(m[3:],[5.5,6.5,11,13,28,10])
        np.testing.assert_allclose(d,[2,3,3,62,9,10,3,272])
        with self.assertRaisesRegex(ValueError,"incomplete"):
            c.depth_aggregate(z[:-1],T)
        with self.assertRaisesRegex(ValueError,"conflicting"):
            c.depth_aggregate(z+[z[0][:1]+[100,100,100,100]],T)
        m2,d2=c.depth_aggregate(z[:3]+z[6:],T,False)
        self.assertEqual(m2[-1],7)
        np.testing.assert_array_equal(d2,d)
        _,d3=c.depth_aggregate(z[:2],T,False)
        self.assertTrue(np.isnan(d3[4:]).all())

    def test_trade_ids_dedup_sides_and_one_btc(self):
        x=trades(T)
        b=np.array([T,100,100,100,100,5,500,100,100])
        a=c.aggregate_trades(x+x,T,b)
        np.testing.assert_array_equal(a[:,1],[100,101,102,103,104])
        np.testing.assert_array_equal(a[:,8],[1,0,1,0,1])
        np.testing.assert_array_equal(a[:,9],[1,0,1,0,1])
        np.testing.assert_array_equal(a[:,10],[0,1,0,1,0])
        np.testing.assert_array_equal(a[:,11],[1,0,0,0,0])
        with self.assertRaisesRegex(ValueError,"ID gap"):
            c.aggregate_trades(x[:2]+x[3:],T,b)
        with self.assertRaisesRegex(ValueError,"conflicting"):
            c.aggregate_trades(x+[dict(x[0],px="101")],T,b)
        with self.assertRaisesRegex(ValueError,"mismatch"):
            c.aggregate_trades(x,T,np.array([T,100,100,100,100,4,500,100,100]))

    def test_source_multiplier_and_id_precision(self):
        self.assertEqual(c.trade_tuple(trade(T,1))[3],1.0)
        with self.assertRaisesRegex(ValueError,"wrong"):
            c.trade_tuple(dict(trade(T,1),instId="BTC-USD-SWAP"))
        with self.assertRaisesRegex(ValueError,"bad"):
            c.trade_tuple(trade(T,2**53))

    def test_ready_conservative_90_seconds(self):
        close=T+F
        self.assertEqual(c.ready(T,[close+89_000],close+1000),close+90_000)
        self.assertGreater(c.ready(T,[close+89_001],close+1000),close+90_000)
        self.assertIsNone(c.ready(T,[close,None],close+1000))
        self.assertIsNone(c.ready(T,[close],None))
        self.assertGreater(c.ready(T,[close+c.DAY],close+1000),close+90_000)

    def test_seal_lock_no_clobber_and_tamper(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch.object(c,"now",return_value=T+10):
                with c.Store(root) as st:
                    p=st.put("event",T,"synthetic",{"test":1})
                    with self.assertRaises(BlockingIOError):
                        c.Store(root)
                    st.seal()
                    self.assertFalse((p.parent/"manifest.json").exists())
            with patch.object(c,"now",return_value=T+c.DAY+10):
                with c.Store(root) as st:
                    st.seal()
            manifest=p.parent/"manifest.json"
            anchors=root/"anchors.json"
            anchors.write_text(json.dumps({c.utc_day(T):c.digest(manifest)}))
            ix=c.verify_days(root,anchors)
            self.assertEqual(len(list(c.records(ix,"event",T))),1)
            with patch.object(c,"now",return_value=T+20):
                with c.Store(root) as st:
                    with self.assertRaisesRegex(ValueError,"sealed"):
                        st.put("event",T,"synthetic",{})
            p.write_bytes(p.read_bytes()+b"tamper")
            with self.assertRaisesRegex(ValueError,"changed"):
                c.verify_days(root,anchors)

    def test_anchor_set_and_missing_artifact(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            with patch.object(c,"now",return_value=T+10):
                with c.Store(root) as st:
                    p=st.put("bn-depth-archive",T,"synthetic",{"rows":[],"artifact":"unknown.zip",
                                                               "artifact_sha256":"0"*64})
            with patch.object(c,"now",return_value=T+c.DAY):
                with c.Store(root) as st:st.seal()
            anchors=root/"anchors.json"
            anchors.write_text("{}")
            with self.assertRaisesRegex(ValueError,"anchor"):
                c.verify_days(root,anchors)
            anchors.write_text(json.dumps({c.utc_day(T):c.digest(p.parent/"manifest.json")}))
            ix=c.verify_days(root,anchors)
            with self.assertRaisesRegex(ValueError,"missing artifact"):
                list(c.records(ix,"bn-depth-archive",T))

    def test_recovery_short_id_gap_and_late_receipt(self):
        with tempfile.TemporaryDirectory() as td:
            stamp=T+F+100_000
            payload={"code":"0","data":[trade(T+2*M,102),trade(T+M,101)]}
            with patch.object(c,"now",return_value=stamp),c.Store(td) as st:
                with patch.object(c,"request",return_value=("synthetic",json.dumps(payload).encode(),stamp)):
                    c.recover_trades(st,100,103)
                ix=c.local_index(td,T)
                rec=list(c.records(ix,"okx-trades-recovery",T))[0]
                self.assertEqual(rec["received_ms"],stamp)
                self.assertEqual(json.loads(rec["data"]),payload)
                with patch.object(c,"request") as req:
                    c.recover_trades(st,100,5000)
                    req.assert_not_called()

    def test_recovery_union_and_clock(self):
        with tempfile.TemporaryDirectory() as td:
            stamp=T+F+100_000
            with patch.object(c,"now",return_value=stamp),c.Store(td) as st:
                put_fixture(st,T,0,missing_trade=True)
                b,_=c.okx_base(c.local_index(td,T),T)
                a,at=c.okx_trades(c.local_index(td,T),T,b)
                self.assertTrue(np.isnan(a).all())
                self.assertIsNone(at)
                put_obj(st,"okx-trades-recovery",T,{"code":"0","data":[trades(T,1000)[2]]},stamp)
                a,at=c.okx_trades(c.local_index(td,T),T,b)
                self.assertTrue(np.isfinite(a).all())
                self.assertEqual(at,stamp)
                clk=c.clock_ok(c.local_index(td,T),"okx",T)
                self.assertEqual(clk,T+F+1300)
                self.assertGreater(c.ready(T,[at],clk),T+F+90000)

    def test_missing_bn_minute_and_conflict_fail_closed(self):
        with tempfile.TemporaryDirectory() as td:
            with patch.object(c,"now",return_value=T+F+2000),c.Store(td) as st:
                put_obj(st,"bn-5m",T,[bn_candle(T)],T+F+1000)
                with self.assertRaisesRegex(ValueError,"bn-1m"):
                    c.bn_base(c.local_index(td,T),T)
                put_obj(st,"bn-5m",T,[bn_candle(T,qty=6)],T+F+1100)
                with self.assertRaisesRegex(ValueError,"conflicting"):
                    c.bn_base(c.local_index(td,T),T)

    def test_policy_is_pre_start_and_hash_bound(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)
            f=p/"freeze.json"
            f.write_text(json.dumps(dict(version="R16-OOS",start_ms=T,end_ms=T+90*c.DAY,
                                         archive_end_ms=T,frozen_at_ms=T-1000)))
            with patch.object(c,"now",return_value=T-500):
                c.create_policy(p/"policy.json",T,f,c.digest(f),False)
            pol=c.load_policy(p/"policy.json",c.digest(p/"policy.json"),f,c.digest(f))
            self.assertFalse(pol["accept_live_depth"])
            with self.assertRaisesRegex(ValueError,"hash mismatch"):
                c.load_policy(p/"policy.json","0"*64,f,c.digest(f))
            with patch.object(c,"now",return_value=T):
                with self.assertRaisesRegex(ValueError,"future"):
                    c.create_policy(p/"late.json",T,f,c.digest(f),True)

    def test_conversion_original_verifier_input(self):
        # Shrink a synthetic test day to four bars: production CLI is fixed
        # to 90 real UTC days. Use the actual verifier's binary/capture parsers.
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/"raw";out=Path(td)/"future"
            synthetic_day=4*F
            stamp=T+16*F+200_000
            with patch.object(c,"now",return_value=stamp),c.Store(root) as st:
                put_obj(st,"okx-instrument",0,{"code":"0","data":[dict(instId=c.INST,
                        ctValCcy="BTC",ctVal="0.01",ctMult="1",ctType="linear")]},T-1000)
                for i in range(16):
                    put_fixture(st,T+i*F,i,missing_depth=i==1,late=i==2)
            with patch.object(c,"now",return_value=T+c.DAY+1),c.Store(root) as st:
                st.seal()
            d=next((root/"raw").iterdir())
            anchors=Path(td)/"anchors.json"
            anchors.write_text(json.dumps({d.name:c.digest(d/"manifest.json")}))
            with patch.object(c,"now",return_value=T+c.DAY+2),patch.object(c,"DAY",synthetic_day):
                c.convert(root,anchors,T,out,True,sample_days=1)
                with self.assertRaisesRegex(ValueError,"exists"):
                    c.convert(root,anchors,T,out,True,sample_days=1)
            self.assertEqual(r.read_bars(out/"binance.bin","bn",T,16).shape,(16,10))
            self.assertEqual(r.read_bars(out/"okx.bin","okx",T,16).shape,(16,9))
            with np.load(out/"minute.npz") as f:
                self.assertEqual(set(f.files),{"v","buy","c"})
                self.assertEqual(f["v"].shape,(16,5))
            with np.load(out/"okx-minute.npz") as f:
                self.assertEqual(f["a"].shape,(16,5,12))
            self.assertEqual(list(pd.read_csv(out/"micro.csv").columns),c.MICRO)
            self.assertEqual(list(pd.read_csv(out/"depth.csv").columns),c.DEPTH)
            begin=(T-r.T)//F
            np.testing.assert_array_equal(r.capture_mask(out/"capture.csv","bn",begin,begin+4),
                                          [True,False,True,True])
            np.testing.assert_array_equal(r.capture_mask(out/"capture.csv","okx",begin,begin+4),
                                          [True,True,False,True])
            p2=Path(td)/"archive-only"
            with patch.object(c,"now",return_value=T+c.DAY+2),patch.object(c,"DAY",synthetic_day):
                c.convert(root,anchors,T,p2,False,sample_days=1)
            self.assertFalse(r.capture_mask(p2/"capture.csv","bn",begin,begin+4).any())


if __name__=="__main__":
    unittest.main(verbosity=2)
