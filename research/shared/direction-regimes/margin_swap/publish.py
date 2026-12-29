"""Build the phone graphic and a formula-free paired workbook. No external feeds."""
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

from margin_clock.report import convert, make_xlsx, readback
from .brief import draw

HERE = Path(__file__).resolve().parent
RULES = {
    "Swap": "突变先发", "Wait": "等次位", "First": "首位",
    "FirstO": "首位原方向", "WaitO": "次位原方向", "FirstF": "首位逆势",
    "WaitF": "次位逆势", "XX": "旧半量", "SwapB": "替换用量价", "SwapF": "替换用逆势"
}
GROUPS = {
    "complete": "全部完整配额", "advanced": "实际替换", "same_time": "没有替换",
    "advanced_agree": "替换且两模型同向", "advanced_differ": "替换且两模型分歧",
    "advanced_long": "新提醒看多", "advanced_short": "新提醒看空"
}


def join_pairs(x):
    book = pd.read_csv(HERE.parent/"margin_clock/observations/ledger.csv.gz").query("age == 5")
    fields = ["window", "d", "arm", "wait", "price", "end", "actual", "event", "fee", "X"]
    for k, prefix in [("new", "先发方案"), ("old", "等待方案")]:
        key = ["window", "wait", "d_"+k, "arm_"+k]
        y = book[fields].rename(columns={c: c+"_"+k for c in fields if c not in ("window", "wait")})
        x = x.merge(y, on=key, how="left", validate="one_to_one")
        if not (x["X_"+k] == x["sign_"+k]).all():
            raise ValueError("price join")
        for col in ["price", "end"]:
            x[col+"_"+k] /= 100
        x["d_"+k] = pd.to_datetime(x["d_"+k], unit="ms", utc=True).dt.strftime("%Y-%m-%d %H:%M")
        x["fee_"+k] *= x["sign_"+k]
        x["arm_"+k] = x["arm_"+k].replace({"P": "次位 P", "J": "突变 J"})
    x["changed"] = np.where(x.advance_min > 0, "替换", "保留")
    x["gain"] = x.right_new-x.right_old
    x["after7"] = x.net7_new-x.net7_old
    fields = ["window", "slot", "wait", "changed", "advance_min", "gain", "after7"]
    rename = {"slot": "名额编号", "changed": "动作", "advance_min": "发信提前分", "after7": "净基点差 7"}
    for col, title in [("d", "决定 UTC 时间戳"), ("sign", "方向"), ("actual", "实际"),
                       ("price", "首价"), ("end", "终价"), ("right", "命中"),
                       ("early_hit", "严格提前命中"), ("fee", "资金费支出"), ("net7", "净基点 7"),
                       ("net15", "净基点 15")]:
        for k, prefix in [("new", "先发"), ("old", "等待")]:
            name = col+"_"+k
            fields.append(name)
            rename[name] = prefix+title
            if col in ("net7", "net15", "fee"):
                x[name] = x[name].round(6)
    x["after7"] = x.after7.round(6)
    return convert(x[fields].rename(columns=rename).sort_values(["window", "名额编号", "wait"]))


