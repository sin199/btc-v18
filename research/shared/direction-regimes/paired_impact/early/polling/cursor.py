"""Finite local replay on an immutable archive with known completeness. No messaging interface."""
from collections import Counter
from contextlib import closing
import csv
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from ...independent import HOME,demand,output,read,verify_files

FIRST,LAST = 1701388800000,1796083200000
CYCLE,MINUTE = 300000,60000
D = HOME/"early"


def open_replay(path):
    db = sqlite3.connect(path,isolation_level=None)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=NORMAL")
    return db


def seed(db,rows):
    db.executescript("""
      CREATE TABLE historical(t INTEGER, model TEXT, direction INTEGER, PRIMARY KEY(t, model)) WITHOUT ROWID;
      CREATE TABLE recorded(t INTEGER, model TEXT, direction INTEGER, received INTEGER,
                            PRIMARY KEY(t,model)) WITHOUT ROWID;
      CREATE TABLE cursor(id INTEGER PRIMARY KEY CHECK(id=1), complete_to INTEGER NOT NULL);
    """)
    db.execute("INSERT INTO cursor VALUES(1,?)",(FIRST,))
    db.execute("BEGIN")
    db.executemany("INSERT INTO historical VALUES(?,?,?)",rows)
    db.commit()


def advance(db,when,interrupt=False):
    # 'when' is a simulated scan, not wall time. A completed minute becomes
    # available one second later. The archive supplies the complete prefix.
    upper = ((when-1000)//MINUTE)*MINUTE
    db.execute("BEGIN IMMEDIATE")
    lower = db.execute("SELECT complete_to FROM cursor WHERE id=1").fetchone()[0]
    if lower>=upper:
        db.rollback()
        return 0
    cursor = db.execute("""INSERT INTO recorded SELECT t,model,direction,? FROM historical
                           WHERE t>? AND t<=? ORDER BY t,model""",
                        (when+30000,lower-MINUTE,upper-MINUTE))
    if interrupt:
        # Abandon an active transaction after inserting but before moving the cursor.
        db.close()
        raise InterruptedError("before commit")
    db.execute("UPDATE cursor SET complete_to=? WHERE id=1",(upper,))
    db.commit()
    return cursor.rowcount


def replay(rows,path):
    db = open_replay(path)
    seed(db,rows)
    cycles = sorted(set((t+MINUTE-FIRST+CYCLE-1)//CYCLE for t,m,d in rows))
    before = {1,*cycles[::31]}
    after = set(cycles[1::31])
    demand(not before&after,"disjoint recovery tests")
    checks = Counter()
    for index,complete in enumerate(range(FIRST+CYCLE,LAST+1,CYCLE),1):
        when = complete+1000
        if index in before:
            try:
                advance(db,when,True)
            except InterruptedError:
                db = open_replay(path)
                checks["before_commit"] += 1
        n = advance(db,when)
        checks["scans"] += 1
        checks["inserted"] += n
        checks["empty"] += int(n==0)
        checks["multiple"] += int(n>1)
        checks["new_day"] += int(complete%86400000==0)
        if index in after:
            db.close()
            db = open_replay(path)
            checks["after_commit"] += 1
        if n or index in before or index in after:
            demand(advance(db,when)==advance(db,when-CYCLE)==0,"no duplicate or rewind")
            checks["duplicate_or_older"] += 2
    with closing(db):
        count = db.execute("SELECT COUNT(*) FROM recorded").fetchone()[0]
        demand(count==checks["inserted"]==len(rows),"persisted records")
        demand(db.execute("SELECT complete_to FROM cursor").fetchone()[0]==LAST,"cutoff")
        demand(db.execute("PRAGMA integrity_check").fetchone()==("ok",),"database integrity")
        return list(db.execute("SELECT * FROM recorded ORDER BY t,model")),checks


def run(output_folder):
    verify_files(D,"LOCK")
    verify_files(D/"polling","LOCK")
    rows = sorted((int(r["t"]),m,int(r[m])) for r in read(D/"locked/roster.csv.gz")
                  for m in "SOF" if r["take_"+m]=="True")
    with TemporaryDirectory(prefix="queue-") as folder:
        obtained,checks = replay(rows,Path(folder)/"history.db")
    received = {int(r["t"]):int(r["poll"])+31000 for r in read(D/"polling/routes.csv.gz")
                if r["scenario"]=="ready" and r["phase"]=="0"}
    direct = [(*row,received[row[0]]) for row in rows]
    demand(direct==obtained and len(received)==2256,"restart versus analytic schedule")
    demand(checks["before_commit"]>1 and checks["after_commit"] and checks["empty"],"fault coverage")
    output_folder.mkdir(exist_ok=False,parents=True)
    with (output_folder/"receipts.csv").open("x",newline="") as out:
        w = csv.writer(out,lineterminator="\n")
        w.writerow(["t","method","d","received"])
        w.writerows(obtained)
    output(dict(**checks,distinct_times=len(received),reconciliation_errors=0),output_folder/"check.json")


if __name__=="__main__":
    run(Path(sys.argv[1]))
