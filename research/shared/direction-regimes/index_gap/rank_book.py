"""Static Excel supplement with Beijing timestamps, paired evidence, attrition and quality flags."""
from pathlib import Path
import sys
import pandas as pd

from .base import check,dump
from .book import LABELS,local,normalize,make,verify_workbook


def tables(root):
    def read(path):
        return pd.read_csv(root/path)
    tabs=[]
    def append(name,source,spec,caption):
        data=[]
        cols=[]
        types=[]
        for f in spec.split():
            key,title,*kind=f.split("/")
            value=source[key]
            if key in ("window","side","group"):
                value=value.map(lambda x:{1:"多",-1:"空"}.get(x,LABELS.get(x,x)))
            if key=="lag":
                value=(value-60)//60
            if key=="stage":
                value=value.map(dict(raw="去重原始",rejected="未通过",passed="过排名",local="过单钟冷却",
                    merged="过合并冷却",Z="Z 保留",matched="通过且有配对",unmatched="通过但无配对",
                    controls="较早对照",candidate="有原始候选",ranked="过排名",U="合并日历",O="O 保留",F="F 保留"))
                check(not value.isna().any(),"stage mapping")
            data.append(value)
            cols.append(title)
            types.append(kind[0] if kind else "s")
        body=pd.concat(data,axis=1)
        rows=[[normalize(v) for v in row] for row in body.itertuples(index=False,name=None)]
        check(rows and len(cols)==len(set(cols)),name)
        tabs.append((name,caption,cols,types,rows))

    pair=read("rank-results/paired.csv")
    key=pair.loc[pair.lo.notna()].copy()
    notes=[
        ["问题","同侧配对","同方向、同半年测试段、同一组原始时钟。通过排名者对比更早未通过者。"],
        ["结果",str(int(key.lo.gt(0).sum()))+" / 4 项下限大于零","只看主窗多空两档。两万次整月重抽，按通过者所在 UTC 月一起重抽。"],
        ["样本","2,193 组","主窗 2023.12 至 2026.05，近期 2026.06 至 11 月。两个延迟复用同一组。"],
        ["条件","过去 60 分钟至 7 天","最近一条未被用过的同组记录。保留 11 个未配对时点。匹配并未消除行情差异。"],
        ["打分","严格同向","模拟收到至 30 分钟后的首笔。十秒内缺价、平价都不算对。反向基线取此前一小时涨跌的反号。"],
        ["成本","每端 7 或 15 基点","按双端名义价格和历史资金费扣减。未计真实成交质量，阶段间存在重叠，均值不能累加。"],
        ["时间","展示用北京时间","配对明细为两组的模拟收到时刻，月份按 UTC 触发分钟。原始时间戳单位毫秒，价格为 USDT。"],
        ["波段","以独立波段计数","触线前 5 至 30 分钟有同向提醒才计覆盖。按第一处丢失计漏报。波段数与候选数分开。"],
        ["资料","只作标记","分钟标记为任一端首笔价或笔数异常，日标记为任一端日合计异常。两项都不删样本。"],
        ["用途","历史模拟","Z 保留旧方向，以两侧概率和挑时。重复使用历史，未调参数，未触碰在途数据。"]]
    append("读表",pd.DataFrame(notes,columns=["k","m","v"]),"k/项目 m/口径/l v/说明/w",
           "RG22   /   BTCUSDT 永续     同方向排名配对与漏报复核")
    prefix="window/分期 side/方向 lag/等候分钟/i "
    common=("n/样本数/i right/通过答对/i rate/通过正确率/p c_right/对照答对/i c_rate/对照正确率/p "
            "delta/正确率之差/p lo/下限/p hi/上限/p both/都对/i neither/都错/i only_passed/仅通过对/i only_control/仅对照对/i ")
    append("匹配效果",pair.sort_values(["window","side","lag"]),prefix+common+
           "fade_right/通过反向对/i c_fade_right/对照反向对/i agree/通过同基线/i c_agree/对照同基线/i "
           "gap_median/间隔中位分钟/f cross_month/跨月配对/i missing/通过缺价/i c_missing/对照缺价/i flat/通过平价/i "
           "c_flat/对照平价/i resamples/有效重抽/i",
           "前者为通过排名组，后者为未通过的匹配组。多空共四项主比较给出 98.75% 区间，其余只列数值。")
    append("匹配成本",pair,prefix+"n/配对数/i priced/有价/i c_priced/对照有价/i charged/跨资金费/i "
           "c_charged/对照跨费/i gross/毛基点/f c_gross/对照毛基点/f funding/资金费支出/f c_funding/对照费支出/f "
           "net/每端七基点后/f c_net/对照七基点后/f stress/每端十五后/f c_stress/对照十五后/f "
           "fade_net/逆一小时净基点/f c_fade_net/对照逆一小时净基点/f",
           "按有价且方向非零的样本计算平均基点。正的资金费为支出，负的为收入。")
    for name,stem in [("分阶段","stages"),("逐月","calendar")]:
        append(name,read("rank-results/"+stem+".csv"),prefix+("month/触发月份 " if name=="逐月" else "")+
               "stage/阶段 n/时点/i right/方向正确/i right_rate/方向正确率/p fade_right/逆一小时正确/i fade_rate/基线正确率/p "
               "agree/同基线/i silent/基线无方向/i flat/平价/i missing/缺价/i suspect/分钟标记/i day_mismatch/日标记/i "
               "priced/有价/i charged/跨资金费/i gross/毛基点/f funding/资金费/f net/七基点后/f stress/十五基点后/f "
               "fade_net/基线七基点后/f fade_stress/基线十五后/f",
               "分组按原方向。所有时点均计入正确率分母。未通过组含较早对照，阶段和汇总行不能相加。")
    p=read("rank-results/pairs.csv.gz").sort_values(["t","lag"]).copy()
    for k,u in [("","t"),("c_","control")]:
        p[k+"when"]=local(p[u]+1000*p.lag)
        for col in ("entry","end"):
            p[k+col]=p[k+col].replace(0,float("nan"))/100
        p[k+"fade60"]=p[k+"fade60"].map({1:"多",-1:"空",0:"无"})
    append("逐对核查",p,prefix+"when/通过模拟收到/t c_when/较早对照收到/t gap_minutes/相隔分钟/i clocks/原始时钟 "
           "right/通过正确/i c_right/对照正确/i difference/命中之差/i entry/通过入口/m end/通过终点/m c_entry/对照入口/m "
           "c_end/对照终点/m fade60/通过基线 c_fade60/对照基线 net/通过七基点后/f c_net/对照七基点后/f stress/通过十五后/f "
           "c_stress/对照十五后/f suspect/分钟标记/i c_suspect/对照分钟标记/i day_mismatch/日标记/i c_day_mismatch/对照日标记/i "
           "local/单钟保留/i merged/合并保留/i Z/最终Z/i t/通过时间戳/u control/对照时间戳/u",
           "每对各给两档延迟。按通过时刻排列。收盘判断后才开始等候，表内为计划收到时间，实际首笔另见逐对原表。")
    missing=read("rank-lock/decisions.csv.gz")
    missing=missing.loc[(missing.passed==1)&(missing.control==0)].copy()
    missing["when"]=local(missing.t+60000)
    missing["why"]=missing.status.map(dict(too_old="早于七天",no_predecessor="没有合格前序记录"))
    append("缺少对照",missing,"window/分期 side/方向 when/判断结束/t clocks/时钟 why/原因/l local/单钟保留/i "
           "merged/合并保留/i Z/最终Z/i t/时间戳/u","仍计入通过组及相应的后续阶段，未参与配对差异。")
    fp="window/分期 group/波段 lag/等候分钟/i edge/触线秒/i "
    append("漏报归因",read("attrition/reasons.csv"),fp+"method/末端方法 total/全部波段/i boundary/边界/i history/资料不足/i "
           "range/振幅超限/i clock/无触发/i rank/未过排名/i local_cooldown/单钟冷却/i global_cooldown/合并冷却/i "
           "silent/末端沉默/i opposite/反向/i aligned/同向/i","每个波段只计一次。触线秒 0 和 59 为两种时刻假设。")
    append("波段方向",read("attrition/signs.csv"),fp+"stage/阶段 total/全部波段/i empty/无时点/i only_same/只同向/i "
           "only_against/只反向/i both/多空都有/i","仅用于解释沉默与反向来自哪一步。需要事先知道发生波段，不能据此判断候选方向准确率。")
    append("资料核对",read("rank-market/days.csv"),"date/日期 records/逐笔总数/i candle_trades/分钟合计/i minutes/有成交分钟/i "
           "different_count/笔数相异分钟/i different_price/首价相异分钟/i unusable/窗口缺价分钟/i",
           "UTC 自然日，逐笔档案与分钟记录交叉。全日差异未必涉及候选的入口或终点。")
    append("换价影响",read("quote-impact/ranges.csv"),prefix+"stage/阶段 n/时点/i right/逐笔对/i candle_right/分钟对/i "
           "entry_price/入口价异/i end_price/终点价异/i changed/价格相异/i availability/可用性异/i "
           "removed/对变错/i added/错变对/i narrow/端点可疑/i narrow_min/端点最少对/i narrow_max/端点最多对/i "
           "broad/含异常日/i broad_min/含日最少对/i broad_max/含日最多对/i",
           "分钟开盘只作对账。最少和最多是把已知疑点全算错或全算对。入口和终点可能同时有异。")
    append("区间对账",read("quote-impact/difference.csv"),prefix+"n/配对数/i observed/逐笔差/p candle/分钟差/p "
           "narrow_lo/端点最小差/p narrow_hi/端点最大差/p broad_lo/含日最小差/p broad_hi/含日最大差/p",
           "通过组减较早对照的正确率差，保留所有配对。这里给出资料疑点的极端情形，无抽样含义。")
    return tabs


def run(root,output,report):
    make(output,tables(root))
    result=verify_workbook(output,tables(root))
    dump(result,report)
    print(result)


if __name__=="__main__":
    run(*map(Path,sys.argv[1:]))
