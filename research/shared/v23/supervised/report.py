"""Build the offline mobile report using evaluated rows only."""
import json
import sys
from pathlib import Path
import pandas as pd

folder=Path(sys.argv[1])
frame=pd.read_csv(folder/'calls.csv')
keys=['venue','method','side','beijing','reference','lower','upper','lower_open','upper_open',
      'stop','entry','goal','early','joint','filled','status','lead_min','strict_joint',
      'bracket','exit_reason','score','threshold','first35_side','first35_bar']
for h in (30,45,60):
    keys.extend(f'{x}{h}' for x in ['right','net','long','short','best'])
rows=json.loads(frame[keys].to_json(orient='records',double_precision=8))
template=Path(__file__).with_name('report.html').read_text()
(folder/'V23-training.html').write_text(template.replace('/*DATA*/[]',json.dumps(rows,separators=(',',':'))))
