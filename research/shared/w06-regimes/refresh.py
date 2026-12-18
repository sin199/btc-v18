"""Re-read only the exact failed OKX bar, without reissuing the signal."""
from pathlib import Path
import json
import time

import pandas as pd
from feeds import candles,clocks,F,write

HERE = Path(__file__).resolve().parent
m = json.loads((HERE/'shadow/times.json').read_text())
end = min(m.values())//F*F
initial = pd.read_csv(HERE/'shadow/bars.csv')
last = initial[(initial.t==end-F)&(initial.venue=='okx')]
assert len(last)==1 and not last.ok.item()
for offset in (120,240,960):
    out = HERE/'availability'/f'{offset}.csv'
    if out.exists():
        continue
    time.sleep(max(0,(end+offset*1000)/1000-time.time()))
    stamp = clocks()
    new = candles('okx',end-F,end)
    new['received_ms'] = int(time.time()*1000)
    new['seconds'] = (new.received_ms-end)/1000
    out.parent.mkdir(exist_ok=True)
    write(new.assign(**stamp),out)
    print(new.to_string(index=False),flush=True)
