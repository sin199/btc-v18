import copy
from pathlib import Path
import tempfile
import unittest

from core import canonical, digest, put, write_rows, DAY
import data
import evaluate as legacy
from warning.cli import evaluate, normalize, config
from warning.board import board, group_key, load_result
from warning.score import (F, MINUTE, Policy, classify, path, minute_groups, event_pool, evaluate_venue,
                           greedy, maximum_count, schedule, receipt)

S = 12*F
VENUE = "bn"


def candle(o=100., h=None, l=None, c=None, v=1.):
    c = o if c is None else c
    return dict(o=o,h=max(o,c) if h is None else h,l=min(o,c) if l is None else l,c=c,v=v)


def bars(n=60):
    return {t:candle() for t in range(0,n*F,F)}


def event_bars():
    b=bars()
    b[S+4*F]=candle(h=100.3,c=100.3)
    b[S+8*F]=candle(h=100.6,c=100.6)
    b[S+12*F]=candle(h=101.1,c=101.1)
    return b


def call(t, alert=True, direction=0, **kw):
    return dict(t=t,venue=VENUE,status="ready",alert=alert,directions={"D":direction},asof_ms=t+F,**kw)


def minute_rows(t, first=2, both=False):
    x=[]
    for j in range(5):
        z=candle(h=100.3 if j==first else 100.,l=99.7 if both and j==first else 100.,
                 c=100. if j<4 else 100.1)
        if j==4: z["h"]=max(z["h"],z["c"])
        x.append(dict(venue=VENUE,bar_ms=t,t=t+j*MINUTE,**z))
    return x


