"""Offline adapter for the immutable Lab dataset format. No recorder or live mode."""
import argparse
from dataclasses import asdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import canonical, digest, identifier, jsonl, put, read, sha, SCHEMA as LAB_SCHEMA
from data import load
from registry import open_registration
from warning.score import (F, SCHEMA, Policy, evaluate_venue, minute_groups, require)

HERE = Path(__file__).resolve().parent


def implementation():
    return {p.name: sha(p) for p in (HERE/"cli.py", HERE/"score.py", HERE/"board.py")}


def config(spec):
    required = {"experiment_id", "participant", "model_id", "mode", "dataset_id",
                "start", "end", "venues", "heads", "policy"}
    require(set(spec) == required, "unexpected/missing spec keys")
    for k in ("experiment_id", "participant", "model_id"):
        identifier(spec[k])
    require(spec["mode"] == "historical", "historical only; frozen/prospective evaluation forbidden")
    require(type(spec["start"]) is int and type(spec["end"]) is int
            and spec["start"] % F == spec["end"] % F == 0
            and spec["end"]-spec["start"] > 12*F, "invalid observation window")
    vs, heads = spec["venues"], spec["heads"]
    require(isinstance(vs, list) and vs and len(vs)==len(set(vs))
            and set(vs)<= {"bn", "okx"}, "venues")
    require(isinstance(heads, list) and len(heads)==len(set(heads)), "head names")
    for h in heads:
        identifier(h)
    require(isinstance(spec["policy"], dict), "policy object required")
    policy = Policy(**spec["policy"])
    return policy


def normalize(rows, spec, registration=None):
    result = {}
    tail = 0
    for r in rows:
        t, v = r.get("t"), r.get("venue")
        require(v in spec["venues"] and type(t) is int and t % F == 0
                and spec["start"] <= t < spec["end"] and (v,t) not in result,
                "bad or duplicate decision key")
        require(r.get("status") in ("ready", "missing"), "bad status")
        if registration is not None:
            side = r.get("side")
            require(r.get("registration_id")==registration["registration_id"]
                    and type(side) is int and side in (-1,0,1), "bad Lab receipt")
            alert, directions = side!=0, {"legacy": side}
        else:
            alert, directions = r.get("alert"), r.get("directions")
        require(type(alert) is bool and isinstance(directions, dict)
                and set(directions)==set(spec["heads"])
                and all(type(x) is int and x in (-1,0,1) for x in directions.values()), "bad alert/directions")
        require(r["status"]=="ready" or (not alert and not any(directions.values())),
                "missing decision cannot signal or predict")
        require(type(r.get("asof_ms")) is int and r["asof_ms"]>=t+F, "bad knowledge timestamp")
        if "recorded_ms" in r:
            require(type(r["recorded_ms"]) is int and r["recorded_ms"]>=r["asof_ms"], "bad recorded timestamp")
        if "received_ms" in r:
            require(type(r["received_ms"]) is int and r["received_ms"]>=t+F, "bad receipt timestamp")
        z = dict(t=t, venue=v, status=r["status"], alert=alert, directions=directions, asof_ms=r["asof_ms"])
        for k in ("recorded_ms", "received_ms"):
            if k in r:
                z[k]=r[k]
        # The final hour of the cohort is labels only. Lab v1 emits tail rows;
        # document rather than silently scoring them. Native requests there fail.
        if t>=spec["end"]-12*F:
            require(registration is not None or not alert, "native alert in settlement-only tail")
            tail += int(alert)
        result[v,t]=z
    return result, tail


def evaluate(spec_path, dataset, decision_file, output, minute_file=None, legacy_registration=None):
    spec = read(spec_path)
    policy = config(spec)
    # Reject observed manifests before opening any bar payload. No sealed receipts are read.
    declared = read(Path(dataset)/"manifest.json")
    require(set(declared["kinds"]) <= {"archive","fixture"}, "observed/prospective snapshots forbidden")
    manifest, rows, _ = load(dataset)
    require(manifest["dataset_id"]==spec["dataset_id"], "dataset identity mismatch")
    require({r["kind"] for r in rows}==set(manifest["kinds"]), "dataset kind mismatch")
    registration = None
    if legacy_registration:
        require(read(Path(legacy_registration)/"registration.json")["spec"]["mode"]=="historical",
                "frozen/prospective registration forbidden")
        registration = open_registration(legacy_registration)
        old = registration["spec"]
        require(old["mode"]=="historical" and spec["heads"]==["legacy"], "historical Lab adapter only")
        for k in ("dataset_id","start","end","experiment_id","participant","model_id"):
            require(old[k]==spec[k], "legacy spec mismatch: "+k)
        require(set(old["venues"])==set(spec["venues"]), "legacy venue mismatch")
        require(old["cooldown"]==policy.cooldown_bars, "legacy cooldown mismatch")
    decisions, tail = normalize(jsonl(decision_file), spec, registration)
    minutes = minute_groups(jsonl(minute_file)) if minute_file else {}
    result = dict(schema=SCHEMA, status="FIXTURE_ONLY" if "fixture" in manifest["kinds"] else "HISTORICAL_ONLY",
                  policy=asdict(policy), implementation=implementation(),
                  lab_schema=LAB_SCHEMA, spec={**spec, "policy":asdict(policy)},
                  dataset_id=manifest["dataset_id"], decisions_sha=sha(decision_file),
                  spec_sha=sha(spec_path), minute_sha=sha(minute_file) if minute_file else None,
                  input_protocol="legacy-side-coupled" if registration else "explicit-warning",
                  registration_id=registration["registration_id"] if registration else None,
                  ignored_legacy_tail_alerts=tail, venues={})
    for v in spec["venues"]:
        bars = {r["t"]:r for r in rows if r["venue"]==v}
        calls = {t:r for (venue,t),r in decisions.items() if venue==v}
        result["venues"][v] = evaluate_venue(bars, calls, v, spec["start"], spec["end"], policy, minutes, spec["heads"])
    result["result_id"] = digest(canonical(result))
    put(output, result)  # Lab's immutable exclusive create
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("evaluate")
    for name in ("spec","dataset","decisions","output"):
        a.add_argument(name)
    a.add_argument("--minutes", help="finalized minute JSONL, venue/bar_ms/t/o/h/l/c")
    a.add_argument("--legacy-registration", help="existing historical Lab registration dir")
    a = sub.add_parser("board")
    a.add_argument("output")
    a.add_argument("results", nargs="+")
    args = p.parse_args()
    if args.cmd=="evaluate":
        r = evaluate(args.spec,args.dataset,args.decisions,args.output,args.minutes,args.legacy_registration)
        print(r["result_id"])
    else:
        from warning.board import board, load_result
        put(args.output, board([load_result(p) for p in args.results]))


if __name__=="__main__":
    main()
