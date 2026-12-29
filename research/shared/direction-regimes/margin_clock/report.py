"""Readable mobile summary and auditable, formula-free spreadsheet from the released tables."""
from datetime import datetime
from math import isclose
from pathlib import Path
from zipfile import ZipFile
import json
import sys

import numpy as np
import openpyxl
import pandas as pd
import xlsxwriter

from .common import HERE, check, verify, write_json
from .figure import figure

TITLES = dict(
    signals="有方向", ceiling="足量上限", with_support="含两侧要求", overall70="总体最多留", long70="多最多留",
    short70="空最多留", sides70="分侧最多留", rule="选法", seat="位置", best="最强含并列", best_n="对照条数", best_right="对照命中",
    window="时间窗", arm="组", wait="送达分钟", side="判断侧", n="总数", issued="有方向", month="月份",
    silent="无方向", right="命中", rate="命中率", method="方法", age="仓位滞后分", priced="有方向有价",
    unpriced="缺价", flat="平价", flagged="异源标记", charged="跨资金费", gross="毛基点", funding="资金费支出bp",
    net7="净基点 7", net15bp="净基点 15", early_right="提前猜对", early_rate="提前命中占比",
    median="月中位", frequency="月均有方向", long_n="多总数", short_n="空总数", long_rate="多命中率",
    short_rate="空命中率", B_rate="量价命中率", B_gain="较量价多对", x="X 命中", winner="强对照",
    best_ties="最强含并列", base="对照命中", delta="命中率差", lo="区间下界", hi="区间上界", empty="空抽样",
    passes="稳定增量", reference="参照", by_X="按 X 分侧", disagree="方向不同", both="都对",
    fixed="改对", damaged="改错", neither="都未对", gain="净增命中", only2="仅快对", only5="仅慢对",
    edge="触线秒", group="行情侧", total="行情数", aligned="覆盖", opposite="反向", absent="未送达",
    missed="漏报", recall="覆盖率", method_right="更新命中", reference_right="参照命中",
    changed="方向改变", lost_voice="变无方向", regained="恢复方向", eligible="时间可行",
    missing="缺价或量", prior="到前已触线", no_touch="未触线", too_fast="不足5分钟", tied="同根双触",
    faded="终点未维持", wrong="猜错", hit="提前猜对", same="两档同向可行", opposed="两档冲突",
    target="目标条数", max_joint_hits="目标下至多命中", max_retained="均达70%最多留",
    d="决定 UTC", b="仓位截止 UTC", block="测试块首日", actual="实际方向", result="X 命中",
    received="模拟收到 UTC", entry_ms="首笔 UTC", end_ms="终点首笔 UTC", price="首价 USDT", end="终价 USDT",
    X="X 方向", B="B 方向", fade="逆1小时", O="旧方向", X10="只更量价", X01="只更仓位", X11="两者更新",
    B1="量价模型更新", F1="逆1小时更新", event="资金费 UTC", first_side="首触方向", at="触线偏移分",
    reason="提前检验", suspect="异源标记", after7="X 净基点 7", after15="X 净基点 15",
    id="逐笔编号", planned="计划 UTC", first_ms="实际首笔 UTC", cents="价格 USDT", offset="偏移分钟",
    first="训练首个 UTC", last="训练末个 UTC", up="两档均涨", down="两档均跌", gap_minutes="隔离分钟",
    menu="可选模型", max2="快档上限", max5="慢档上限", need="70% 所需",
    further2="快档还差", further5="慢档还差", after_deletion="均达70%最多留",
    retained_ceiling="目标下至多命中")
PCT = {"rate", "long_rate", "short_rate", "B_rate", "early_rate", "recall", "ceiling", "with_support"}
DELTA = {"delta", "lo", "hi"}
NUMBER = {"gross", "funding", "net7", "net15bp", "after7", "after15", "frequency", "cents", "price", "end"}
TIMES = {"d", "b", "block", "received", "entry_ms", "end_ms", "event", "planned", "first_ms", "first", "last"}
SIDES = {"all": "全部", "long": "多", "short": "空", "up": "上行", "down": "下行"}
LABELS = {"missing": "缺价或量", "prior": "送达前触线", "no_touch": "未触线", "too_fast": "过早触线",
          "tied": "同根双触", "faded": "终点未维持", "silent": "无方向", "wrong": "首触反向", "hit": "提前猜对"}
