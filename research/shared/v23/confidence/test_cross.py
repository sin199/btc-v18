"""Cross-language parity on both chronological 11-day archives, no network."""
import argparse
import subprocess
import json
from pathlib import Path
from c1_model import HERE, pd
from walk import data_for


def compare(folder,venue):
    b,_=data_for('recent',venue)
    q=pd.read_csv(folder/f'{venue}-recent.csv.gz',float_precision='round_trip')
    test={'venue':venue,'bars':b[['t','open','high','low','close','volume']].values.tolist(),
          'rows':q.to_dict(orient='records')}
    subprocess.run(['node',str(HERE/'test_cross.mjs')],check=True,
                   input=json.dumps(test,allow_nan=False),text=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder',type=Path)
    for venue in ('okx','bn'):
        compare(parser.parse_args().folder,venue)
