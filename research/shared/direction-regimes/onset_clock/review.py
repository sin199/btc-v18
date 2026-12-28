"""Replay the locked research offline. No CLI mode writes to archived evidence."""
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def verify(folder):
    verified = set()
    for manifest in ("DESIGN","LOCK","MEASURE","MARKET","RESULTS","REVIEW"):
        for line in (HERE/(manifest+".sha256")).read_text().splitlines():
            expected,name = line.split()
            path = HERE/name
            if not path.resolve().is_relative_to(HERE) or sha256(path.read_bytes()).hexdigest()!=expected:
                raise ValueError(name)
            verified.add(name)
    from .audit_ledger import validate
    validate(HERE/"market",HERE/"results",folder/"ledger.json")
    print("verified pinned files",len(verified))


def compare(source,actual):
    import pandas as pd
    if sorted(p.name for p in source.iterdir())!=sorted(p.name for p in actual.iterdir()):
        raise ValueError("replay file list")
    for p in sorted(source.iterdir()):
        file = actual/p.name
        if p.read_bytes()==file.read_bytes():
            continue
        if p.suffix==".json":
            if json.loads(p.read_text())!=json.loads(file.read_text()):
                raise ValueError(p.name)
        else:
            pd.testing.assert_frame_equal(pd.read_csv(p),pd.read_csv(file),atol=1e-9,rtol=1e-12)


def run(mode):
    with TemporaryDirectory(prefix="rg19-") as temp:
        folder = Path(temp)
        verify(folder)
        if mode=="full":
            from . import audit_statistics, audit_diagnostics, grade, frontier, audit_frontier
            results = HERE/"results"
            audit_statistics.validate(results,folder/"statistics.json")
            audit_diagnostics.validate(results,folder/"diagnostics.json")
            audit_frontier.validate("trades",HERE/"market",HERE/"limits",folder/"capacity.json")
            grade.run(HERE/"market",folder/"results")
            compare(results,folder/"results")
            frontier.run("trades",results/"ledger.csv.gz",folder/"limits")
            compare(HERE/"limits",folder/"limits")
        print("recorded decision",json.loads((HERE/"results/decision.json").read_text())["gates"])


if __name__=="__main__":
    if sys.argv[1:] not in ([],["full"]):
        raise SystemExit("python -m onset_clock.review [full]")
    run("full" if len(sys.argv)>1 else "ledger")
