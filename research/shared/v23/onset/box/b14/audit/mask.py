import json,sys
import pandas as pd
from pathlib import Path
r = pd.read_csv(sys.argv[1])
ids = json.loads(Path(sys.argv[2]).read_text())
d = r[r.period!='context'].melt(id_vars=['period','venue','t','lo','hi'],value_vars=list(ids),var_name='method',value_name='side')
d.method=d.method.map(ids)
d[d.side!=0].sort_values(['period','venue','method','t']).to_csv(sys.argv[3],index=False)