ABOUT = [
    ("范围", "BTCUSDT 永续，历史模拟。主窗 2023-12 至 2026-05，近窗 2026-06 至 11。两段历史此前均已用于研究。"),
    ("提醒时点", "P 沿用 RG22 时点。J 在窄幅中按过去 120 天仓位变化排名筛选。分组独立，有重合，不可相加。"),
    ("收到后判向", "同一提醒模拟 2、5 分钟后到达。对比收到和 30 分钟后各从该时刻起 10 秒内的首笔成交价。平价、缺价、无方向不计对。"),
    ("信号数量", "总数是原时点分母。有方向数才计入月均。分别计算各方法自己看多、看空的命中率，总体还保留无方向时点。"),
    ("方法", "B 仅用币安量价判向。X 增加 Bitfinex 融资仓位，默认假设记录滞后 5 分钟。O 为旧 P 方向。预测 1 多、−1 空、0 无方向。"),
    ("简单基线", "fade 逆一小时，trend 顺一小时，buy 固定多，sell 固定空，net 顺仓位变化，opposite 逆仓位变化。"),
    ("比较", "命中率差用百分点。仅主窗、5 分钟仓位版有 98.75% 月度重抽区间。每次重选最强对照。各档单独保留。"),
    ("成本", "单位为基点，1 基点等于 0.01%。毛变动按预测方向记正负。净值计资金费及首尾各 7 或 15 基点，仅有价有方向时计算。"),
    ("时间可行", "送达前未触线，收到后第 5 到 29 分钟首次触及单侧 20 基点，且终点同向。提前猜对还要求预测也同向。"),
    ("漏报", "独立行情按触线分钟的 0 或 59 秒计。触线前 5 至 30 分钟有同向提醒才算覆盖，其余均算漏报。"),
    ("送达前更新", "X00 原版，X10 只更币安，X01 只更仓位，X11 两者都更，B1 与 F1 是更新后的 B 与 fade。保留 1 分钟传输余量。"),
    ("减半方法", "两个连续候选只选一个。首位分数绝对值在近 40 条中排在前半就选首位，否则等次位。末尾可能只有首位。"),
    ("减半代码", "首字母表示 X、B 自选时点，1、2 表示固定首位、次位。末字母是判向方法，F 为逆一小时，O 为 P 旧判断。"),
    ("门槛上限", "只调多、空两个固定门槛，保留月均至少 20 条。另列多空各至少 100 条的同类上限。最多留指两档均达 70%，此列不要求足量。"),
    ("上限", "这些上限表都允许事后知道未来。方向上限可逐档切换模型，提前上限只许给一个方向。都不能用作预测成绩。"),
    ("可复核性", "逐条表列全部主版时点。触线偏移 −1 表示未观察到首触，0 表示收到当分钟。缺价留空。异源标记指日逐笔与月线统计有差异。"),
    ("边界", "模拟时延和费率未实测。仓位统计可能修订。归档首价不代表能成交。没有实盘、下单、推送或部署。")]


def convert(data):
    t = data.copy()
    for k in list(t):
        if k in TIMES:
            dt = pd.to_datetime(t[k].replace(0, np.nan), unit="ms", utc=True)
            t[k] = dt.dt.strftime("%Y-%m-%d %H:%M:%S.%f").str[:23]
        elif k in DELTA:
            t[k] *= 100
        elif k == "window":
            t[k] = t[k].replace({"primary": "主窗", "recent": "近窗"})
        elif k in ["side", "by_X", "group"]:
            t[k] = t[k].replace(SIDES)
        elif k in ["price", "end", "cents"]:
            t[k] = t[k].replace(0, np.nan)/100
        elif k == "id":
            t[k] = t[k].astype(str)
        elif k == "seat":
            t[k] = t[k].replace({"first": "首位", "second": "次位"})
        elif k == "menu":
            t[k] = t[k].replace({"original": "B、X", "update": "X10、X11", "menu": "扩大组合"})
    return t


