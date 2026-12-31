"""Foreground-only Tk observation. Two public read-only feeds, no orders.

Run with Python 3.12 in a graphical session, using a new ledger directory.
Closing the window stops new predictions and all collection in this process.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import json
import os
import tempfile
from functools import lru_cache
from pathlib import Path
import time

import numpy as np

import baselines
from feeds import _fetch, _integer, _now, _one, _require, _trade, load_bars, settlement, SYMBOL
import v23q as q

ISSUE_WINDOW = 90_000
START_FRESH = 5_000
DUE_GRACE = 15_000


@dataclass(frozen=True)
class ExchangeClock:
    server: int
    wall: int
    mono: int
    rtt: int

    def now(self):
        elapsed = (time.monotonic_ns() - self.mono)//1_000_000
        if not 0 <= elapsed <= 90_000 or abs(_now()-self.wall-elapsed) > 300:
            raise ValueError("exchange clock expired")
        return self.server + self.rtt//2 + elapsed


def exchange_clock(venue):
    start = time.monotonic_ns()
    local = _now()
    data, received = _fetch(venue, "public/time" if venue == "okx" else "v1/time")
    now = time.monotonic_ns()
    stamp = _integer(_one(data)["ts"] if venue == "okx" else data["serverTime"])
    rtt = (now-start)//1_000_000
    _require(0 <= rtt <= 2000 and local-2000 <= stamp <= received+2000 and
             abs(received-local-rtt) <= 200, "unreliable exchange clock")
    return ExchangeClock(stamp,received,now,rtt)


def latest_trade(venue, clock):
    if venue == "okx":
        data, _ = _fetch(venue, "market/trades", instId=SYMBOL[venue], limit=1)
    else:
        data, _ = _fetch(venue, "v1/trades", symbol=SYMBOL[venue], limit=1)
    trade_id, t, price = _trade(venue,_one(data))
    _require(0 <= clock.now()-t <= START_FRESH, "stale quote")
    return dict(venue=venue,trade_id=trade_id,t=t,price=price)


def exclusive(path, payload):
    """Publish a complete JSON original exactly once, even across processes."""
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".capture-")
    try:
        with os.fdopen(fd,"w") as stream:
            json.dump(payload,stream,allow_nan=False,sort_keys=True,separators=(",",":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary,path)
    finally:
        os.unlink(temporary)


def assess(venue, weights, digest):
    clock=exchange_clock(venue)
    b=load_bars(venue)
    t=int(b.t.iloc[-1])
    if not 0 <= clock.now()-t < ISSUE_WINDOW:
        raise ValueError("outside 90-second issue window")
    quote=latest_trade(venue,clock)
    calls,state=forecast(venue,b,quote,weights)
    original=dict(version=weights["version"],venue=venue,bar=t,state=state,
                  model_sha256=digest,prior_quote=quote,closed_candles=b.to_dict("records"),
                  prepared_at=clock.now(), calls=calls)
    return original, clock


def forecast(venue,bars,quote,weights):
    f,state=q.features(bars)
    i=np.array([len(bars)-1])
    x=f.to_numpy()[i]
    if list(f)!=weights["features"]:
        raise ValueError("wrong features")
    a,d,l,g=baselines.predictions(venue,bars,i,origin=quote)
    calls=[]
    prev=float(bars.close.iloc[-13])
    trend=int(np.sign(bars.close.iloc[-1]-prev))
    for j,h in enumerate(q.HORIZONS):
        bundle=weights["bundles"][str(h)]
        head=bundle["heads"][bundle["selected"]]
        sigma=np.asarray(f.ewvol.iloc[-1:])*np.sqrt(h//5)
        p,ev,interval,up,down,inner,outer=q.distribution(bundle,head,x,sigma)
        fixed,gate,independent=q.decisions(bundle,ev,l[:,j])
        calls.append(dict(h=h,g2=int(g[0,j]),d1=int(a[0,j]),d6=int(d[0,j]),l1=int(l[0,j]),
                          trend=trend,fade=-trend,q_l1=int(fixed[0]),q_gate=int(gate[0]),
                          q_all=int(independent[0]),p=p[0].tolist(),prob_up=float(up[0]),
                          prob_down=float(down[0]),forecast_bp=interval[0].tolist(),
                          inner_bp=float(inner[0]),outer_bp=float(outer[0]),
                          expected_bp=float(ev[0]),expected_long_net_bp=float(ev[0]-q.COST),
                          expected_short_net_bp=float(-ev[0]-q.COST)))
    return calls,state[-1]


def first_visible(original, clock, receipt, path):
    t, quote=original["bar"],original["prior_quote"]
    if (quote["venue"]!=original["venue"] or not t<=quote["t"]<=receipt or
            receipt-quote["t"]>START_FRESH or not t<=original["prepared_at"]<=receipt<t+ISSUE_WINDOW or
            abs(clock.now()-receipt)>1500):
        raise ValueError("late or stale display; issue cancelled")
    data=dict(**original,first_visible_at=receipt,clock=vars(clock),
              receipt_type="Tk unoccluded focused update receipt")
    exclusive(path,data)
    return data


def matched(venue, due):
    value=settlement(venue,due)
    if value is None:
        return None
    if (not value["previous_t"] < due <= value["t"] <= due+DUE_GRACE or
            value["previous_trade_id"]+1 != value["trade_id"] or value["price"]<=0):
        raise ValueError("non-adjacent outcome")
    return dict(venue=venue,**value)


def settle_one(issued, path, now, trade):
    start=issued["first_visible_at"]
    venue=issued["venue"]
    if now<start:
        return
    origin_path=path.with_suffix(".start.json")
    if not origin_path.exists():
        source=trade(venue,start)
        if source:
            exclusive(origin_path,dict(issue_sha256=q.digest(path),origin=source))
    if not origin_path.exists():
        return
    stored=json.loads(origin_path.read_text())
    if stored["issue_sha256"]!=q.digest(path):
        raise ValueError("receipt was changed")
    origin=stored["origin"]
    for call in issued["calls"]:
        h=call["h"]
        due=start+h*60_000
        target=path.with_suffix(f".{h}m.json")
        if now<due or target.exists():
            continue
        end=trade(venue,due)
        if end is None:
            continue
        if origin["venue"]!=venue or end["venue"]!=venue or end["t"]<origin["t"]:
            raise ValueError("outcome venue/clock differs")
        ret=(end["price"]/origin["price"]-1)*1e4
        sides=("q_l1","q_all","q_gate","g2","d1","d6","l1","trend","fade")
        exclusive(target,dict(issue_sha256=stored["issue_sha256"],origin_sha256=q.digest(origin_path),
                              venue=venue,bar=issued["bar"],h=h,due=due,end=end,
                              actual=int(np.sign(ret)),return_bp=ret,
                              call_cost_bp=q.COST,net_bp={m:call[m]*ret-q.COST*bool(call[m]) for m in sides}))


def run(frozen, path, pilot=False):
    import tkinter as tk
    from tkinter import ttk

    path.mkdir(parents=True,exist_ok=True)
    weights={v:(q.load(v,frozen),q.digest(frozen/(v+".json"))) for v in q.VENUES}
    root=tk.Tk()
    root.title("V23-Q 双所研究观察")
    root.geometry("930x590")
    root.columnconfigure(0,weight=1)
    body_font=("Noto Sans CJK SC",12)
    ttk.Style().configure("TLabelframe.Label",font=body_font)
    panels={}
    state={"visible":False}
    ttk.Label(root,text="Research only · live public market data",font=body_font).grid(
        row=0,column=0,padx=14,pady=5,sticky="w")
    root.after_idle(root.focus_set)
    for row,venue in enumerate(q.VENUES):
        text=tk.StringVar(value="Waiting for a closed candle and a fresh trade")
        frame=ttk.LabelFrame(root,text="币安 BTCUSDT" if venue=="bn" else "OKX BTC-USDT-SWAP",padding=16)
        frame.grid(row=row+1,column=0,padx=14,pady=8,sticky="ew")
        label=ttk.Label(frame,textvariable=text,justify="left",font=body_font)
        label.grid()
        panels[venue]=text
    pool=ThreadPoolExecutor(5)
    pending={}
    last={}
    settle_job=None
    next_settle=0
    pilot_deadline=_now()+70*60_000

    def fully_visible():
        return state["visible"] and root.state()=="normal" and root.focus_displayof() is not None

    def paint(venue, original, clock):
        target=path/f"{venue}-{original['bar']}.json"
        if target.exists() or not fully_visible():
            return
        lines=[]
        for c in original["calls"]:
            p=" / ".join(f"{100*x:.1f}%" for x in reversed(c["p"]))
            lower,upper=c["forecast_bp"]
            bias={-1:"Down",0:"Watch",1:"Up"}[c["q_gate"]]
            close=original["closed_candles"][-1]["close"]
            price_low,price_high=(close*np.exp(x/1e4) for x in (lower,upper))
            net=max(c["expected_long_net_bp"],c["expected_short_net_bp"])
            lines.append(f"{c['h']}m   {p}   {price_low:,.1f} to {price_high:,.1f} USDT   {bias}   best net {net:+.1f} bp")
        close_utc=time.strftime("%Y-%m-%d %H:%M UTC",time.gmtime(original["bar"]/1000))
        panels[venue].set(f"{close_utc} | Large up / Up / Flat / Down / Large down | 80% price interval\n"+
                          "\n".join(lines))
        root.update_idletasks()

        def receipt():
            if not fully_visible():
                panels[venue].set("Focus lost. No forecast recorded.")
                return
            try:
                first_visible(original,clock,clock.now(),target)
            except (OSError, ValueError):
                panels[venue].set("Late display or expired trade. No forecast recorded.")
        root.after(35,receipt)

    def issue_files():
        return [p for p in path.glob("*-*.json") if "." not in p.stem]

    def settle_all():
        exchange_now=lru_cache(maxsize=2)(lambda venue: exchange_clock(venue).now())
        for slot in issue_files():
            issued=json.loads(slot.read_text())
            # Missing Binance trades can become unrecoverable. Preserve that
            # absence and keep polling recent issuances only.
            if _now()-issued["first_visible_at"]>2*3_600_000:
                continue
            try:
                settle_one(issued,slot,exchange_now(issued["venue"]),matched)
            except (RuntimeError,ValueError,OSError):
                continue

    def tick():
        nonlocal settle_job,next_settle
        now=_now()
        receipts=issue_files() if pilot else []
        captured={p.stem.split("-")[0] for p in receipts}
        if pilot and (now>=pilot_deadline or (len(captured)==len(q.VENUES) and
                all(p.with_suffix(f".{h}m.json").exists() for p in receipts for h in q.HORIZONS))):
            root.destroy()
            return
        for venue in q.VENUES:
            job=pending.get(venue)
            if job and job.done():
                pending.pop(venue)
                try:
                    args=job.result()
                    paint(venue,*args)
                except (RuntimeError,ValueError,OSError) as exc:
                    panels[venue].set("Waiting for verified closes and a fresh trade")
                    print(f"{venue}: {exc}",flush=True)
            bar=now//q.STEP*q.STEP
            if (venue not in captured and not pending.get(venue) and fully_visible() and 2500<=now-bar<ISSUE_WINDOW and
                    now-last.get(venue,0)>7500 and not (path/f"{venue}-{bar}.json").exists()):
                pending[venue]=pool.submit(assess,venue,*weights[venue])
                last[venue]=now
            if now-bar>ISSUE_WINDOW and not (path/f"{venue}-{bar}.json").exists():
                panels[venue].set("This close was missed. Waiting for the next close.")
        if (settle_job is None or settle_job.done()) and now>=next_settle:
            settle_job=pool.submit(settle_all)
            next_settle=now+5000
        root.after(300,tick)

    def visibility(event):
        if event.widget==root:
            state["visible"]=str(event.state)=="VisibilityUnobscured"

    root.bind("<Visibility>",visibility)
    root.after(400,tick)
    try:
        root.mainloop()
    finally:
        pool.shutdown(wait=False,cancel_futures=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",type=Path)
    parser.add_argument("--frozen",type=Path,default=q.HERE/"frozen")
    parser.add_argument("--pilot",action="store_true",help="Record at most one visible close per venue")
    args=parser.parse_args()
    run(args.frozen,args.ledger,args.pilot)
