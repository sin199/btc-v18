"""Single source of display rows for the mobile summary and the offline audit workbook."""
from pathlib import Path
import pandas as pd
from .base import HERE,OLD,check

A = HERE/"results"
B = HERE/"stagger"
C = B/"results"
D = HERE/"delivery"
NAMES = {"K":"K 同分钟","X":"X 同刻改向","L":"L 先盘整","R":"R 先翻倍"}
WIN = {"primary":"主窗","recent":"近期"}
SIDE = {"all":"全部","long":"看多","short":"看空","up":"上涨","down":"下跌"}
MODEL = dict(O="原方向",P="仅价格",A="价与总净量",X="加入五秒顺序",J="打乱顺序",
             D="仅顺序",E="短观测",G="同向才发",long="固定多",short="固定空",
             move15="顺15分",fade15="逆15分",perp="顺合约净量",spot="顺现货净量",
             fade_perp="逆合约净量",fade_spot="逆现货净量",last="顺1分",fade1="逆1分",
             flow5="顺5分主动量",counter5="逆5分主动量",best_simple="最强简单对照",K="K 同分钟")


def display(a,b):
    x = a[(a.clock=="K")&(a.method=="X")].copy()
    x["arm"] = "X"
    z = b[b.method=="O"].copy()
    z["arm"] = z.clock
    return pd.concat([z,x],ignore_index=True)


def combined(file):
    return display(pd.read_csv(A/file),pd.read_csv(C/file))


def waves():
    u = pd.read_csv(A/"waves.csv")
    v = pd.read_csv(B/"misses/events.csv")
    x = u[(u.clock=="K")&(u.method=="X")].copy()
    x["arm"] = "X"
    x["found"] = x.new
    v["arm"] = v.clock
    return pd.concat([v,x],ignore_index=True)


class Review:
    def __init__(self):
        self.summary = combined("summary.csv").sort_values(["window","arm","mode","group","lag"])
        self.first = self.summary[self.summary["mode"]=="first"].set_index(["window","arm","group","lag"])
        self.month = combined("monthly.csv").sort_values(["month","arm"])
        self.limit = combined("ceilings.csv").set_index(["window","arm"])
        self.wave = waves().sort_values(["window","arm","lag","edge","group"])
        self.trace = pd.read_csv(D/"curve.csv.gz")
        self.robust = pd.read_csv(D/"stable.csv").set_index(["window","method","group"])
        self.ci = pd.concat([pd.read_csv(A/"intervals.csv").assign(arm="X",model="X"),
                             pd.read_csv(C/"intervals.csv").assign(arm="L",model="L")])
        self.check()

    def point(self,win,c,lag,group="all"):
        return self.first.loc[(win,c,group,lag)]

    def path(self,win,c,lag,group="all"):
        u = self.trace
        matches = u[(u.window==win)&(u.method==c)&(u.lag==lag)&(u.group==group)]
        check(len(matches)==1,"delay slice")
        return matches.iloc[0]

    def check(self):
        for w in WIN:
            for c in NAMES:
                for s in ("all","long","short"):
                    z = self.robust.loc[w,c,s]
                    for lag in [180,210,270,360]:
                        a = self.point(w,c,lag,s)
                        p = self.path(w,c,lag,s)
                        for k in ("n","right","flat","missing","pre_move","early","priced","funded",
                                  "first_fast","no_touch","tie","first","first_wrong","positive",
                                  "stress_positive","net_bp","funding_bp","stress_bp","gross_bp"):
                            alias = {"first_fast":"fast","first":"first_correct","first_wrong":"first_opposite"}
                            check(abs(a[alias.get(k,k)]-p[k])<1e-10,(w,c,s,lag,k))
                        check(z.n==a.n,"stability denominator")
                m = self.month[(self.month.window==w)&(self.month.arm==c)]
                r = self.robust.loc[w,c,"all"]
                check(len(m)==(18 if w=="primary" else 6) and r.n==m.n.sum() and
                      r.right_ends==m.both_right.sum() and r.early_ends==m.both_early.sum(),
                      "calendar and delay endpoints")

    def details(self):
        q = pd.concat([pd.read_csv(OLD/"market/quotes.csv.gz"),pd.read_csv(B/"market/quotes.csv.gz")])
        q = q.drop_duplicates(["t","lag"]).set_index(["t","lag"])
        rows = combined("ledger.csv.gz")
        a = rows[rows.lag==180].set_index(["t","arm"])
        b = rows[rows.lag==360].set_index(["t","arm"])
        marks = pd.read_csv(D/"individual.csv.gz").set_index(["t","method"])
        src = pd.read_csv(B/"locked/selected.csv").set_index("t")
        out = []
        def side(d):
            return "多" if d==1 else ("空" if d==-1 else "平或无价")
        for key,r in a.sort_index().iterrows():
            t,c = key
            old = src.loc[t]
            more = marks.loc[key]
            delay = 90 if c=="X" else 60
            stamp = pd.Timestamp(t,unit="ms",tz="UTC")
            local = stamp.tz_convert("Asia/Shanghai")+pd.Timedelta(seconds=delay)
            row = [WIN[r.window],NAMES[c],stamp.strftime("%Y-%m-%d %H:%M"),side(r.d),
                   local.strftime("%Y-%m-%d %H:%M:%S"),side(old.fade15)]
            for lag,v in [(180,r),(360,b.loc[key])]:
                raw = q.loc[t,lag]
                first = ("缺价" if raw.entry==0 else "未触线" if raw.hit_sec<0 else "同秒双触"
                         if raw.first_side==0 else "先对" if raw.first_side==r.d else "先反")
                row.extend([raw.entry/100 if raw.entry else None,raw.end/100 if raw.end else None,
                            "缺价" if not raw.end or not raw.entry else "平" if not v.truth else
                            "对" if v.right else "错",first,"是" if v.early else "否",v.net_bp])
            row.extend([more.first_n,more.right_n,more.early_n,old.distance])
            out.append(row)
        check(len(out)==2213,"audit detail rows")
        return out
