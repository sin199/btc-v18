"""From checked inputs to all decision rows, including explicit abstentions."""
import argparse
from collections import defaultdict
from pathlib import Path
import tempfile

from base10 import np,pd,build,load,VENUES
from launch import all_scores
from evaluate10 import analyze


def save(out,tables):
    out.mkdir(parents=True,exist_ok=False)
    for name,rows in tables.items():
        df = pd.concat(rows,ignore_index=True) if isinstance(rows[0],pd.DataFrame) else pd.DataFrame(rows)
        for col in ('e','i','WithOI','NoOI','WithOI_ready'):
            if col in df:
                df[col] = df[col].astype('Int64')
        compressed = name in ('decisions','events','alerts')
        df.to_csv(out/(name+('.csv.gz' if compressed else '.csv')),index=False,
                  float_format='%.17g' if name=='decisions' else '%.12g',
                  compression={'method':'gzip','mtime':0} if compressed else None)


def run(out):
    if not __debug__ or out.exists():
        raise ValueError('Keep assertions enabled and choose an unused path')
    tables = defaultdict(list)
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)/'controls'
        build(folder)
        data,ref = load(folder)
        for k in VENUES:
            result = all_scores(k,data,ref[k])
            analyze(k,data[k][0],*result,tables)
    save(out,tables)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',required=True,type=Path)
    run(parser.parse_args().output.resolve())
