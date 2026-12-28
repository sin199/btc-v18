"""Rebuild results from frozen public research inputs, with no network access."""
from contextlib import redirect_stdout
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import io
import json
import math
import sys

from .independent import HOME, OLD, verify_files, demand

B = HOME/"stagger"
C = HOME/"selector"
I = C/"integrity"
D = HOME/"early"
E = HOME/"contrast"


def compare(wanted, got):
    if wanted.is_dir():
        names = sorted(p.name for p in wanted.iterdir())
        demand(names == sorted(p.name for p in got.iterdir()), str(wanted))
        for name in names:
            compare(wanted/name, got/name)
        return
    if wanted.read_bytes() == got.read_bytes():
        return
    if ".csv" in wanted.name:
        import pandas as pd
        pd.testing.assert_frame_equal(pd.read_csv(wanted), pd.read_csv(got),
                                      atol=1e-10, rtol=1e-11)
        return
    if wanted.name in ("models.json","model.json"):
        def visit(x,y):
            if isinstance(x,dict):
                demand(x.keys()==y.keys(),"keys")
                for k in x:
                    visit(x[k],y[k])
            elif isinstance(x,list):
                for i,j in zip(x,y,strict=True):
                    visit(i,j)
            elif isinstance(x,float):
                demand(math.isclose(x,y,abs_tol=1e-10,rel_tol=1e-10),str(wanted))
            else:
                demand(x==y,str(wanted))
        visit(json.loads(wanted.read_text()),json.loads(got.read_text()))
        return
    raise ValueError(wanted)


def task(call,wanted,*args):
    with redirect_stdout(io.StringIO()):
        call(*args)
    compare(wanted,args[-1])
    print("OK",str(wanted.relative_to(HOME)),flush=True)


def paired(tmp):
    from . import (predict,audit_model,audit_prefix,grade,coverage,probes,
                   audit_events,audit_stats,delivery,audit_delivery)
    from .stagger import score,audit_score,events,context
    from .tables import Review
    task(predict.run,HOME/"locked",HOME/"feed",tmp/"locked")
    task(audit_model.run,HOME/"checks/model.json",tmp/"model.json")
    task(audit_prefix.run,HOME/"checks/prefix.csv",tmp/"prefix.csv")
    with redirect_stdout(io.StringIO()):
        grade.run(tmp/"main")
        coverage.run(tmp/"coverage")
    produced = set()
    for g in ("main","coverage"):
        for path in (tmp/g).iterdir():
            compare(HOME/"results"/path.name,path)
            produced.add(path.name)
    demand(produced=={p.name for p in (HOME/"results").iterdir()}-{"horizons.csv","probes.csv.gz"},
           "primary tables")
    print("OK paired ledger, intervals, changes, coverage",flush=True)
    task(probes.run,HOME/"results/horizons.csv",HOME/"results/probes.csv.gz",tmp/"horizons.csv")
    task(audit_stats.run,HOME/"checks/check-stats.json",tmp/"stats.json")
    task(events.run,B/"misses",tmp/"events")
    task(audit_events.audit,HOME/"checks/checked-waves.json",tmp/"checked.json")
    task(score.run,B/"results",B/"market",tmp/"timed")
    task(audit_score.run,HOME/"checks/stagger.json",B/"market",tmp/"timed",tmp/"timed.json")
    task(context.after,B/"prior_moves.csv",B/"before",tmp/"timed",tmp/"prior.csv")
    task(delivery.run,HOME/"delivery",HOME/"marks",tmp/"sensitivity")
    task(audit_delivery.check_curve,HOME/"checks/curve.json",HOME/"marks",tmp/"sensitivity",tmp/"curve.json")
    Review()
    print("OK delay scenarios agree with fixed marks and paired summaries",flush=True)


def selection(tmp):
    from .selector import (choose,audit_choose,reference,waves,measure,audit_measure,
                           state,sweep,audit_sweep,check_waves)
    from .selector.integrity import receipts,audit_daily
    task(choose.run,C/"locked",C/"inputs.csv.gz",tmp/"selection")
    task(audit_choose.audit,C/"ranks.json",C/"inputs.csv.gz",tmp/"selection",tmp/"ranks.json")
    task(reference.run,C/"minute.csv",C/"official.csv",tmp/"minute.csv")
    task(reference.reconcile,C/"against.json",C/"official.csv",C/"prices",tmp/"against.json")
    task(waves.run,C/"waves",tmp/"waves-sel")
    task(check_waves.audit,C/"waves.json",tmp/"waves-sel",tmp/"wave-sel.json")
    task(measure.run,C/"results",C/"prices",tmp/"selection-results")
    task(audit_measure.run,C/"independent.json",C/"prices",tmp/"selection-results",tmp/"check-sel.json")
    task(receipts.run,C/"effects",C/"prices",tmp/"selection-results",tmp/"cost")
    task(state.run,C/"phase.csv",tmp/"selection-results",tmp/"phase.csv")
    task(sweep.run,C/"sweep",C/"marks",tmp/"selection-results",tmp/"sweep")
    task(audit_sweep.audit_scores,C/"sweep_check.json",C/"marks",tmp/"sweep",tmp/"sweep.json")
    task(audit_daily.audit,I/"day_check.json",C/"tape.csv",I/"tape.csv",I/"calendar",
         I/"add.csv",I/"overall",tmp/"daily.json")


