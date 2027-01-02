"""Build the public V23 static payload from the checked-out research files."""
import argparse
import hashlib
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
STATIC = ("index.html", "contribute.html", "style.css", "app.mjs", "market.mjs", "model.mjs",
          "direction.mjs", "d6.mjs", "local.mjs", "guard.mjs", "ledger.mjs",
          "review.mjs", "answers.mjs", "storage.mjs", "paper.mjs", "paper-desk.mjs",
          "timing.mjs", "timing-store.mjs", "timing-queue.mjs", "timing-desk.mjs")


def direction_page(html):
    """Keep the verification site identity, DOM order and mobile-first focus."""
    for old, new in [
        ("<body>", '<body class="direction-site">'),
        ("<title>V23 · BTC 永续信号与交易计划</title>", "<title>V23 · BTC 永续方向与核验</title>"),
        ("<h1>V23 信号与交易计划</h1>", "<h1>V23 方向与核验</h1>"),
        ('id="paper-heading">交易计划', 'id="paper-heading">模拟计划'),
        ("查看 BTC 永续实时方向、条件入场、交易计划与模拟费后账本。",
         "查看 BTC 永续逐笔成交、30、45、60 分钟方向与本机核验。条件入场仅作模拟。"),
    ]:
        if html.count(old) != 1:
            raise ValueError(f"Unexpected direction template: {old}")
        html = html.replace(old, new)
    plan = html.index('  <section class="panel paper-plan"')
    audit = html.index('  <section class="panel audit"')
    chart = html.index('  <section class="panel chart-panel"')
    if not plan < audit < chart:
        raise ValueError("Unexpected panel order")
    return html[:plan]+html[audit:chart]+html[plan:audit]+html[chart:]


def build(destination, *, direction=False):
    assets = [(HERE / "live" / name, name) for name in STATIC]
    assets += [
        (HERE.parent / "onset/box/b14/dashboard/research.html", "research.html"),
        (HERE.parent / "t9" / "trend.mjs", "trend.mjs"),
        (HERE.parent / "confidence" / "results" / "confidence-data.mjs", "confidence-data.mjs"),
        (HERE / "frozen" / "bn.json", "bn.json"),
        (HERE / "frozen" / "okx.json", "okx.json"),
        (HERE.parent / "forward" / "weights" / "bn.json", "d1-bn.json"),
        (HERE.parent / "forward" / "weights" / "okx.json", "d1-okx.json"),
        (HERE.parent / "d6" / "weights" / "bn.json", "d6-bn.json"),
        (HERE.parent / "d6" / "weights" / "okx.json", "d6-okx.json"),
        (HERE.parent / "d6" / "local_weights" / "bn.json", "local-bn.json"),
        (HERE.parent / "d6" / "local_weights" / "okx.json", "local-okx.json"),
        (HERE / "results" / "V23-training.html", "V23-training.html"),
        (HERE.parent / "d4" / "stage" / "V23-D4.html", "V23-D4.html"),
    ]
    for source, _ in assets:
        if not source.is_file():
            raise FileNotFoundError(source)
    destination.mkdir(parents=True, exist_ok=False)
    for source, name in assets:
        path = destination / name
        if direction and name == "index.html":
            path.write_bytes(direction_page(source.read_text(encoding="utf-8")).encode("utf-8"))
        else:
            shutil.copyfile(source, path)
        checksum = hashlib.sha256(path.read_bytes()).hexdigest()
        print(checksum, name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--direction", action="store_true", help="Build the direction and verification site")
    options = parser.parse_args()
    build(options.destination, direction=options.direction)
