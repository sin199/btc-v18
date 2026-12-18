"""Create a local timestamped registration receipt only after explicit research-quality review.
Local hashes are not third-party timestamps; publish receipt separately after research-quality review.
"""
import argparse,hashlib,json,time
from pathlib import Path
HERE=Path(__file__).resolve().parent
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def manifest():
    return {p.name:sha(p) for p in sorted(HERE.iterdir()) if p.is_file() and p.name not in ('registration.json','TEST_RESULTS.md') and p.suffix in ('.py','.mjs','.md','.json')}
def registered(f):
    p=HERE/'registration.json'
    return p.exists() and (r:=json.loads(p.read_text()))['files']==manifest() and r['registered_ms']<f['start_ms']
def main():
    p=argparse.ArgumentParser();p.add_argument('--approve-reviewed-plan',action='store_true',required=True);a=p.parse_args()
    f=json.loads((HERE/'freeze.json').read_text());now=time.time_ns()//1000000
    if now>=f['start_ms']:raise SystemExit('deadline passed: a new future cohort must be reviewed, never backdate')
    with (HERE/'registration.json').open('x') as file:json.dump(dict(registered_ms=now,files=manifest()),file,indent=2)
if __name__=='__main__':main()
