"""Build the private view and preserve the previous brief. Use an empty output dir."""
import argparse
import csv
import gzip
import hashlib
from html import escape
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
V19 = HERE.parent / 'v19-live'
WEB = HERE.parents[2] / 'web'
BRIEF = HERE.parent / 'btc-brief'
EVIDENCE = HERE.parent / 'w09-diagnosis' / 'results'


def require(test, message):
    if not test:
        raise ValueError(message)


def history():
    """The reference population is every W09 Clean call, split by venue and side."""
    by_venue = {'bn': [], 'okx': []}
    with gzip.open(EVIDENCE/'calls.csv.gz', 'rt', newline='') as src:
        for r in csv.DictReader(src):
            if (r['period'], r['policy']) != ('main', 'Clean'):
                continue
            side, entry, exit_price = int(r['side']), float(r['entry']), float(r['finish'])
            require(side in (-1, 1) and min(entry, exit_price) > 0, 'Bad price or direction')
            a = entry * (1 + side*.0002)
            b = exit_price * (1 - side*.0002)
            net = (side*10000*(b-a)-5*(a+b))/entry
            require(abs(net-float(r['net_bp'])) < 1e-6, 'Net return mismatch')
            by_venue[r['venue']].append((r['utc'], side, side*(exit_price-entry)>0, net>0))
    with (EVIDENCE/'summary.csv').open(newline='') as src:
        ref = {(r['venue'], int(r['side'])): r for r in csv.DictReader(src)
               if (r['period'],r['policy']) == ('main','Clean')}
    result = {}
    for venue, rows in by_venue.items():
        require(len({r[0] for r in rows}) == len(rows), 'Duplicate call')
        result[venue] = {}
        for side in (0, 1, -1):
            group = [r for r in rows if not side or side == r[1]]
            n, right, wins = len(group), sum(r[2] for r in group), sum(r[3] for r in group)
            row = ref[venue, side]
            require(n == int(row['sent']) and n > 0 and
                    abs(right/n-float(row['accuracy'])) < 1e-9 and
                    abs(wins/n-float(row['positive'])) < 1e-9, 'W09 evidence mismatch')
            result[venue][side] = dict(n=n, right=right, wins=wins)
    return result


def frozen(out):
    manifest = {p.removeprefix('./'): sha for sha, p in
                (line.split() for line in (V19/'DIST.sha256').read_text().splitlines())}
    (out/'v18').mkdir()
    for name in ['onset.mjs','models.json','journal.mjs','v18/review.mjs','v18/market.mjs','v18/engine.mjs','v18/okx.json','v18/bn.json']:
        src = (WEB if name.startswith('v18/') else V19) / Path(name).name
        require(hashlib.sha256(src.read_bytes()).hexdigest() == manifest[name], name)
        shutil.copyfile(src, out/name)
    return manifest['models.json']


def build(out, full):
    out.mkdir(parents=True, exist_ok=True)
    require(not any(out.iterdir()), 'Use an empty output directory')
    if full:
        url = urlsplit(full)
        require(url.scheme == 'https' and url.hostname and url.hostname.endswith('.chatgpt.site')
                and url.netloc == url.hostname and url.path in ('', '/') and not url.query and not url.fragment,
                'Expected the private V19 site origin')
    subprocess.run([sys.executable,'-B',str(BRIEF/'build.py'),str(out/'brief.html')]
                   + (['--dashboard-stdin'] if full else []), check=True, input=full, text=True)
    old = (out/'brief.html').read_text()
    require(old.count('<header>') == 1, 'Missing brief header')
    old = old.replace('<header>', '<header><a href="./">实时判断</a>', 1)
    (out/'brief.html').write_text(old)
    source = frozen(out)
    stats = json.dumps(history(), separators=(',', ':'))
    template = (HERE/'index.html').read_text()
    full_link = '<a href="'+escape(full)+'" target="_blank" rel="noreferrer">完整看板</a>' if full else ''
    for tag, content in [('@@HISTORY@@',stats),('@@MODELS@@',(out/'models.json').read_text().strip()),('@@HASH@@',source),('@@FULL@@',full_link)]:
        require(template.count(tag) == 1, tag)
        template = template.replace(tag, content)
    (out/'index.html').write_text(template)
    for name in ['live.mjs','view.mjs','forward.mjs','direction.mjs','paper.mjs','answers.mjs','style.css']:
        shutil.copyfile(HERE/name, out/name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('out', type=Path)
    parser.add_argument('--dashboard-stdin', action='store_true')
    args = parser.parse_args()
    build(args.out, sys.stdin.readline().strip() if args.dashboard_stdin else '')
