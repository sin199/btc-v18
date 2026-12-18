"""Isolate the older replay modules (they also import a module called audit)."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'w06-regimes'))
from inputs06 import checks, source, KEYS, np

if __name__=='__main__':
    assert __debug__
    checks()
    records = {}
    for k in KEYS:
        (b,flow,_),_ = source(k)
        records[k] = np.column_stack([b,flow])
    np.savez(sys.argv[1],**records)
