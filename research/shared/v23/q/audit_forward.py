"""Read forward proof without network access. Missing evidence stays separate."""
import argparse
import csv
import json
import math
import sys
import time

import pandas as pd

from forward_q import forecast
import v23q as q

METHODS = ("g2","d1","d6","l1","trend","fade","q_l1","q_gate","q_all")


def trade_check(trade, venue, due):
    if (trade["venue"]!=venue or not trade["previous_t"]<due<=trade["t"]<=due+15_000 or
            trade["trade_id"]!=trade["previous_trade_id"]+1 or not 0<trade["price"]<math.inf):
        raise ValueError("trade fails venue, adjacency, price or due checks")


def rows(folder, frozen, now):
    models={v:(q.load(v,frozen),q.digest(frozen/(v+".json"))) for v in q.VENUES}
    seen=set()
    for path in sorted(folder.glob("*-*.json")):
        if "." in path.stem:
            continue
        issue=json.loads(path.read_text())
        venue,t,display=(issue[k] for k in ("venue","bar","first_visible_at"))
        key=(venue,t)
        weights,checksum=models[venue]
        if (key in seen or path.stem!=f"{venue}-{t}" or issue["model_sha256"]!=checksum or
                issue["version"]!=weights["version"] or not t<=issue["prepared_at"]<=display<t+90_000 or
                issue["prior_quote"]["venue"]!=venue or not 0<=display-issue["prior_quote"]["t"]<=5000 or
                not t<=issue["prior_quote"]["t"] or display>now or
                tuple(a["h"] for a in issue["calls"])!=q.HORIZONS):
            raise ValueError("invalid or duplicate display receipt")
        seen.add(key)
        history=pd.DataFrame(issue["closed_candles"])[q.COLS]
        if len(history)!=289 or history.t.iloc[-1]!=t:
            raise ValueError("incorrect input window")
        calls,state=forecast(venue,history,issue["prior_quote"],weights)
        if calls!=issue["calls"] or state!=issue["state"]:
            raise ValueError("frozen forecast does not reproduce")
        origin_path=path.with_suffix(".start.json")
        issue_hash=q.digest(path)
        origin=None
        if origin_path.is_file():
            record=json.loads(origin_path.read_text())
            if record["issue_sha256"]!=issue_hash:
                raise ValueError("origin does not bind to the original")
            origin=record["origin"]
            trade_check(origin,venue,display)
        for call in issue["calls"]:
            h=call["h"]
            due=display+h*60_000
            end_path=path.with_suffix(f".{h}m.json")
            data=dict(venue=venue,t=t,first_visible=display,due=due,h=h,issue_sha256=issue_hash,
                      state=issue["state"],**{m:call[m] for m in METHODS},
                      **{"p_"+k:p for k,p in zip(q.CLASSES,call["p"])},
                      status="pending" if now<=due+15_000 else "missing")
            if len(call["p"])!=5 or not math.isclose(sum(call["p"]),1.,rel_tol=1e-10):
                raise ValueError("invalid probabilities")
            if end_path.is_file():
                end=json.loads(end_path.read_text())
                if (origin is None or end["due"]!=due or end["h"]!=h or end["venue"]!=venue or
                        end["bar"]!=t or end["issue_sha256"]!=issue_hash or
                        end["origin_sha256"]!=q.digest(origin_path)):
                    raise ValueError("end does not bind to original and origin")
                trade_check(end["end"],venue,due)
                if end["end"]["t"]>now:
                    raise ValueError("outcome is in the future")
                ret=(end["end"]["price"]/origin["price"] - 1)*1e4
                net={m:call[m]*ret-q.COST*bool(call[m]) for m in METHODS}
                actual=(ret>0)-(ret<0)
                if not math.isclose(ret,end["return_bp"]) or net!=end["net_bp"] or actual!=end["actual"]:
                    raise ValueError("bad settlement arithmetic")
                data.update(status="verified",actual=actual,return_bp=ret,start_px=origin["price"],
                            end_px=end["end"]["price"],**{m+"_net_bp":v for m,v in net.items()})
            yield data


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger",type=q.Path)
    parser.add_argument("--frozen",type=q.Path,default=q.HERE/"frozen")
    args=parser.parse_args()
    records=list(rows(args.ledger,args.frozen,time.time_ns()//1_000_000))
    if not records:
        print("No valid visible receipts",file=sys.stderr)
    else:
        fields=list(dict.fromkeys(k for r in records for k in r))
        writer=csv.DictWriter(sys.stdout,fieldnames=fields,lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
