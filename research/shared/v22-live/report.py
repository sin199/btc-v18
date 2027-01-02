"""Offline scorecard. No network, no label retrieval or model fitting."""
from collections import Counter
from math import comb
import csv
from io import StringIO
import json
from pathlib import Path
import sys
import numpy as np

from live import (SLOTS, END, H, F, DAY, EXIT, FINAL, DIR, block,
                  ledger, stamp, read)

FIELDS = "utc state side p gate pushed sha entry exit hit win flat up down bp".split()
VALID = {"PENDING", "SCORED", "NO_PRICE"}


def rollup(rows):
    closed = [r for r in rows if r["state"] == "SCORED"]
    stats = {k: sum(r[k] for r in closed) for k in ("hit", "win", "flat", "up", "down")}
    stats.update(n=len(closed), issued=sum(r["state"] in VALID for r in rows),
                 pending=sum(r["state"] == "PENDING" for r in rows),
                 no_price=sum(r["state"] == "NO_PRICE" for r in rows),
                 mean_bp=sum(r["bp"] for r in closed)/len(closed) if closed else None)
    return stats


def rate(n, total):
    return f"{n}/{total}（{100*n/total:.2f}%）" if total else "—（暂无样本）"


def blocks(rows):
    choices = {block(r["T"]):r["gate"] for r in rows if r["state"] in VALID
               and r["gate"] in ("SIGNAL", "ABSTAIN")}
    counts = Counter()
    for b in sorted({block(t) for t in SLOTS} - {None}):
        part = [r for r in rows if b <= r["T"] < b+4*H]
        if b in choices:
            counts[choices[b]] += 1
        elif part[0]["state"] == "FUTURE":
            counts["future"] += 1
        elif part[-1]["state"] in ("FUTURE", "OPEN"):
            counts["ongoing"] += 1
        else:
            counts["gap"] += 1
    return counts


