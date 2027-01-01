from pathlib import Path
import sys,json
import pandas as pd

a = pd.read_csv(sys.argv[1])
ids = json.loads(Path(sys.argv[2]).read_text())
f = a[a.period!='context'].melt(id_vars=['period','venue','t','lo','hi'],
    value_vars=list(ids),var_name='method',value_name='side')
f['method'] = f.method.map(ids)
f[f.side!=0].sort_values(['period','venue','method','t']).to_csv(sys.argv[3],index=False)
