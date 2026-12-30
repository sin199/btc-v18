"""Read only the archived QF01 outputs. Derived presentation tables, no new signal rules."""
from pathlib import Path

import numpy as np
import pandas as pd

from .portable import pins, check, verify

HERE = Path(__file__).resolve().parent
WAVE = {"primary": 13418, "recent": 2479}
MONTHS = {"primary": 30, "recent": 6}
WINDOW = {"primary": "主窗", "recent": "近期"}
SIDE = {"all": "全部", "long": "多", "short": "空"}
SIGN = {-1: "空", 1: "多", 0: "未触线"}
STATUS = {"same": "同向", "flip": "翻向", "zero": "共同净量为零", "rank": "排名不足"}
METRIC = {"first": "只看首触", "end": "只看末价", "joint": "两者同时"}


def read(name):
    return pd.read_csv(HERE/name, float_precision="round_trip")


def build():
    pins()
    proof = check()
    verify(proof["passed"] is False, "gate")
    calls = read("lock/calls.csv").query("clock == 'Q'")
    raw = read("versions/calls.csv").query("clock == 'Q'")[["d", "First"]].rename(columns={"First": "revised"})
    tape = read("exact/times.csv.gz").query("clock == 'Q'")
    flow = read("lag/inputs.csv.gz").pivot(index="d", columns="lag_input", values="status")
    age = read("versions/age.csv")[["d", "age_ms", "u_contract", "c_contract", "any_changed"]]
    ledger = read("results/joined.csv.gz").query("clock == 'Q' and minutes in [2,5]")
    cols = ["d", "minutes", "Base", "move", "fee", "turns", "event", "fresh"]
    rows = tape.merge(ledger[cols], on=["d", "minutes"], validate="1:1").merge(
        raw, on="d", validate="m:1").merge(age, on="d", validate="m:1")
    rows = rows.merge(calls[["d", "p", "u", "c", "q", "n", "ge", "z_First"]], on="d", validate="m:1")
    for j in (1, 5):
        rows["lag"+str(j)] = rows.d.map(flow[j]).map(STATUS)
        rows["same"+str(j)] = rows.d.map(flow[j]).eq("same")*1
    rows["end_ok"] = rows.First.eq(rows.actual)*1
    rows["base_ok"] = rows.Base.eq(rows.actual)*1
    rows["base_first"] = rows.Base.eq(rows.side_exact)*1
    rows["long_count"] = rows.First.gt(0)*1
    rows["short_count"] = rows.First.lt(0)*1
    rows["nohit"] = 1-rows.enrolled
    rows["revised_flip"] = rows.revised.ne(rows.First)*1
    for price in [7, 15]:
        rows["net"+str(price)] = rows.First*(rows["move"]-rows.fee)-price*rows.turns
    rows = rows.sort_values(["d", "minutes"]).reset_index(drop=True)
    verify(not rows.isna().any().any() and len(rows) == 1776, "evidence coverage")
    monthly = rows.groupby(["window", "month", "minutes"], as_index=False).agg(
        n=("d", "size"), long=("long_count", "sum"), short=("short_count", "sum"),
        hits=("first_right", "sum"), resolved=("enrolled", "sum"), nohit=("nohit", "sum"),
        half=("end_ok", "sum"), base=("base_ok", "sum"), base_first=("base_first", "sum"),
        strict=("strict_exact", "sum"), cover=("covered", "sum"), opposite=("opposite", "sum"),
        same1=("same1", "sum"), same5=("same5", "sum"), flips=("revised_flip", "sum"),
        net7=("net7", "mean"), net15=("net15", "mean"))
    verify(len(monthly) == 72 and monthly.month.nunique() == 36, "all calendar months")
    monthly["first_rate"] = monthly.hits/monthly.resolved.replace(0, np.nan)
    monthly["end_rate"] = monthly.half/monthly.n
    monthly["first_all"] = monthly.hits/monthly.n
    monthly["reference"] = monthly.base/monthly.n
    summary = read("results/summary.csv")
    exact = read("exact/summary.csv").query("clock == 'Q'")
    corrected = exact.set_index(["window", "minutes", "side"])
    original = summary.query("clock == 'Q'").set_index(["window", "minutes", "rule", "side"])
    latency = read("lag/score.csv").query("group == 'confirmed' and side == 'all'").reset_index(drop=True)
    for (period, m), part in rows.groupby(["window", "minutes"]):
        metric = proof["scores"][period+"/"+str(m)]
        ref = original.loc[(period, m, "First", "all")]
        limit = corrected.loc[(period, m, "all")]
        for k in ["enrolled", "first_right", "covered", "strict_exact"]:
            verify(int(part[k].sum()) == metric[k] == limit[k], k)
        verify(part.end_ok.sum() == ref.end_ok == metric["end_ok"] and
               np.isclose(part.net7.mean(), ref.net7) and np.isclose(part.net15.mean(), ref.net15), "totals")
    return dict(rows=rows, monthly=monthly, original=original, exact=corrected,
                limits=read("limits/ceiling.csv"), sides=read("limits/sides.csv"),
                latency=latency, summary=summary, paired=read("paired/study/summary.csv"),
                intervals=read("results/intervals.csv").query("compare == 'best'"))