def trace(home):
    from .lead import cause
    book = pd.read_csv(home/"observations/ledger.csv.gz").query("age == 5").copy()
    extra = pd.read_csv(home/"updates.csv")
    keys = ["d", "arm", "wait"]
    t = book.merge(extra[keys+["X10", "X01", "X11", "B1", "F1"]], how="left", on=keys,
                   validate="1:1", indicator=True)
    check(t._merge.eq("both").all() and len(t) == len(extra), "complete trace")
    t["result"] = (t.X*t.actual > 0).astype(int)
    t["reason"] = [LABELS[x] for x in cause(t, "X")[0]]
    for cost in [7, 15]:
        num = t.X*(t.move-t.fee)-cost*t.turnover
        t["after"+str(cost)] = num.where(t.priced.eq(1) & t.X.ne(0))
    t["O"] = t.O.where(t.arm == "P")
    return t.sort_values(["d", "arm", "wait"])


def sheets(home):
    def read(name):
        return pd.read_csv(home/name, float_precision="round_trip")
    s = read("results/summary.csv")
    a = s.query("age == 5 and method == 'X'")
    keys = ["arm", "window", "wait"]
    x = a[a.side == "all"].copy()
    x["frequency"] = x.issued / x.window.map({"primary": 30, "recent": 6})
    for side in ["long", "short"]:
        subset = a[a.side == side]
        x = x.merge(subset[keys+["n", "rate"]].rename(columns={"n": side+"_n", "rate": side+"_rate"}),
                    on=keys, validate="1:1")
    base = s.query("age == 5 and method == 'B' and side == 'all'")
    x = x.merge(base[keys+["rate", "right"]].rename(columns={"rate": "B_rate", "right": "B_right"}),
                on=keys, validate="1:1")
    x["B_gain"] = x.right-x.B_right
    x = x.sort_values(keys, ascending=[False, True, True]).sort_values("window", kind="stable")
    check(len(x) == 8, "two windows")
    def add(name, note, data, cols):
        columns = cols.split()
        out = convert(data[columns]).reset_index(drop=True)
        return name, note, out
    common = "n right rate issued silent unpriced flat flagged early_right early_rate priced charged gross funding net7 net15bp"
    yield add("方向总览", "主版 X   /   同一组时点按两种延迟复测。月均只数有方向的提醒，分母保留全部时点。", x,
              "window arm wait n issued frequency right rate long_n long_rate short_n short_rate B_rate B_gain early_right net7 net15bp")
    yield "读表说明", "研究解释与口径   /   结果保留未命中、未触线、无方向及缺价。所有时刻均为 UTC。", pd.DataFrame(ABOUT, columns=["项目", "说明"])
    yield add("门槛上限", "事后穷举全部固定门槛，列出两档中较弱一档的最大准确率。分侧最多留另要求两侧均达七成。空白为条数不足。",
              read("cuts.csv"), "window arm method n signals target ceiling with_support overall70 long70 short70 sides70")
    yield add("减半对照", "每两个时点最多留一个。XX 为候选，用 X 的分数选择、X 判向。1X 与 2X 总选首位或次位，用 X 判向。",
              read("paired/summary.csv"), "window arm wait rule side n issued right rate silent flat unpriced early_right early_rate net7 net15bp")
    yield add("减半比较", "XX 减去其他减半方法中的最强对照。差与区间单位为百分点，抽样时按各自分母重算。",
              read("paired/contrasts.csv"), "window arm wait n right best best_n best_right delta lo hi empty passes")
    yield add("减半时机", "按实际保留的是首位还是次位分别核算，不能看完再只取较好的一侧。",
              read("paired/seats.csv"), "window arm wait rule seat side n right rate early_right early_rate net7 net15bp")
    yield add("减半漏报", "用相同独立行情分母检查。各组选法最多相差一次，不能把两档送达相加。",
              read("paired/waves.csv"), "window arm wait rule edge group total aligned opposite silent absent missed")
    yield add("同刻最强对照", "命中率差与区间均为百分点。X 减去同一批时点的最强对照。稳定增量为 1 表示区间下界为正且没有空抽样。", read("results/contrasts.csv"),
              "window arm wait age n x base best_ties delta lo hi empty passes")
    yield add("纠错明细", "分侧按 X 的预测划分。改对减去改错等于净增命中。", read("results/corrections.csv"),
              "window arm wait age reference by_X n disagree both fixed damaged neither gain")
    yield add("两档一致性", "同一判断分别在两档送达后计分，条数不叠加。", read("results/stability.csv"),
              "window arm age method side n both only2 only5 neither")
    yield add("时机拆分", "首个不满足提前条件的原因只记一次。时间可行是最后三列之和。", read("lead/breakdown.csv"),
              "window arm wait method n missing prior no_touch too_fast tied faded eligible silent wrong hit")
    yield add("独立行情", "按既有波段的方向分侧。未送达、无方向、反向都算漏报。触线秒是分钟内两种假定时刻。", read("coverage/waves.csv"),
              "window arm wait age method edge group total aligned opposite silent absent missed recall")
    yield add("判向与费用", "按各方法预测方向分侧。仓位滞后 15 和 10085 分钟仅用于敏感性检查。", s,
              "window arm wait age method side "+common)
    mon = read("results/monthly.csv.gz").query("age == 5 and method in ['X','B','fade','O']")
    yield add("分月", "逐月保留零样本。主版同一方向只看一个送达档，不跨档合计。", mon,
              "month window arm method wait side "+common)
    yield add("送达前比较", "加入最后可用仓位后的边际变化只看 X11 与 X10。仅主窗这一比较有区间，单位为百分点。", read("arrival/changes.csv"),
              "window arm wait method reference n method_right reference_right changed fixed damaged gain delta lo hi lost_voice regained")
    yield add("送达前判向", "所有方法权重冻结。更新只使用模拟收到前至少 1 分钟已经具备的输入。", read("arrival/summary.csv"),
              "window arm wait method side "+common)
    yield add("方向上限", "事后逐档可切换模型。最后一列是保留目标数时两档较低命中数的上界。并非可交易成绩。", read("limits.csv"),
              "window arm menu n need max2 max5 further2 further5 both only2 only5 neither target after_deletion retained_ceiling")
    yield add("提前上限", "事后可任选一个方向。两档冲突的时点最多只能让一档命中。仅考察严格提前，和单纯方向准确率分开看。", read("lead/timing.csv"),
              "window arm n same only2 only5 opposed neither target max_joint_hits max_retained")
    yield add("逐条核对", "主版两种到达预算，按决定时点、组别和延迟识别。方向 1 多、−1 空，实际 0 为平价或缺价。更新列共用计价。", trace(home),
              "d arm wait window X B actual result reason received entry_ms price end_ms end event after7 after15 suspect b at first_side fade O X10 X01 X11 B1 F1")
    yield add("首笔抽查", "每个有提醒的月份各组第一条。偏移为 0 代表收到，30 代表终点。逐笔编号按文本保存。", read("raw/prices.csv"),
              "month arm d wait offset planned first_ms id cents")
    yield add("训练时间", "各测试块之前取 540 天，标签结束至测试至少隔离 1 天。成交与持仓窗口不得借未来补值。", read("locked/training.csv"),
              "block age first last gap_minutes n up down")