def initial(tmp):
    from .early import (learn,audit_learn,waves,evaluate,audit_result,why,audit_why,
                        latency,audit_latency,limits,audit_limits)
    task(learn.lock,D/"locked",D/"model",tmp/"early-lock")
    task(audit_learn.offline,D/"verified-ranks.json",D/"model",tmp/"early-lock",tmp/"early-rank.json")
    task(waves.run,D/"waves",tmp/"early-waves")
    task(waves.verify,D/"checked-waves.json",tmp/"early-waves",tmp/"early-waves.json")
    task(evaluate.run,D/"results",D/"market",tmp/"early-waves",tmp/"early-results")
    task(audit_result.run,D/"result-check.json",D/"market",tmp/"early-waves",
         tmp/"early-results",tmp/"early-check.json")
    task(why.run,D/"why",D/"market",tmp/"early-results",tmp/"why")
    task(audit_why.check,D/"why-check.json",D/"market",tmp/"why",tmp/"why.json")
    # Two solvers may find different optimal allocations. Certify each one.
    with redirect_stdout(io.StringIO()):
        limits.run(tmp/"early-results",tmp/"bound")
    for name in ["counts.csv","frontier.csv"]:
        compare(D/"limits"/name,tmp/"bound"/name)
    task(audit_limits.audit,D/"limit-check.json",D/"market",tmp/"bound",tmp/"limit-alt.json")
    task(audit_limits.audit,D/"limit-check.json",D/"market",D/"limits",tmp/"limit.json")
    task(latency.run,D/"delivery",D/"marks",D/"market",tmp/"early-results",tmp/"second")
    task(audit_latency.audit,D/"lag-check.json",D/"marks",tmp/"second",tmp/"lag.json")


def polling(tmp):
    from .early.polling import inbox, audit_inbox, measure, audit, grace, audit_grace
    x = D/"polling"
    task(inbox.run,x/"routes.csv.gz",x/"bars.csv.gz",tmp/"routes.csv.gz")
    task(audit_inbox.audit,x/"routes.json",x/"bars.csv.gz",tmp/"routes.csv.gz",tmp/"routes.json")
    task(measure.run,x/"counts",tmp/"counts")
    task(audit.audit,x/"audit.json",tmp/"counts",tmp/"queue-check.json")
    task(grace.run,x/"recovered",x/"grace.csv.gz",tmp/"recovered")
    task(audit_grace.run,x/"recheck.json",tmp/"recovered",tmp/"grace-check.json")


def contrast(tmp):
    from .contrast import ranking, audit_rank, calibration, audit_calibration, measure, audit
    task(ranking.run,E/"locked",tmp/"normalized")
    task(audit_rank.verify,E/"checked.json",tmp/"normalized",tmp/"checked-normalized.json")
    task(calibration.run,E/"calibration.csv",E/"minutes.csv.gz",tmp/"calibration.csv")
    task(audit_calibration.check_values,E/"scores-check.json",E/"minutes.csv.gz",
         tmp/"calibration.csv",tmp/"checked-calibration.json")
    task(calibration.reconcile,E/"proxy.csv",E/"minutes.csv.gz",E/"market",tmp/"proxy.csv")
    task(measure.run,E/"results",E/"market",tmp/"norm-results")
    task(audit.run,E/"checked-results.json",E/"market",E/"minutes.csv.gz",tmp/"proxy.csv",
         tmp/"norm-results",tmp/"check-norm.json")


def run(extended):
    verify_files(HOME,"REVIEW")
    files = sorted(p for p in HOME.rglob("*.sha256") if p != HOME/"REVIEW.sha256")
    demand(len(files) == 37, "prior manifests")
    for p in files:
        verify_files(p.parent,p.stem)
    verify_files(OLD,"REVIEW")
    prior = sha256((OLD/"REVIEW.sha256").read_bytes()).hexdigest()
    demand(prior=="f3256b5ea68750bb0528e70ba5a1e56c72245aeeec23ca1cd146ed8211532076","RG19 revision")
    print("OK pinned study and prior files",flush=True)
    from .audit_grades import run as ledger
    from .early.polling import cursor
    with TemporaryDirectory(prefix="rg20-") as tmp:
        p = Path(tmp)
        task(ledger,HOME/"checks/dollar-check.json",p/"grades.json")
        task(cursor.run,D/"polling/restart",p/"local-restart")
        if extended:
            for fn in [paired, selection, initial, polling, contrast]:
                fn(p)
    print("RG20 through RG20E checks passed" if extended else "RG20 ledger and manifest checks passed")


if __name__=="__main__":
    demand(sys.argv[1:] in ([],["full"]),"optional argument: full")
    run(bool(sys.argv[1:]))
