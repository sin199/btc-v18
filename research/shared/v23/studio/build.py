"""Build the portable V23 dashboard. No remote data or package installation."""
import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BASE = HERE.parent
EVIDENCE = '84334e1a84354a346e6d8e111d02506866e9b0c7'
EARLY = dict(okx='e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3',
             bn='fb6972247a12175b1d57902e637a1c57fe1a3240dc65a778199a5b0c7235e0df')


def archived(path):
    return subprocess.check_output(['git', 'show', f'{EVIDENCE}:research/shared/v23/{path}'], cwd=HERE)


def js(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', r'\u003c')


def evidence():
    src = 'confidence/new-window/'
    hashes = dict(reversed(line.split()) for line in archived(src+'SHA256SUMS').decode().splitlines())

    def checked(file):
        data = archived(src+file)
        if hashlib.sha256(data).hexdigest() != hashes[file]:
            raise ValueError(file)
        return data

    field = json.loads(checked('field.json'))
    tape = json.loads(gzip.decompress(checked('candles.json.gz')))['bars']
    obs = field['observations']
    prices = {bar[0]: bar[4] for bar in tape}
    if len(obs) != 240 or len(tape) != 1388 or any(
        r['t'] != 1798650000000 + i * 300000 or
        (i < 16) != bool(r.get('missing')) or
        (i >= 16 and (prices[r['t']] != r['ref'] or len(r['calls']) != 3))
        for i, r in enumerate(obs)
    ):
        raise ValueError('Archive grid or close changed')
    trials = list(csv.DictReader(io.StringIO(archived('confidence/results/okx-year/p98.csv').decode())))
    if len(trials) != 268:
        raise ValueError('Entry audit table incomplete')
    return dict(tape=tape, obs=obs, batches=field['batches'], plans=field['plans'],
                bands=json.loads(archived('confidence/bands.json')), trials=trials, evidence=EVIDENCE)


def models():
    sources = {'early': 'supervised/frozen', 'd1': 'forward/weights',
               'd6': 'd6/weights', 'local': 'd6/local_weights'}
    files = {}
    for venue, sha in EARLY.items():
        files[f'c1-{venue}.json'] = archived(f'confidence/reference/{venue}.json').decode()
        for name, folder in sources.items():
            data = (BASE/folder/(venue+'.json')).read_bytes()
            if name == 'early' and hashlib.sha256(data).hexdigest() != sha:
                raise ValueError(name)
            files[f'{name}-{venue}.json'] = data.decode()
    return files


def modules():
    # Only support the specific named imports in the pinned source. Fail on new syntax.
    for name, path in [('Model', 'model'), ('Direction', 'direction'), ('D6', 'd6'),
                       ('Local', 'local'), ('C1', 'confidence'), ('Guard', 'guard'),
                       ('Trend', 'trend'), ('Market', 'market'), ('Ledger', 'ledger'), ('Paper', 'paper')]:
        local = f'supervised/live/{path}.mjs'
        if name == 'C1':
            text = archived(local).decode()
        else:
            text = (BASE/('t9/trend.mjs' if name == 'Trend' else local)).read_text()
        names = re.findall(r'^export (?:async )?(?:function|const) (\w+)', text, re.M)
        text = re.sub(r'''^import (\{.*?\}) from ["']\./(model|d6)\.mjs["'];''',
                      lambda m: 'const '+m[1]+'='+m[2].title()+';', text, flags=re.M)
        text = re.sub(r'^export ', '', text, flags=re.M).replace('import.meta.url', '"https://weights.invalid/"')
        if not names or re.search(r'^import |</script', text, re.I | re.M):
            raise ValueError(name)
        yield f'const {name}=(()=>{{\n{text}\nreturn {{{",".join(names)}}};\n}})();'


def build():
    core = '\n'.join([*modules(), 'const W='+js(models())+', HASH='+js(EARLY)+', DB='+js(evidence())+';',
                      (HERE/'core.js').read_text()])
    check = subprocess.run(['node', '-'], input=core+'\n'+(HERE/'audit.js').read_text(),
                           text=True, stdout=subprocess.PIPE, check=True)
    core += '\nconst EXPLAIN=' + js(json.loads(check.stdout)) + ';'
    app = '\n'.join((HERE/f).read_text() for f in ['icons.js', 'chart.js', 'live.js', 'ui.js'])
    template = (HERE/'page.html').read_text()
    return (template.replace('/*CSS*/', (HERE/'style.css').read_text())
            .replace('/*CORE*/', core).replace('/*APP*/', app))


if __name__ == '__main__':
    Path(sys.argv[1]).write_text(build(), encoding='utf-8')
