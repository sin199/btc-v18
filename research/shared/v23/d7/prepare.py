"""Export the version-7 comparison from its Git commit into a clean directory."""
from pathlib import Path
import argparse
import hashlib
import subprocess

ROOT = Path(__file__).resolve().parent
BASE = '7219611ba48dd5cf91d00081ed160eb95a519d47'
WEIGHTS = {'d1-okx.json': 'forward/weights/okx.json',
           'd6-okx.json': 'd6/weights/okx.json',
           'local-okx.json': 'd6/local_weights/okx.json'}


def verify(root, name):
    for line in (root/name).read_text().splitlines():
        digest, path = line.split('  ')
        src = root/path
        if src.is_symlink() or not src.is_file() or root not in src.resolve().parents:
            raise ValueError(f'invalid file {path}')
        if hashlib.sha256(src.read_bytes()).hexdigest() != digest:
            raise ValueError(f'digest mismatch {path}')


def prepare(dest):
    verify(ROOT, 'LOCK.sha256')
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)
    (dest/'baseline').mkdir()
    for line in (ROOT/'baseline.sha256').read_text().splitlines():
        digest, path = line.split('  ')
        name = Path(path).name
        git_path = WEIGHTS.get(name, 'supervised/live/'+name)
        data = subprocess.check_output(['git', 'show', f'{BASE}:research/shared/v23/{git_path}'], cwd=ROOT)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('v7 does not match '+path)
        (dest/path).write_bytes(data)
    files = [line.split('  ')[1] for line in (ROOT/'LOCK.sha256').read_text().splitlines()]
    for path in files+['LOCK.sha256']:
        (dest/path).write_bytes((ROOT/path).read_bytes())
    verify(dest, 'baseline.sha256')
    verify(dest, 'LOCK.sha256')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dest', type=Path)
    prepare(parser.parse_args().dest.resolve())