def trial(rows):
    counts = rollup(rows)
    n = len(SLOTS)
    wins = counts["hit"]
    p = sum(comb(n, k) for k in range(wins, n+1)) / (2**n)
    baseline = max(counts["up"], counts["down"])
    gate = ("INSUFFICIENT" if counts["n"] < 0.95*n else
            "PASS" if p < .05 and wins > baseline else "FAIL")
    starts = np.random.default_rng(2209).integers(0, 28, size=(10000, 4))
    days = ((starts[:, :, None] + np.arange(7)) % 28).reshape(10000, 28)
    out = dict(direction=gate, conservative_p=p, baseline=baseline)
    for name in ("hourly", "Jplus"):
        daily = np.zeros((28, 3), int)
        for r in rows:
            if r["state"] == "SCORED" and (name == "hourly" or r["gate"] == "SIGNAL"):
                daily[(r["T"]-SLOTS[0])//DAY] += [1, r["hit"], r["win"]]
        z = daily[days].sum(axis=1)
        z = z[z[:, 0] > 0]
        ci = None
        if len(z) >= 9900:
            ci = np.quantile(z[:, 1:]/z[:, :1], [.025, .975], axis=0).T.tolist()
        out[name] = dict(n=int(daily[:, 0].sum()), valid=len(z), hit_win_intervals=ci)
    return out


def render(rows, asof):
    closed = rollup(rows)
    active = [r for r in rows if r.get("gate") == "SIGNAL"]
    groups = [("每小时方向（主检验）", rows), ("J+ 实际发信号", active)]
    lines = ["# V22-09 · 未来半小时方向胜率", "",
             "[事前方案](PLAN.md) · [逐时账本](ledger.csv) · [复算](README.md)", "",
             "OKX BTC-USDT-SWAP 公开行情模拟，时间均为 UTC。北京时间加 8 小时。"
             "预测在模拟入场前公开。胜率分母只含已核验、已到期且能定价的预测。", "",
             "|组别|提前发布|待结|到期无价|方向猜对|扣费后盈利|平均净 bp|",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for name, sample in groups:
        for label, subset in [(name, sample), ("　猜涨", [r for r in sample if r.get("side") == 1]),
                              ("　猜跌", [r for r in sample if r.get("side") == -1])]:
            a = rollup(subset)
            net = f"{a['mean_bp']:+.3f}" if a["n"] else "—"
            lines.append(f"|{label}|{a['issued']}|{a['pending']}|{a['no_price']}|"
                         f"{rate(a['hit'],a['n'])}|{rate(a['win'],a['n'])}|{net}|")
    cnt = Counter(r["state"] for r in rows)
    b = blocks(rows)
    due = sum(r["T"]+F <= asof for r in rows)
    ended = [r for r in rows if r["T"]+EXIT <= asof]
    k = len(ended)
    low = closed["hit"]
    high = low+k-closed["n"]
    bounds = (f"若缺失全错或全对，方向胜率介于 {low/k:.2%} 和 {high/k:.2%}。"
              if k else "尚无到期时点。")
    lines.extend(["", f"- 计划 672 个整点，已到入场截止 {due} 个。已到退出时点的结算覆盖为 "
                  f"{rate(closed['n'], k)}。{bounds}",
                  f"- 未发 {cnt['MISSING']}，待核实 {cnt['UNVERIFIED']}，迟发 {cnt['LATE']}。"
                  "在 GitHub 回执归档前，当前预测可能显示待核实。",
                  f"- 同样本恒涨 {rate(closed['up'],closed['n'])}，恒跌 "
                  f"{rate(closed['down'],closed['n'])}。平价 {closed['flat']} 次，均记未中。",
                  f"- J+ 共 167 个完整四小时块，触发 {b['SIGNAL']}，观望 {b['ABSTAIN']}，"
                  f"缺失 {b['gap']}，进行中 {b['ongoing']}，未开始 {b['future']}。"
                  + ("已结算信号不足 50 笔，样本不足。" if rollup(active)["n"] < 50 else "只做描述。"),
                  ""])
    if asof < END or (asof < FINAL and (cnt["PENDING"] or cnt["UNVERIFIED"])):
        lines.append("**尚未终评。** 阶段胜率不能证明下一笔会赢。"
                     "最后一个整点为 2027-01-16 16:00 UTC，最后一笔取价宽限至次日 16:35。")
    else:
        verdict = trial(rows)
        lines += ["**全窗统计，须另核对证据。** "
                  + dict(PASS="方向通过", FAIL="方向未通过", INSUFFICIENT="覆盖不足")[verdict["direction"]]
                  + f"，保守单侧 p = {verdict['conservative_p']:.6g}。"]
        for group in ("hourly", "Jplus"):
            result = verdict[group]
            ci = result["hit_win_intervals"]
            text = "，".join(f"{a:.2%}–{b:.2%}" for a, b in ci) if ci else "有效重抽不足"
            lines.append(f"- {group} 七日分块描述区间（方向、扣费），{text}。")
    lines += ["", "## 固定阶段的累计结果", "",
              "|研究日结束|结算覆盖|方向命中|扣费盈利|J+ 方向|J+ 扣费|",
              "|---|---:|---:|---:|---:|---:|"]
    for days in (1,7,14,28):
        part = rows[:days*24]
        if asof < part[-1]["T"]+EXIT:
            lines.append(f"|第 {days} 天|未到期|—|—|—|—|")
            continue
        a = rollup(part)
        j = rollup([r for r in part if r.get("gate") == "SIGNAL"])
        lines.append(f"|第 {days} 天|{rate(a['n'], len(part))}|{rate(a['hit'], a['n'])}|"
                     f"{rate(a['win'], a['n'])}|{rate(j['hit'],j['n'])}|{rate(j['win'],j['n'])}|")
    lines += ["", "## 最近 24 次整点记录", "",
              "|整点 UTC|预判|J+|发布 UTC|模拟入 → 出|方向|净 bp|状态|",
              "|---|---|---|---|---|---|---:|---|"]
    for r in [z for z in rows if z["state"] != "FUTURE"][-24:][::-1]:
        side = {1:"涨", -1:"跌"}.get(r.get("side"), "—")
        p = r.get("pushed", "")
        sent = f"[{p[11:19]}](https://github.com/sin199/btc-v18/commit/{r['sha']})" if p else "—"
        pair = f"{r['entry']} → {r['exit']}" if "hit" in r else "—"
        hit = {1:"对", 0:"错"}.get(r.get("hit"), "—")
        net = f"{r['bp']:+.3f}" if "bp" in r else "—"
        lines.append(f"|{r['utc'][:16]}|{side}|{r.get('gate','—')}|{sent}|{pair}|{hit}|{net}|{r['state']}|")
    buf = StringIO()
    writer = csv.DictWriter(buf, FIELDS, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return {"STATUS.md":"\n".join(lines)+"\n", "ledger.csv":buf.getvalue()}


def files(asof):
    return render(ledger(asof), asof) | {"asof.json": json.dumps({"ms":asof})+"\n"}


if __name__ == "__main__":
    dest = Path(sys.argv[1])
    dest.mkdir()
    for filename, content in files(read(DIR/"asof.json")["ms"]).items():
        (dest/filename).write_text(content)
