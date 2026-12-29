"""Keyless host proof of the installed Phase B and candidate risk gate."""
import hashlib
import json
import os
from pathlib import Path
import pwd
import sys
import time

UNIT="testnet-aggressive-risk-review.service"


def main():
    assert os.getuid()==pwd.getpwnam("testadmin").pw_uid and os.getuid()!=0
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as mb
    from testnet_paper_review import aggressive_sol_lifecycle_review as l
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import aggressive_sol_risk_review as r
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    import importlib.metadata as md
    raw=b._credential(UNIT,"release.json");mr=b._credential(UNIT,"monitor-assignment.json")
    model_uid=pwd.getpwnam(b.MODEL_USER).pw_uid
    a=b.parse_release(raw,manifest=b.measure(),model_uid=model_uid,signal_identity=b.identity(b.SIGNAL,uid=model_uid,mode=0o750,directory=True))
    ma=json.loads(mr);b.validate_exclusive_fence()
    assert a["monitor_assignment_sha256"]==hashlib.sha256(mr).hexdigest()
    assert ma["manifest_sha256"]==mb.measure(Path("/opt/crypto-yall/aggressive_execution_monitor_release")) and a["handoff_sha256"]==ma["handoff_sha256"]
    assert a["journal_identity"]==ma["journal_identity"]==m._identity(m.JOURNAL,directory=True)
    assert a["transport_identity"]==m._identity(t.ROOT,directory=True)
    assert a["transport_db_identity"]==m._identity(t.ROOT/"transport.sqlite3",directory=False)
    assert md.version("hyperliquid-python-sdk")==trial.SDK_VERSION_REVIEWED
    assert "recovery_sha256" in ma
    assert m._flat_twice() is True
    day=r.read_day()
    for _ in range(25):
        try:
            with l.ReviewJournal(m.JOURNAL) as j:
                assert j.state=="IDLE" and len(j._events)==4
                receipt=t.read_monitor_gate(j,now=int(time.time()),assignment=ma)
                assert receipt.outcome=="FLAT_VERIFIED" and receipt.incident is None
                result=r.assess(j,day,now_ms=int(time.time()*1000))
                print(json.dumps({"result":result.outcome,"daily_loss_usdc":str(result.daily_loss_usdc),
                    "daily_limit_usdc":str(r.LOSS_LIMIT),"cooldown_seconds_remaining":max(0,((result.cooldown_until_ms or 0)-int(time.time()*1000)+999)//1000),
                    "positions":0,"open_orders":0,"may_trade":False,"may_close":False},sort_keys=True),flush=True)
                print("LIVE DAY HISTORY, FUNDING, RECOVERY AND GREEN MONITOR VERIFIED - NO ORDER AUTHORITY",flush=True);return
        except (BlockingIOError,t.TransportHold):time.sleep(1)
    raise RuntimeError("fresh monitor receipt unavailable")

if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("HOLD: Phase C host review failed ("+type(exc).__name__+")",file=sys.stderr)
        raise SystemExit(2)
