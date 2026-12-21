"""Package the user-visible observer, without embedding any ledger or past results."""
from model import HERE, SYMBOL, load
import json
import sys
from pathlib import Path

def build(dest):
    models=json.dumps({k:load(k) for k in SYMBOL},separators=(',',':'),allow_nan=False)
    script='\n'.join((HERE/name).read_text() for name in ['features.js','direction.js','runtime.js'])
    template=(HERE/'board.html').read_text()
    assert template.count('<!--RUNTIME-->')==1
    dest.write_text(template.replace('<!--RUNTIME-->',"<script>\n(()=>{\n'use strict'\nconst weights="+models+'\n'+script+'\n})()\n</script>'))

if __name__=='__main__':
    build(Path(sys.argv[1]))
