"""Join immutable per-bar prediction files for offline evaluation; do not invent missing rows."""
import argparse,json
from pathlib import Path
def main():
    p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('output',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);p.add_argument('--mode',choices=['price','full'],required=True);a=p.parse_args()
    rows=sorted((json.loads(p.read_text()) for p in a.directory.glob(f'{a.venue}-{a.mode}-*.json')),key=lambda r:r['t'])
    if not rows or len({r['t'] for r in rows})!=len(rows) or any(r['venue']!=a.venue or r['mode']!=a.mode or r.get('fixture',True) for r in rows):raise ValueError('invalid sealed rows')
    with a.output.open('x') as f:
        for r in rows:f.write(json.dumps(r,separators=(',',':'),allow_nan=False)+'\n')
if __name__=='__main__':main()
