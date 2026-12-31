"""Make a deterministic, network-free build of the portable V23 panel."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
import contextlib
import io
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/'supervised'))
from build_live import build
from start import assets
from review_export import CSV_NAME, render
from verify_window import FILES, verify_files


def add_review(root):
    data = HERE/'new-window'
    if not data.exists():
        return
    field, _ = verify_files(data)
    dest = root/'review'
    (dest/'new-window').mkdir(parents=True)
    for name in (*FILES, 'SHA256SUMS'):
        (dest/'new-window'/name).write_bytes((data/name).read_bytes())
    (dest/'weights').mkdir()
    (dest/'weights'/'okx.json').write_bytes((HERE/'weights'/'okx.json').read_bytes())
    for name in ('check_strength.py', 'field_audit.py', 'windows.py', 'verify_window.py', 'review_export.py'):
        (dest/name).write_bytes((HERE/name).read_bytes())
    (dest/CSV_NAME).write_bytes(render(field))


def prepare(destination):
    with TemporaryDirectory() as work:
        root = Path(work)
        panel = root/'panel'
        with contextlib.redirect_stdout(io.StringIO()):
            build(panel)
        files = sorted(panel.iterdir())
        manifest = ''.join(sha256(path.read_bytes()).hexdigest()+'  '+path.name+'\n' for path in files)
        (root/'SHA256SUMS').write_bytes(manifest.encode('ascii'))
        (root/'使用说明.txt').write_bytes((HERE/'HOWTO.txt').read_bytes())
        (root/'start.py').write_bytes((HERE/'start.py').read_bytes())
        add_review(root)
        if len(assets(root)) != len(files):
            raise RuntimeError('incomplete archive')
        destination.parent.mkdir(parents=True, exist_ok=True)
        with ZipFile(destination, 'x') as zf:
            for item in sorted(root.rglob('*')):
                if item.is_file():
                    key = 'V23-C1/'+item.relative_to(root).as_posix()
                    meta = ZipInfo(key, date_time=(2026, 12, 30, 0, 0, 0))
                    meta.create_system = 3
                    meta.external_attr = 0o100644 << 16
                    zf.writestr(meta, item.read_bytes(), compress_type=ZIP_DEFLATED, compresslevel=9)
        print(destination.name, len(files), 'assets', destination.stat().st_size,
              'bytes', sha256(destination.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    prepare(parser.parse_args().destination)