def values(df):
    for row in df.itertuples(index=False, name=None):
        yield tuple(None if pd.isna(v) else v for v in row)


def make_xlsx(data, path):
    stamp = datetime(2026, 12, 29)
    opts = dict(strings_to_formulas=False, strings_to_urls=False, constant_memory=True)
    with xlsxwriter.Workbook(str(path), opts) as out:
        out.set_properties(dict(title="BTCUSDT · RG-M1", author="BTC Research", created=stamp))
        def style(**kw):
            return out.add_format(dict(font_name="Microsoft YaHei", font_size=10, valign="vcenter", **kw))
        title = style(bold=True, font_color="#FFFFFF", bg_color="#132D36", indent=1)
        note = style(font_color="#18524A", bg_color="#E3F1EC", indent=1)
        heading = style(bold=True, font_color="#FFFFFF", bg_color="#006D66", align="center")
        styles = {}
        for key, mask in [("std", "General"), ("pct", "0.00%"), ("num", "#,##0.00"),
                          ("diff", '+0.00;-0.00;0.00'), ("copy", "General")]:
            for j, color in enumerate(["#FFFFFF", "#F0F5F4"]):
                styles[key, j] = style(bg_color=color, num_format=mask, font_color="#153440",
                                       text_wrap=key == "copy", align="left" if key == "copy" else "center")
        for ix, (name, info, df) in enumerate(data, start=1):
            tab = out.add_worksheet(name)
            tab.set_tab_color("#006D66" if ix <= 8 else "#476579")
            tab.hide_gridlines(2)
            tab.set_zoom(90)
            tab.set_landscape()
            tab.fit_to_pages(1, 0)
            tab.repeat_rows(0, 2)
            tab.freeze_panes(3, 1 if name == "读表说明" else 3)
            tab.set_row(0, 30)
            tab.merge_range(0, 0, 0, len(df.columns)-1, f"RG-M1     /     {ix:02d}    {name}     •     BTCUSDT 永续历史模拟", title)
            tab.set_row(1, 25)
            tab.merge_range(1, 0, 1, len(df.columns)-1, info, note)
            tab.set_row(2, 26)
            formats = []
            for k, key in enumerate(df.columns):
                text = TITLES.get(key, key)
                if name == "提前上限":
                    text = dict(only2="仅快可行", only5="仅慢可行", neither="均不可行").get(key, text)
                space = {"说明": 112, "项目": 23, "best_ties": 44, "reason": 21, "id": 24, "menu": 16}.get(key, 0)
                width = max(len(text)*2+5, 14, space, 28 if key in TIMES else 0)
                tab.set_column(k, k, width)
                tab.write(2, k, text, heading)
                typ = ("pct" if key in PCT else "diff" if key in DELTA else "num" if key in NUMBER
                       else "copy" if key == "说明" else "std")
                formats.append([styles[typ, 0], styles[typ, 1]])
            tab.autofilter(2, 0, 2+len(df), len(df.columns)-1)
            for i, row in enumerate(values(df), start=3):
                tab.set_row(i, 49 if name == "读表说明" else 19)
                for k, x in enumerate(row):
                    check(tab.write(i, k, x, formats[k][i % 2]) == 0, ("workbook limit", name, i, k))


