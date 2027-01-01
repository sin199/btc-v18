"""Read-only projection of the fixed calendar, evidence and paired results."""
from collections import Counter
import csv
from datetime import datetime, timezone
from decimal import Decimal
import gzip
import io
import json
from pathlib import Path

import parsing
from signals import MODEL_HASH, predict
from stats10 import render

ROOT = Path(__file__).resolve().parent
BRANCH = "research/v22-depth-25c8726"
REF = "refs/heads/" + BRANCH
H = 3_600_000
M = 60_000
FIRST = int(datetime(2026, 12, 21, 5, tzinfo=timezone.utc).timestamp()) * 1000
END = FIRST + 1344 * H
SLOTS = range(FIRST, END, H)
EXIT = 35 * M
GRACE = EXIT + 24 * H
STOP = SLOTS[-1] + GRACE
REPORTS = ("ledger.csv", "STATUS.md", "asof.json")
KEYS = ("t utc state pa pb a b alarm signal regime v delta flow basis oi_return "
        "mid_return entry exit hit_a hit_b net_a net_b pushed sha").split()


def stamp(t):
    return datetime.fromtimestamp(t // 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def folder(t):
    if t not in SLOTS:
        raise ValueError("outside calendar")
    s = stamp(t)
    return ROOT / "records" / s[:10] / s[11:13]


def read(path):
    if not path.exists():
        return None
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == ".gz" else raw)


def decision(t, raw):
    early, late = (parsing.snapshot(t, k, raw[k]) for k in ("early", "late"))
    bars = parsing.bars(t, raw["bars"])
    if early is None or late is None or bars is None:
        return None
    return dict(t=t, model=MODEL_HASH, **predict(t, bars, early, late))


def timely(t, proof):
    e = proof["event"]
    dt = datetime.fromisoformat(e["timestamp"])
    if (dt.tzinfo is None or e["ref"] != REF or e["activity_type"] != "push"
            or e["after"] != proof["commit"] or not e["id"]):
        raise ValueError("wrong receipt")
    return t <= dt.timestamp()*1000 < t + 5*M


def row(t, now):
    out = {"t": t, "utc": stamp(t), "state": "FUTURE"}
    if now < t:
        return out
    root = folder(t)
    p = read(root / "forecast.json")
    if not p:
        out["state"] = "OPEN" if now < t+5*M else "MISSING"
        return out
    if p["t"] != t or p["model"] != MODEL_HASH:
        raise ValueError("wrong model or time")
    out.update({key: p[key] for key in KEYS[3:16]})
    proof = read(root / "proof.json")
    out["state"] = "UNVERIFIED"
    if proof:
        out.update(pushed=proof["event"]["timestamp"], sha=proof["commit"])
        if not timely(t, proof):
            out["state"] = "LATE"
        elif now < t + EXIT:
            out["state"] = "PENDING"
        else:
            out["state"] = "NO_PRICE"
            prices = parsing.prices(t, read(root / "close.json.gz") or [])
            if prices:
                out.update(state="SCORED", entry=prices[0], exit=prices[1])
                e, x = map(Decimal, prices)
                for key in ("a", "b"):
                    gross = out[key] * (x - e)
                    out["hit_" + key] = int(gross > 0)
                    out["net_" + key] = str((10000 * gross - 7 * (e + x)) / e)
    return out


def diagnostics(rows):
    published = [r for r in rows if "pa" in r]
    lines = ["## 辅助信息覆盖", "", "只看已发布预测，辅助数据缺失不改变预测或筛除样本。",
             "", "|指标|有效 / 有预测记录|缺失比例|", "|---|---:|---:|"]
    for key, name in (("flow", "晚窗主动成交差比"), ("basis", "永续相对指数偏离"),
                      ("oi_return", "持仓量变化"), ("mid_return", "盘口中间价变化")):
        n = len(published)
        valid = sum(r[key] is not None for r in published)
        pct = f"{1-valid/n:.2%}" if n else "—"
        lines.append(f"|{name}|{valid}/{n}|{pct}|")
    return "\n".join(lines)


def files(now):
    rows = [row(t, now) for t in SLOTS]
    due = [r for r in rows if r["t"] + EXIT <= now]
    counts = Counter(r["state"] for r in rows)
    pending = sum(counts[k] for k in ("UNVERIFIED", "PENDING", "NO_PRICE"))
    final = now >= STOP or (now >= END and not pending)
    buf = io.StringIO()
    writer = csv.DictWriter(buf, KEYS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    md = ["# V22-10 · 盘口变化与半小时方向", "",
          "[冻结方案](PLAN.md) · [逐时账本](ledger.csv) · [复算](README.md)", "",
          f"截至 {stamp(now)}，OKX BTC-USDT-SWAP 公开行情模拟。"
          "A 是冻结的原方向，B 只增加两次盘口的不平衡变化。", "",
          f"未发 {counts['MISSING']}，待核实 {counts['UNVERIFIED']}，迟发 {counts['LATE']}，"
          f"待结算 {counts['PENDING']}，到期无价 {counts['NO_PRICE']}。"
          "待核实预测须等服务器回执归档后才能计分。", "",
          render(due, final=final), diagnostics(rows), "", "## 最近 12 条记录", "",
          "|UTC|A 上涨概率|B 上涨概率|B 信号|回执 UTC|入 → 出|状态|",
          "|---|---:|---:|---|---|---|---|"]
    recent = [r for r in rows if r["state"] not in ("FUTURE", "OPEN")][-12:]
    for r in reversed(recent):
        a, b = (f"{r[k]:.2%}" if k in r else "—" for k in ("pa", "pb"))
        side = {1:"多", -1:"空", 0:"观望"}.get(r.get("signal"), "—")
        proof = (f"[{r['pushed'][11:19]}](https://github.com/sin199/btc-v18/commit/{r['sha']})"
                 if "sha" in r else "—")
        price = f"{r['entry']} → {r['exit']}" if "entry" in r else "—"
        md.append(f"|{r['utc'][:16]}|{a}|{b}|{side}|{proof}|{price}|{r['state']}|")
    if not recent:
        md.append("|尚无记录|—|—|—|—|—|—|")
    asof = dict(ms=now, final=final, counts=dict(counts))
    return {"ledger.csv": buf.getvalue(), "STATUS.md": "\n".join(md)+"\n",
            "asof.json": json.dumps(asof, sort_keys=True)+"\n"}
