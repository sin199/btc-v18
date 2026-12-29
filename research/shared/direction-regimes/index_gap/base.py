"""Only append to an empty output path. Validate the specific frozen inputs in use."""
from pathlib import Path

from onset_clock.source import M, DAY, START, END, DATES, SPANS, save, check, digest, dump
from paired_impact.base import inputs, previous

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/"onset_clock"
WAVES = HERE.parent/"premium"/"market"/"waves.csv.gz"
LAGS = (180,210,270,360,390)
MAIN = (180,360)
REGISTRATION = "eca04debfb4275e0be15c176aca022e27c4bedad"
BASE = "9834fb2065dd6e89e9b34c7ab5a7203406a34693"


def verify(*stages):
    check(digest(HERE/"PLAN.md")=="fcfded4f1715fb62d3ff578f5abaf1266213c642f245a1672013d1332ef4c45d",
          "registration changed")
    check(digest(HERE.parent/"ny_close"/"REVIEW.sha256")==
          "ec29b04c6b0a6aeca5a285d7c7593e854192e0f64ef96c21bd1f1416c38df595","base check")
    for stage in stages:
        manifest=HERE/(stage+".sha256")
        done=set()
        for row in manifest.read_text().splitlines():
            h,name=row.split("  ")
            p=(HERE/name).resolve()
            check(HERE in p.parents and name not in done and digest(p)==h,name)
            done.add(name)
        check(done,"empty manifest")
