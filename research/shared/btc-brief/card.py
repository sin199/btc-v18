"""Export the two-venue comparison as a PNG for offline reading."""
from functools import lru_cache
from pathlib import Path
import sys
from PIL import Image, ImageDraw, ImageFont
from build import W9, build_data, one, close

ink, green, coral = '#0D363B', '#047667', '#B63E24'
muted, edge, white = '#536A6C', '#DBE5E0', '#FFFFFF'
mint, pale = '#B7F2D3', '#F3F6F2'
image = Image.new('RGB', (1080, 1550), pale)
canvas = ImageDraw.Draw(image)


@lru_cache(None)
def font(size, bold):
    w = 'Bold' if bold else 'Regular'
    return ImageFont.truetype('/usr/share/fonts/opentype/noto/NotoSansCJK-' + w + '.ttc', size, index=2)


def label(x, y, value, size=32, color=ink, bold=False, align='l'):
    f = font(size, bold)
    bounds = canvas.textbbox((x, y), value, font=f, anchor=align + 'm')
    if bounds[0] < 0 or bounds[2] > image.width or bounds[1] < 0 or bounds[3] > image.height:
        raise ValueError((bounds, value))
    canvas.text((x, y), value, font=f, fill=color, anchor=align+'m')


def rect(x, y, w, h, r, c):
    canvas.rounded_rectangle((x,y,x+w,y+h),radius=r,fill=c)


def line(y):
    canvas.line((84,y,996,y),fill=edge,width=2)


def main(path):
    data = build_data()['clean']
    rows = [one(W9+'summary.csv', venue=k, period='main', policy='Clean', side=0) for k in data]
    close(32, rows[0]['early'])
    close(35, rows[1]['early'])
    label(49,60,'BTC 永续信号   /   研究简报',36,ink,True)
    label(1031,60,'2026.12.18',31,muted,False,'r')
    rect(42,115,996,282,32,ink)
    label(84,166,'V19  模拟观察     ·     不接交易账户',29,mint,True)
    label(84,243,'预警有进展，盈利还没突破',60,white,True)
    label(84,311,'这 90 天，V19 比 V18 提前预警成功的次数更多。',34,white)
    label(84,358,'换到更早的 180 天，这个优势消失了。',34,white)
    label(48,466,'每次模拟 10,000 USDT，结果如何？',42,ink,True)
    label(50,524,'V19 修订回放   ·   2026.09.17 – 12.15   ·   90 天',30,muted)
    rect(42,581,996,533,27,white)
    label(84,634,'同一套规则',30,muted)
    for x,v in zip([622,990],['币安','OKX']):
        label(x,634,v,36,ink,True,'r')
    line(681)
    fields = [
        ('提醒总数',lambda r:r['sent']+' 次'),
        ('方向猜对',lambda r:str(round(int(r['sent'])*float(r['accuracy'])))+' 次'),
        ('扣费后赚钱',lambda r:str(round(int(r['sent'])*float(r['positive'])))+' 次'),
        ('每笔平均盈亏',lambda r:'−'+format(-float(r['net_bp']),'.2f')),
        ('抓到大行情',lambda r:r['hits']+' / '+r['events']+' 次')]
    for j,(name,fmt) in enumerate(fields):
        y = 724+j*82
        if j==3:
            rect(64,y-38,952,78,14,'#FDF0EA')
        label(84,y,name,35,ink,j==3)
        for x,row in zip([622,990],rows):
            label(x,y,fmt(row),43 if j==3 else 36,coral if j==3 else ink,True,'r')
    label(52,1185,'能提前 10 分钟抓到多少次？',40,ink,True)
    label(1030,1186,'V18 → V19',30,muted,True,'r')
    for y,venue,display in [(1261,'bn','币安'),(1341,'okx','OKX')]:
        a,b = data[venue]['prev'],int(rows[int(venue=='okx')]['early'])
        label(52,y,display,35,ink,True)
        rect(190,y-22,540,44,9,edge)
        rect(190,y-22,b*15,44,9,green)
        rect(190,y-22,a*15,44,9,'#95CFC1')
        label(1024,y,f'{a} → {b} 次',34,ink,True,'r')
    label(50,1426,'大行情指一小时涨跌至少 1% 的新一轮波动。',29,muted)
    label(50,1468,'提醒后等 5 分钟入场，持有 55 分钟。每边手续费 0.05%，',29,muted)
    label(50,1510,'滑点 0.02%。金额单位为 USDT，未计资金费。仅供历史复盘。',29,muted)
    image.save(path)


if __name__=='__main__':
    main(Path(sys.argv[1]))
