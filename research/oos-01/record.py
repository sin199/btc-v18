"""Seal a single current bar only. Never backfill predictions or overwrite sealed rows."""
import argparse,subprocess,tempfile,sys,json,time,hashlib
from pathlib import Path
HERE=Path(__file__).resolve().parent
def main():
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);p.add_argument('directory',type=Path);p.add_argument('--venue',choices=['bn','okx'],required=True);p.add_argument('--mode',choices=['price','full'],required=True);p.add_argument('--extras',type=Path);a=p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        out=Path(d)/'decisions.jsonl'
        cmd=[sys.executable,str(HERE/'predict.py'),str(a.bars),str(out),'--venue',a.venue,'--mode',a.mode]
        if a.extras:cmd+=['--extras',str(a.extras)]
        subprocess.run(cmd,check=True)
        r=json.loads(out.read_text().splitlines()[-1]);now=time.time_ns()//1000000
        if not r['end']<=now<=r['end']+60000:raise SystemExit('not current bar; no retrospective sealing')
        r['recorded_ms']=now;r['input_sha']=hashlib.sha256(a.bars.read_bytes()).hexdigest()
        if a.extras:r['extra_sha']=hashlib.sha256(a.extras.read_bytes()).hexdigest()
        a.directory.mkdir(parents=True,exist_ok=True)
        with (a.directory/f"{a.venue}-{a.mode}-{r['t']}.json").open('x') as f:json.dump(r,f,allow_nan=False)
if __name__=='__main__':main()