def sheets():
    def source(path):
        frame = pd.read_csv(HERE/"results"/path, float_precision="round_trip")
        if "rule" in frame:
            frame["rule"] = frame.rule.map(RULES)
            if frame.rule.isna().any():
                raise ValueError("unknown rule")
        return frame.rename(columns={"accuracy": "rate", "early_hit": "early_right", "pre_hit": "prior",
                                     "net15": "net15bp", "funded": "charged", "path_missing": "缺路径"})
    s = source("summary.csv")
    order = ["window", "rule", "wait"]
    overall = s[s.side == "all"].copy()
    overall["frequency"] = overall.issued/overall.window.map({"primary": 30, "recent": 6})
    for side in ["long", "short"]:
        cut = s[s.side == side]
        overall = overall.merge(cut[[*order, "n", "rate"]].rename(
            columns={"n": side+"_n", "rate": side+"_rate"}), on=order, validate="1:1")
    overall["sort"] = overall.rule.map({name: i for i, name in enumerate(RULES.values())})
    overall = overall.sort_values(["window", "sort", "wait"])
    fields = "window rule wait n frequency right rate long_n long_rate short_n short_rate early_right gross funding net7 net15bp"
    yield "方向比较", "突变先发与等次位是等量对照。主窗 30 个月，近窗 6 个月。两种送达分钟数不能相加。", convert(overall[fields.split()])
    notes = [
        ("用途", "币安 BTCUSDT 永续历史模拟。两段历史均已研究过。实际送达、成交与仓位数据当时的可见时间尚未验证。"),
        ("窗口", "主窗 2023 年 12 月至 2026 年 5 月，近窗 2026 年 6 至 11 月。所有时间为 UTC。"),
        ("配额", "每两次旧候选共一个名额。若中间先有仓位突变 J 就用第一条 J，否则等次位 P。首位候选没有后续时按当时的决定保留。"),
        ("方向", "X 在币安量价上加入滞后 5 分钟的 Bitfinex 融资仓位变化。方向 1 多、−1 空。实际为 0 时未命中。"),
        ("选法", "首位、等次位与突变先发用 X。原方向沿用旧规则。逆势反向跟随过去一小时走势。旧半量使用原配对分数。"),
        ("替换用量价或逆势", "时刻与突变先发完全相同，分别只用量价模型或逆一小时判断。两模型分歧指突变当时 X 与量价 B 不同。"),
        ("逐条对照", "先发和等待分别从自己的模拟收到时刻起算 30 分钟。发信提前分只表示两次决定相隔多久，不能解释为对同一波段的提前量。"),
        ("配额得失", "改对指新对旧错，改错指新错旧对。多空按新提醒分组。旧提醒可能指向不同方向、不同波段。"),
        ("费用", "净基点差为先发减等待。7 和 15 为每端基点，按两个价格计成本和当期资金费。价格为 USDT，收益及资金费为基点。"),
        ("严格提前", "送达前未触及 20 基点，收到后第 5 至 29 分钟首次单侧触线且半小时同向。按提醒计，与按独立行情计的覆盖分开。"),
        ("波段", "独立波段触线前 5 至 30 分钟有同向预警才算覆盖，反向或无提醒计漏报。触线秒 0 和 59 分别用触线分钟首秒、末秒。"),
        ("同段比较", "两档都对要求相同波段、同一预警在两档都正确。提前段数只统计原方案也覆盖而实际发得更早的段数。"),
        ("不确定性", "主窗按整月同步重抽 20,000 次，列双侧 98.75% 区间。方向差是相对当次最强旧参照，新增段数相对等次位。")
    ]
    yield "读表说明", "本轮未通过方向目标和增量检验。表内没有交易指令。", pd.DataFrame(notes, columns=["项目", "说明"])
    movements = source("changes.csv")
    movements["group"] = movements.group.map(GROUPS)
    movements = movements.rename(columns={"group": "比较组别及方向", "lost": "damaged", "delta": "gain",
        "median_min": "发信提前中位分", "different_month": "跨月数", "early_old": "原严格提前",
        "early_new": "新严格提前", "net7_old": "原净基点 7", "net7_new": "新净基点 7",
        "net15_old": "原净基点 15", "net15_new": "新净基点 15"})
    yield "配额得失", "只在完整配额配对。按新提醒分组，组别之间可能重叠。", convert(movements.round(6))
    yield "逐条对照", "新旧提醒用各自的首笔及 30 分钟后首笔。按动作可单独筛出实际替换。", join_pairs(source("pairs.csv.gz"))
    m = source("months.csv.gz")
    yield "逐月多空", "按实际决定月统计，保留零行。替换前后可能分属两个月。", convert(m)
    c = source("coverage.csv")
    c["recall"] = c.aligned/c.total
    yield "独立行情", "反向加未送达等于漏报。各方法、触线时刻及送达延迟分别计数。", convert(c)
    match = json.loads((HERE/"overlap.json").read_text())
    rows = []
    for window, result in match.items():
        for edge, counts in result["coverage"].items():
            for lag, q in counts.items():
                times = {int(k): v for k, v in q["minutes_earlier"].items()}
                rows.append([window, int(edge), "两档都对" if lag == "both" else lag+" 分钟", q["total"],
                             q["wait"], q["swap"], q["new_only"], q["lost"], q["common"], times.get(0, 0),
                             sum(n for k, n in times.items() if k > 0), sum(n for k, n in times.items() if k < 0)])
    cols = "window edge 送达情景 total 等待抓到 先发抓到 新增段数 丢失段数 共同段数 同时段数 提前段数 延后段数"
    yield "同段比较", "共同段数按相同波段标识匹配，再检查实际提醒时刻。", convert(pd.DataFrame(rows, columns=cols.split()))
    v = source("intervals.csv")
    a = v.metric.eq("accuracy")
    v.loc[a, ["delta", "lo", "hi"]] *= 100
    v["against"] = v.against.map(RULES)
    v["metric"] = np.where(a, "方向差，百分点", "每万段多抓段数")
    v = v.rename(columns={"against": "参照方法", "metric": "指标及单位", "delta": "差值",
                          "lo": "下界", "hi": "上界"})
    yield "区间", "主窗整月重抽。四个区间均跨零。", convert(v.round(6))


if __name__ == "__main__":
    folder = Path(sys.argv[1])
    folder.mkdir()
    draw(folder/"btc-budget.png")
    payload = list(sheets())
    file = folder/"btc-budget.xlsx"
    make_xlsx(payload, file)
    record = readback(file, payload)
    (folder/"verified.json").write_text(json.dumps(record, ensure_ascii=False, indent=2, sort_keys=True)+"\n")
