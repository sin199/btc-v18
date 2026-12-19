"""Separate, descriptive historical leaderboard; never feed warning rows into Lab v1."""
from core import canonical, digest, read
from warning.score import SCHEMA, require


def verify_result(r):
    require(r.get("schema")==SCHEMA, "warning result required (not legacy Lab result)")
    require(r.get("result_id")==digest(canonical({k:v for k,v in r.items() if k!="result_id"})),
            "result hash mismatch")
    require(r["spec"]["policy"]==r["policy"] and r["spec"]["dataset_id"]==r["dataset_id"]
            and set(r["spec"]["venues"])==set(r["venues"]), "inconsistent result metadata")
    return r


def load_result(path):
    return verify_result(read(path))


def group_key(r):
    s = r["spec"]
    body = dict(schema=r["schema"], status=r["status"], dataset=r["dataset_id"],
                minute_sha=r["minute_sha"], implementation=r["implementation"],
                start=s["start"], end=s["end"], venues=sorted(s["venues"]), policy=r["policy"])
    return digest(canonical(body))


def macro(values):
    return sum(values)/len(values) if values and all(v is not None for v in values) else None


def complete(r):
    return all(q["unknown_event_ends"]==q["bar_gaps"]==q["unknown_windows"]==0
               and q["ready"]==q["receivable"]==q["planned"]
               for q in (x["quality"] for x in r["venues"].values()))


def board(results):
    groups = {}
    seen = set()
    for r in results:
        verify_result(r)
        require(r.get("schema")==SCHEMA and r["spec"]["mode"]=="historical"
                and r["status"] in ("HISTORICAL_ONLY","FIXTURE_ONLY"), "wrong result track")
        key = group_key(r)
        identity = (key, r["spec"]["participant"], r["spec"]["experiment_id"])
        require(identity not in seen, "one row per experiment per comparison group")
        seen.add(identity)
        venues = {v: {k:x[k] for k in ("timing","window","direction","quality")}
                  for v,x in sorted(r["venues"].items())}
        burdens = {v:x["timing"]["alerts"] for v,x in venues.items()}
        # Equal actual per-venue budgets are a stricter secondary comparison.
        # No retrospective trimming, re-ranking by direction, or mixed groups.
        equal_burden = digest(canonical(dict(group=key, alerts=burdens)))
        complete_data = complete(r)
        row = dict(experiment=r["spec"]["experiment_id"], participant=r["spec"]["participant"],
                   model=r["spec"]["model_id"], result_id=r["result_id"], input_protocol=r["input_protocol"],
                   status=r["status"] if complete_data else "INSUFFICIENT_DATA",
                   source_status=r["status"], rank=None, actual_alerts=burdens, equal_burden_group=equal_burden,
                   timing_f1_macro=macro([x["timing"]["f1"] for x in venues.values()]),
                   window_early_rate_macro=macro([x["window"]["early_rate"] for x in venues.values()]),
                   venues=venues)
        groups.setdefault(key, []).append(row)
    for rows in groups.values():
        rows.sort(key=lambda x:(x["status"]=="INSUFFICIENT_DATA", x["timing_f1_macro"] is None,
                                -(x["timing_f1_macro"] or 0), x["participant"], x["experiment"]))
    return dict(schema="btc-lab/warning-board-v1", comparison="same-cap; equal_burden_group for same actual counts",
                ranking="descriptive only; all ranks null", groups=groups)
