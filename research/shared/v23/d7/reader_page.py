"""Create a fully self-contained read-only V23 study page. No exchange calls or user ledger."""
import argparse
import html
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

import evidence
from evidence_rows import require
import reading as r

HERE=Path(__file__).resolve().parent
TEMPLATE=HERE/'reader'
RESULTS='research/shared/v23/d7/results/'
ZIP='V23-OKX-D7-evidence.zip'
WORKBOOK='V23-OKX-D7.xlsx'
TARGET='V23-D7.html'


def safe(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('&','\\u0026').replace(
        '<','\\u003c').replace('>','\\u003e').replace('\u2028','\\u2028').replace('\u2029','\\u2029')


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def table(header,rows):
    return ('<table class="gates"><thead><tr>'+
            ''.join('<th scope="col">'+html.escape(c)+'</th>' for c in header)+
            '</tr></thead><tbody>'+''.join('<tr><th scope="row">'+html.escape(title)+'</th>'+
            ''.join('<td>'+cell+'</td>' for cell in cells)+'</tr>' for title,*cells in rows)+'</tbody></table>')


def verdicts(doc):
    chips=[]
    gates=[]
    values=[r.gate_values(doc,c) for c in ('delay2','delay5')]
    def badge(flag):
        return ('<span class="positive">通过</span>' if flag is True else
                '<span class="warning">未通过</span>' if flag is False else '<span>待到期</span>')
    for clock in ('delay2','delay5'):
        g=doc['comparisons']['30'][clock]['all']['g3']
        checks=doc['outcome'][clock]
        chips.append(f'<article><div class="row">{r.CLOCKS[clock]} {badge(checks["passed"])}</div>'
                     f'<strong>{r.percentage(g["accuracy"])}</strong>'
                     f'<span>正确 {g["correct"]} / 已核 {g["checked"]}</span>'
                     f'<small>缺测 {g["missing"]} · 观望 {g["watch"]}</small></article>')
    for i,(name,label) in enumerate(r.GATES):
        cells=[]
        for j,clock in enumerate(('delay2','delay5')):
            check=doc['outcome'][clock]
            flag=check['tests'][name] if doc['summary']['final'] else None
            cells.append(badge(flag)+'<small>'+html.escape(values[j][i])+'</small>')
        gates.append((label,*cells))
    now=[]
    for h in r.TERMS:
        cells=[]
        for m in ('g2','g3'):
            x=doc['comparisons'][h]['display']['all'][m]
            cells.append(r.fraction(x['correct'],x['checked'])+'<span>'+r.percentage(x['accuracy'])+'</span>')
        now.append((h+' 分钟',*cells))
    return {'GATE':table(['预设条件','晚 2 分钟','晚 5 分钟'],gates),
            'NOW':table(['期限','G2 对照','G3 候选'],now),'DELAYS':''.join(chips)}


def public_links(commit,root):
    require(re.fullmatch(r'[0-9a-f]{40}',commit),'result revision')
    subprocess.run(['git','merge-base','--is-ancestor',commit,'origin/research/shared'],cwd=HERE,check=True)
    for name in (ZIP,WORKBOOK):
        content=subprocess.check_output(['git','show',commit+':'+RESULTS+name],cwd=HERE)
        require(content==(root/name).read_bytes(),'study attachment bytes')
    raw='https://raw.githubusercontent.com/sin199/btc-v18/'+commit+'/'+RESULTS
    source='https://github.com/sin199/btc-v18/tree/'+commit+'/research/shared/v23/d7'
    links=(f'<a class="download" href="{raw+WORKBOOK}">下载中文 Excel</a>'
           f'<a href="{raw+ZIP}">原件与离线核验包</a>'
           f'<a href="{source}" target="_blank" rel="noopener noreferrer">研究源码</a>')
    return links,'ZIP SHA-256 · '+digest(root/ZIP)


def render(data,*,commit=None,root=None):
    report=data['report']
    m=report['summary']
    if m['final']:
        require(commit and root,'only published evidence may be linked')
        require(not data['states'].get('pending') and m['elapsed']==m['planned']==265 and
                report['outcome']['passed'] in (True,False),'unfinished data')
        links,tag=public_links(commit,root)
    else:
        require(not commit and not root,'interim reports have no public links')
        links,tag='内部测试，不能公开发布。',''
    counts=[('合格签发',m['issues']),('漏发',m['missingIssues']),('候选缺源',m['missingInputs']),
            ('相邻成交对',data['states'].get('verified',0))]
    payload={'report':report,'metrics':data['brief']['metrics'],'slots':r.signals(data)}
    proof=data.get('external')
    note=(f"合格原件中，{proof['confirmed']} / {proof['accepted']} 份的摘要在各自 30 分钟目标前已到达远端。"
          if proof else '提前摘要的全窗口核对尚未完成。')
    replacements={'STAMPS':note,'STYLE':(TEMPLATE/'style.css').read_text(encoding='utf8'),
                  'APP':(TEMPLATE/'app.js').read_text(encoding='utf8'),
                  'DATA':safe(payload),'BADGE':'研究结束' if m['final'] else '内部试算',
                  'TITLE':r.gate_summary(report),'SCOPE':''.join(
                     f'<div><b>{n:,}</b><span>{label}</span></div>' for label,n in counts),
                  'LINKS':links,'HASH':tag,'CUTOFF':r.beijing(m['asOf']).isoformat(sep=' ',timespec='milliseconds'),
                  **verdicts(report)}
    body=(TEMPLATE/'template.html').read_text(encoding='utf8')
    for key,val in replacements.items():
        marker='@@'+key+'@@'
        require(body.count(marker)==1,'template '+key)
        body=body.replace(marker,val)
    require('@@' not in body,'unresolved marker')
    return body.encode('utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('ledger','score','extra','output'):
        p.add_argument(k,type=Path)
    p.add_argument('--preview',action='store_true')
    p.add_argument('--index',type=Path)
    p.add_argument('--commit')
    p.add_argument('--root',type=Path)
    a=p.parse_args()
    require(not a.output.exists(),'output already exists')
    checked=evidence.validate(a.ledger,a.score,a.extra,preview=a.preview,index=a.index)
    payload=render(checked,commit=a.commit,root=a.root)
    with a.output.open('xb') as f:
        f.write(payload)
    print(json.dumps(dict(bytes=len(payload),sha256=digest(a.output),final=not a.preview)))
