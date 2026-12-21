"""Optional publication figure. The two blocks show disjoint trading dates."""
import csv
from datetime import datetime, timezone
import gzip
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

from market import write_table

INK, TEAL, RED, SOFT = "#15395c", "#12a391", "#f0b492", "#526985"


def daily(frozen):
    for period in ("E","L"):
        with gzip.open(frozen/period/"clock.csv.gz","rt") as f:
            grid = list(csv.DictReader(f))
        for j in range(0,len(grid),288):
            day = grid[j:j+288]
            stamp = datetime.fromtimestamp(int(day[0]["T"])/1000,timezone.utc).date()
            assert len(day)==288 and all(not r["R"] or r["H"] for r in day)
            original = sum(bool(r["R"]) for r in day)
            gained = sum(bool(r["H"]) and not r["R"] for r in day)
            yield period,stamp,original,gained,288-original-gained


def draw(frozen,target):
    rows = list(daily(frozen))
    target.mkdir()
    write_table(target/"daily.csv","window utc_date common gained unavailable",rows)
    pic = Image.new("RGB",(1400,534),"white")
    g = ImageDraw.Draw(pic)

    def label(x,y,text,pt=19,color=INK,bold=False,anchor="lm"):
        face = "Bold" if bold else "Regular"
        font = ImageFont.truetype(f"/usr/share/fonts/opentype/noto/NotoSansCJK-{face}.ttc",pt,index=2)
        g.text((x,y),text,font=font,fill=color,anchor=anchor)

    label(44,42,"V22-07   每天有多少个时点能计算原信号？",32,bold=True)
    label(45,89,"每根柱为一个 UTC 日，共 288 个五分钟时点。可判包括明确观望。",20,SOFT)
    for x,c,t in [(845,INK,"原来可判"),(1015,TEAL,"新增可判"),(1185,RED,"仍缺输入")]:
        g.rectangle((x,78,x+20,98),fill=c)
        label(x+30,87,t)
    for n in (0,72,144,216,288):
        label(73,426-n*.875,str(n),17,SOFT,anchor="rm")
    for key,x0,title in [("E",90,"2022 年 1 月 1 日至 4 月 30 日"),("L",978,"2024 年 10 月 22 日至 12 月 14 日")]:
        part = [r for r in rows if r[0]==key]
        label(x0,142,title,20,bold=True)
        for j,(_,d,r,a,b) in enumerate(part):
            x = x0+7*j
            y = 426
            for count,c in ((r,INK),(a,TEAL),(b,RED)):
                delta = count*.875
                if count:
                    g.rectangle((x,round(y-delta),x+5,round(y)-1),fill=c)
                y -= delta
            if j==0 or d.day==1:
                label(x,449,d.strftime("%m/%d"),17,SOFT)
        old = sum(r[2]==0 for r in part)
        new = sum(r[4]==288 for r in part)
        complete = sum(r[4]==0 for r in part)
        label(x0,497,f"整日缺测 {old} → {new} 天    ·    完整覆盖 {complete}/{len(part)} 天",19,bold=True)
    pic.save(target/"daily.png")


if __name__ == "__main__":
    draw(*map(Path,sys.argv[1:]))
