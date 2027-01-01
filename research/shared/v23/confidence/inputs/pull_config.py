"""Download a small additional closed test tape. 2027-01-01 UTC window fixed."""
from datetime import datetime, timezone
import gzip
import hashlib
import importlib.util
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('fetch', ROOT/'t9'/'fetch.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

START = int(datetime(2027,1,1,1,30,tzinfo=timezone.utc).timestamp()*1000)
END = int(datetime(2027,1,1,7,30,tzinfo=timezone.utc).timestamp()*1000)
MODULE.START, MODULE.END = START, END
OUT = Path(__file__).resolve().parent