class WarningTests(unittest.TestCase):
    def test_first_touch_not_expansion_time(self):
        b=bars();b[S+2*F]=candle(h=100.25);b[S+11*F]=candle(c=100.5)
        p=path(b,VENUE,S)
        self.assertEqual(p["lower_ms"],S+2*F)
        self.assertEqual(p["expansion_close_ms"],S+12*F)
        self.assertEqual(classify(p,S+F+15000,Policy()),"fast")

    def test_threshold_and_delay_boundaries(self):
        b=bars();b[S+3*F]=candle(h=100.25);b[S+12*F]=candle(c=100.5)
        p=path(b,VENUE,S)
        self.assertEqual(classify(p,S+F,Policy(delay_ms=0)),"early")
        self.assertEqual(classify(p,S+F+15000,Policy()),"uncertain")
        self.assertEqual(classify(p,S+F+89000,Policy(delay_ms=89000)),"uncertain")
        self.assertEqual(classify(p,S+F+90000,Policy(delay_ms=90000)),"expired")
        self.assertEqual(classify(path(b,VENUE,S,closes=True),S+F+15000,Policy()),"early")
        # Upper exactly equals threshold: uncertainty, not guaranteed fast or early.
        b[S+3*F]=candle();b[S+2*F]=candle(h=100.3)
        self.assertEqual(classify(path(b,VENUE,S),S+F,Policy(delay_ms=0)),"uncertain")

    def test_minute_refinement_and_fallback(self):
        b=bars();t=S+3*F;b[t]=candle(h=100.3,c=100.1);b[S+12*F]=candle(c=100.5)
        x=minute_rows(t);m=minute_groups(x)
        p=path(b,VENUE,S,m)
        self.assertEqual((p["resolution"],p["lower_ms"]),( "1m",t+2*MINUTE))
        self.assertEqual(classify(p,S+F+15000,Policy()),"early")
        self.assertEqual(path(b,VENUE,S,minute_groups(x[:-1]))["refinement"],"incomplete")
        x[2]["h"]=100.4
        p=path(b,VENUE,S,minute_groups(x))
        self.assertEqual(p["refinement"],"ohlc_mismatch")
        self.assertEqual(classify(p,S+F+15000,Policy()),"uncertain")

    def test_same_minute_double_touch_unknown(self):
        b=bars();t=S+3*F;b[t]=candle(h=100.3,l=99.7,c=100.1);b[S+12*F]=candle(c=100.5)
        p=path(b,VENUE,S,minute_groups(minute_rows(t,both=True)))
        self.assertEqual((p["resolution"],p["first_side"]),("1m",0))
        self.assertEqual(classify(p,S+F+15000,Policy()),"both")

    def test_double_touch_resolved_order(self):
        b=bars();t=S+3*F;b[t]=candle(h=100.3,l=99.7,c=100.1);b[S+12*F]=candle(c=100.5)
        x=minute_rows(t,first=2);x[4]["l"]=99.7
        self.assertEqual(classify(path(b,VENUE,S,minute_groups(x)),S+F+15000,Policy()),"early")
        x[1]["l"]=99.7
        self.assertEqual(classify(path(b,VENUE,S,minute_groups(x)),S+F+15000,Policy()),"reversal")

    def test_reversal_small_quiet_gap_and_zero_volume(self):
        b=bars();self.assertEqual(classify(path(b,VENUE,S),S+F,Policy()),"quiet")
        b[S+4*F]=candle(l=99.7)
        self.assertEqual(classify(path(b,VENUE,S),S+F,Policy()),"small")
        b[S+12*F]=candle(c=100.5)
        self.assertEqual(classify(path(b,VENUE,S),S+F,Policy()),"reversal")
        b[S+11*F]["v"]=0
        self.assertEqual(classify(path(b,VENUE,S),S+F,Policy()),"missing")
        del b[S+11*F]
        self.assertEqual(classify(path(b,VENUE,S),S+F,Policy()),"missing")

    def test_direction_independent_event_pairing(self):
        b=event_bars()
        results=[evaluate_venue(b,{S:call(S,direction=s)},VENUE,S,S+24*F,Policy(),{},["D"])
                 for s in (1,-1,0)]
        self.assertEqual([r["timing"]["hits"] for r in results],[1,1,1])
        self.assertEqual(results[0]["timing"],results[1]["timing"])
        self.assertEqual(results[1]["timing"],results[2]["timing"])
        self.assertEqual([r["direction"]["matched_event"]["D"]["right"] for r in results],[1,0,0])
        self.assertEqual(results[2]["direction"]["matched_event"]["D"]["abstain"],1)
        self.assertEqual(results[0]["timing"]["events"],1)
        self.assertEqual(results[0]["window"]["counts"],{"early":1})

    def test_silence_keeps_market_denominator(self):
        r=evaluate_venue(event_bars(),{S:call(S,False,1)},VENUE,S,S+24*F,Policy(),{},["D"])
        self.assertEqual((r["timing"]["alerts"],r["timing"]["events"],r["timing"]["missed"]),(0,1,1))
        self.assertIsNone(r["timing"]["precision"])

    def test_possible_ceiling_not_hit(self):
        b=event_bars();b[S+4*F]["l"]=99.7
        r=evaluate_venue(b,{S:call(S)},VENUE,S,S+24*F,Policy(),{},["D"])
        self.assertEqual((r["timing"]["hits"],r["timing"]["possible_ceiling"]),(0,1))
        self.assertEqual(r["window"]["counts"],{"both":1})

    def test_matching_maximum(self):
        g={1:[10,20],2:[10]}
        self.assertEqual(greedy(g),{1:10});self.assertEqual(maximum_count(g),2)
        self.assertEqual(maximum_count({1:[],2:[]}),0)
        self.assertEqual(maximum_count({1:[10],2:[10]}),1)

    def test_maximum_against_exhaustive_small_graphs(self):
        from itertools import product
        def search(g, es, used):
            if not es:
                return 0
            e,*rest=es
            return max([search(g,rest,used)]+[1+search(g,rest,used|{t}) for t in g[e] if t not in used])
        for flags in product((False,True), repeat=9):
            g={e:[t for t in range(3) if flags[e*3+t]] for e in range(3)}
            self.assertEqual(maximum_count(g),search(g,list(g),set()),g)

    def test_event_universe_legacy_and_missing_endpoint(self):
        b=event_bars()
        e,missing=event_pool(b,VENUE,S,S+24*F,{})
        self.assertEqual([(x["t"],x["side"]) for x in e],[(x["t"],x["side"]) for x in legacy.events(b,S+12*F,S+24*F)])
        self.assertEqual(missing,[])
        del b[0]
        self.assertIn(S+12*F,event_pool(b,VENUE,S,S+24*F,{})[1])

    def test_budget_cooldown_across_day(self):
        t=DAY-F;grid=range(t,t+9*F,F);b={i:candle() for i in grid}
        rows={i:call(i) for i in grid}
        r=schedule(grid,rows,b,Policy())
        self.assertEqual([x["state"] for x in r],["accepted"]+["cooldown"]*6+["accepted","cooldown"])
        # Same block, cooldown disabled: cap still applies.
        r=schedule(grid,rows,b,Policy(cooldown_bars=0))
        self.assertEqual([x["state"] for x in r],["accepted","accepted"]+["budget"]*7)

    def test_receipt_provenance_and_expiry(self):
        row=call(S);b=candle()
        self.assertEqual(receipt(row,Policy(),b),S+F+15000)
        row["asof_ms"]=S+F+60000
        self.assertIsNone(receipt(row,Policy(),b))
        row["received_ms"]=S+F+89000
        p=Policy(receipt_mode="recorded",delay_ms=0)
        self.assertEqual(receipt(row,p,b),S+F+89000)
        row["recorded_ms"]=S+F+90000
        self.assertIsNone(receipt(row,p,b))

    def test_budget_consumed_even_censored(self):
        b=event_bars();del b[S]
        r=evaluate_venue(b,{S:call(S),S+F:call(S+F)},VENUE,S,S+24*F,
                         Policy(cooldown_bars=0),{},["D"])
        self.assertEqual((r["timing"]["alerts"],r["quality"]["suppressed_budget"]),(1,1))
        self.assertEqual(r["window"]["counts"],{"unavailable":1})

    def test_invalid_inputs(self):
        row=call(S)
        sp={"venues":[VENUE],"start":S,"end":S+24*F,"heads":["D"]}
        for invalid in (dict(row,alert=1),dict(row,directions={"D":True}),dict(row,asof_ms=S),
                        dict(row,status="missing"),dict(row,t=S+13*F)):
            with self.assertRaises(ValueError):normalize([invalid],sp)
        with self.assertRaises(ValueError):normalize([row,row],sp)
        with self.assertRaises(ValueError):Policy(per_block=0)
        m=minute_rows(S)
        with self.assertRaises(ValueError):minute_groups(m+m)

    def test_legacy_adapter_no_policy_change(self):
        import registry
        from test_lab import fixtures, spec as legacy_spec
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); start=DAY
            m=data.snapshot(root/"data",fixtures(start,1))
            old=legacy_spec(start,start+DAY,m["dataset_id"])
            old["venues"]=[VENUE]
            reg=registry.register(root/"lab",old,Path(__file__).resolve().parents[1]/"models/momentum")
            before=registry.open_registration(reg)
            cfg={k:old[k] for k in ("experiment_id","participant","model_id","mode","dataset_id","start","end","venues")}
            cfg.update(heads=["legacy"],policy={"delay_ms":60000})
            put(root/"spec",cfg)
            # Synthetic historical Lab receipts, with the existing runner's T+60 as-of stamp.
            ds=[dict(t=t,venue=VENUE,status="ready",side=1 if t==start else 0,
                     asof_ms=t+F+60000,registration_id=before["registration_id"])
                for t in range(start,start+DAY,F)]
            write_rows(root/"decisions",ds)
            res=evaluate(root/"spec",root/"data",root/"decisions",root/"output",
                         legacy_registration=reg)
            self.assertEqual(res["input_protocol"],"legacy-side-coupled")
            self.assertEqual(res["venues"][VENUE]["timing"]["alerts"],1)
            self.assertEqual(res["venues"][VENUE]["quality"]["receivable"],276)
            self.assertEqual(registry.open_registration(reg),before)
            original=legacy.evaluate(reg,root/"data",root/"decisions",root/"old-result")
            self.assertEqual(original["schema"],"btc-lab/v1")
            with self.assertRaises(ValueError):load_result(root/"old-result")

    def test_recorded_delay_and_observed_manifest(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); dataset=root/"data";dataset.mkdir()
            put(dataset/"manifest.json",{"kinds":["observed"]})
            cfg=dict(experiment_id="a",participant="x",model_id="clock",mode="historical",
                     dataset_id="a"*64,start=S,end=S+24*F,venues=[VENUE],heads=[],
                     policy={"receipt_mode":"recorded","delay_ms":0})
            put(root/"spec",cfg)
            with self.assertRaisesRegex(ValueError,"observed/prospective"):
                evaluate(root/"spec",dataset,root/"nonexistent",root/"bad")
            b=event_bars()
            x=evaluate_venue(b,{S:call(S,received_ms=S+F+90000)},VENUE,S,S+24*F,
                             Policy(receipt_mode="recorded",delay_ms=0),{},["D"])
            self.assertEqual(x["window"]["counts"],{"expired":1})
            self.assertEqual(x["timing"]["alert_states"],{"expired":1})
            self.assertEqual(x["timing"]["hits"],0)

    def test_offline_cli_and_board(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);b=event_bars()
            rows=[dict(r,venue=VENUE,t=t,q=r["v"]*r["o"],index=r["c"],mark=r["c"],
                       source_sha="a"*64,kind="fixture",available_ms=t+F) for t,r in b.items()]
            m=data.snapshot(root/"data",rows)
            cfg=dict(experiment_id="a",participant="alice",model_id="clock",mode="historical",
                     dataset_id=m["dataset_id"],start=S,end=S+24*F,venues=[VENUE],
                     heads=["D"],policy={})
            put(root/"spec",cfg)
            decisions=[call(t,alert=t==S,direction=0) for t in range(S,S+12*F,F)]
            write_rows(root/"decisions",decisions)
            a=evaluate(root/"spec",root/"data",root/"decisions",root/"a")
            b=evaluate(root/"spec",root/"data",root/"decisions",root/"a2")
            self.assertEqual((root/"a").read_bytes(),(root/"a2").read_bytes())
            self.assertEqual(load_result(root/"a"),a)
            self.assertEqual(a["status"],"FIXTURE_ONLY")
            br=board([a]);row=next(iter(br["groups"].values()))[0]
            self.assertIsNone(row["rank"]);self.assertEqual(row["status"],"FIXTURE_ONLY")
            with self.assertRaises(ValueError):board([a,b])
            other=copy.deepcopy(a);other["spec"]["experiment_id"]="b";other["venues"][VENUE]["timing"]["alerts"]=2
            other["result_id"]=digest(canonical({k:v for k,v in other.items() if k!="result_id"}))
            rr=next(iter(board([a,other])["groups"].values()))
            self.assertNotEqual(rr[0]["equal_burden_group"],rr[1]["equal_burden_group"])
            other["policy"]["delay_ms"]=89000
            self.assertNotEqual(group_key(a),group_key(other))
            with self.assertRaises(FileExistsError):evaluate(root/"spec",root/"data",root/"decisions",root/"a")
            changed=copy.deepcopy(a);changed["status"]="HISTORICAL_ONLY";put(root/"changed",changed)
            with self.assertRaises(ValueError):load_result(root/"changed")
            put(root/"legacy",{"schema":"btc-lab/v1"})
            with self.assertRaises(ValueError):load_result(root/"legacy")
            with self.assertRaises(ValueError):config(dict(cfg,mode="prospective"))
            put(root/"observed",dict(cfg,mode="prospective"))
            with self.assertRaises(ValueError):evaluate(root/"observed",root/"nonexistent",root/"decisions",root/"bad")


if __name__=="__main__":
    unittest.main(verbosity=2)
