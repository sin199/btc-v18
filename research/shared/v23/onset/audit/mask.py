"""Generate de-identified full grids for a second implementation."""
import json
from pathlib import Path
import sys
import pandas as pd

def mask(src, dst, mapping):
    f = pd.read_csv(src)
    a = f.melt(id_vars=['period','venue','t'], value_vars=list(mapping),
               var_name='method', value_name='side').dropna()
    a['method'] = a.method.map(mapping)
    a['side'] = a.side.astype(int)
    a.sort_values(['period','venue','method','t']).to_csv(dst, index=False,
        compression={'method':'gzip','mtime':0})


if __name__ == '__main__':
    mask(sys.argv[1], sys.argv[2], json.loads(Path(sys.argv[3]).read_text()))
