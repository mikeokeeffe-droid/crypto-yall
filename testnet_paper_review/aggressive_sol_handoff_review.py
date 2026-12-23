"""Read-only Daily-to-Aggressive account handoff evidence.

No service operation or signing. The commissioning script separately checks
systemd status. Read the actual Daily state, existing root assignments and
delivered monitor admission while its monitor is still running. No database or
journal reset. A later sender commissioning must revalidate this evidence.
"""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time

from testnet_paper_review import daily_sol_lifecycle_review as daily
from testnet_paper_review import daily_sol_monitor_service_review as monitor
from testnet_paper_review import daily_sol_signed_transport_review as signed

class HandoffHold(RuntimeError): pass


def read_transport(path, *, release):
    path=Path(path)
    dbpath=path/"transport.sqlite3"
    if (release.get("transport_identity")!=monitor._identity(path,directory=True)
            or release.get("transport_db_identity")!=monitor._identity(dbpath,directory=False)):
        raise HandoffHold("HOLD: previous transport identity changed")
    db=sqlite3.connect(dbpath.as_uri()+"?mode=ro",uri=True,timeout=2,isolation_level=None)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
            raise HandoffHold("HOLD: previous transport DB not intact")
        count,settled,nonce=db.execute("SELECT count(*),sum(CASE WHEN acknowledged=1 AND response IS NOT NULL AND "
              "kind IN ('ENTRY','MODEL_CLOSE') AND nonce>0 AND expires>nonce THEN 1 ELSE 0 END),max(nonce) FROM attempts").fetchone()
        db.execute("COMMIT")
    finally:db.close()
    if (type(count) is not int or count<0
            or count>0 and (settled!=count or type(nonce) is not int or nonce<=0)
            or count==0 and (nonce is not None or settled is not None)):
        raise HandoffHold("HOLD: previous transport claims unresolved")
    return count,nonce or 0


def verify(*, release_raw, approval_raw, assignment_raw, journal=monitor.JOURNAL,
           transport=signed.ROOT, monitor_path=monitor.MONITOR, clock=time.time):
    if any(type(x) is not bytes or not 1<=len(x)<=4096 for x in (release_raw,approval_raw,assignment_raw)):
        raise HandoffHold("HOLD: missing root-issued Daily assignment")
    release=json.loads(release_raw);assignment=json.loads(assignment_raw)
    if (type(release) is not dict or release.get("scope")!="DAILY_SOL_VIRTUAL_TESTNET_AUTOMATION_V1"
            or approval_raw.strip()!=hashlib.sha256(release_raw).hexdigest().encode("ascii")
            or release.get("monitor_assignment_sha256")!=hashlib.sha256(assignment_raw).hexdigest()
            or release.get("journal_identity")!=monitor._identity(Path(journal),directory=True)):
        raise HandoffHold("HOLD: previous assignment or approval changed")
    with daily.ReviewJournal(journal) as j:
        if j.state!="IDLE" or j.attempt is not None or j.response is not None:
            raise HandoffHold("HOLD: previous position lifecycle not retired")
        receipt=signed.read_monitor_gate(j,now=int(clock()),assignment=assignment,path=monitor_path)
        if receipt.outcome!="FLAT_VERIFIED" or receipt.incident is not None:
            raise HandoffHold("HOLD: previous monitor not flat")
        count,floor=read_transport(transport,release=release)
        return {"result":"DAILY_HANDOFF_FLAT_VERIFIED","journal_head":monitor._head(j),
                "transport_count":count,"nonce_floor":floor,
                "daily_release_sha256":hashlib.sha256(release_raw).hexdigest(),
                "daily_monitor_assignment_sha256":hashlib.sha256(assignment_raw).hexdigest(),
                "observed_at_s":receipt.observed_at_s,"may_trade":False,"may_close":False}


def main():
    directory=Path(os.environ["CREDENTIALS_DIRECTORY"])
    sources=[(directory/name).read_bytes() for name in ("daily-release.json","daily-approval","daily-monitor-assignment.json")]
    # Bounded waiting for ordinary monitor read-lock contention only; no order,
    # state mutation, or retry of any trading claim.
    for _ in range(25):
        try:
            proof=verify(release_raw=sources[0],approval_raw=sources[1],assignment_raw=sources[2])
            print(json.dumps(proof,sort_keys=True));return 0
        except (BlockingIOError,signed.TransportHold):time.sleep(1)
        except Exception:
            print("HOLD: previous Daily state or transport not verified");return 2
    print("HOLD: previous fresh monitor admission unavailable");return 2

if __name__=="__main__":raise SystemExit(main())
