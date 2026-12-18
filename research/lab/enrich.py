"""Attach participant-proposed features with individual source hashes and availability.
Creates a new snapshot, never changes the base. Feature math/provenance requires reviewer audit."""
import argparse,copy
from core import *
from data import load,snapshot
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('dataset',type=Path);p.add_argument('feature_rows',type=Path);p.add_argument('output',type=Path);a=p.parse_args()
    m,rows,fund=load(a.dataset);by={(r['venue'],r['t']):r for r in rows};seen=set()
    for r in jsonl(a.feature_rows):
        k=(r['venue'],r['t']);name=identifier(r['name']);key=k+(name,)
        need(k in by and key not in seen,'duplicate or orphan feature');seen.add(key)
        x={z:r[z] for z in ('value','available_ms','source_sha')}
        dest=by[k].setdefault('features',{});need(name not in dest,'feature already exists; use a versioned name');dest[name]=x
    snap=snapshot(a.output,rows,fund,{'base':m['dataset_id'],'feature_file':sha(a.feature_rows)})
    print(snap['dataset_id'])
if __name__=='__main__':main()