def readback(path, data):
    with ZipFile(path) as z:
        check(z.testzip() is None and not any("externalLinks" in name for name in z.namelist()), "package")
    book = openpyxl.load_workbook(path, read_only=True, data_only=False)
    check(book.sheetnames == [t[0] for t in data], "tabs")
    counts = {}
    cells = 0
    for name, note, df in data:
        ws = book[name]
        check(ws.max_row == len(df)+3 and ws.max_column == len(df.columns), (name, "size"))
        rows = ws.iter_rows(min_row=4)
        for i, (row, want) in enumerate(zip(rows, values(df), strict=True)):
            for k, (cell, expected) in enumerate(zip(row, want, strict=True)):
                cells += 1
                got = cell.value
                ok = got == expected
                if isinstance(expected, float) and isinstance(got, (int, float)):
                    ok = isclose(got, expected, abs_tol=1e-10, rel_tol=1e-13)
                check(ok and cell.data_type != "f", (name, i, k, got, expected))
        counts[name] = len(df)
    book.close()
    return dict(rows=counts, checked_data_cells=cells, sheets=len(data))


def generate(home, output):
    bundle = list(sheets(home))
    output.mkdir()
    figure(home, output/"btc-direction.png")
    path = output/"btc-direction.xlsx"
    make_xlsx(bundle, path)
    result = readback(path, bundle)
    write_json(output/"check.json", result)
    print(result)


if __name__ == "__main__":
    verify("RESULTS", "CHECKS", "CODE", "PAIRED", "PAIR_LOCK", "THRESHOLD")
    generate(HERE, Path(sys.argv[1]))
