"""Keyless pre-arm proof for the exact installed Phase C virtual pilot.
Only the root-installed release and monitor assignment credentials are
mounted. Read-only state, public Testnet reads, disposable transport copy.
No key, approval, order, journal mutation or heartbeat delivery.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import sys
import tempfile
import time

UNIT="testnet-aggressive-restart-review.service"
PHASE_C="7962e05c5be6525268c7d785712c7e107fc79f8e"
SCOPE="AGGRESSIVE_PHASE_D_VIRTUAL_TESTNET_PREARM_V1"


def main():
    assert os.getuid()==pwd.getpwnam("testadmin").pw_uid and os.getuid()!=0
    sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as mb
    from testnet_paper_review.deployment import aggressive_stop_ack_phase_b as phase_b
    from testnet_paper_review import aggressive_sol_lifecycle_review as l
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import aggressive_sol_recovery_review as recovery
    from testnet_paper_review import aggressive_sol_risk_review as risk
    from testnet_paper_review import supervised_sol_autoexit_trial as automatic
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    import importlib.metadata as md
    from hyperliquid.utils.constants import TESTNET_API_URL,MAINNET_API_URL
    raw=b._credential(UNIT,"release.json");mr=b._credential(UNIT,"monitor-assignment.json")
    model_uid=pwd.getpwnam(b.MODEL_USER).pw_uid
    a=b.parse_release(raw,manifest=b.measure(),model_uid=model_uid,signal_identity=b.identity(b.SIGNAL,uid=model_uid,mode=0o750,directory=True))
    ma=json.loads(mr);b.validate_exclusive_fence()
    assert a["commit"]==PHASE_C and a["monitor_assignment_sha256"]==hashlib.sha256(mr).hexdigest()
    assert ma["manifest_sha256"]==mb.measure(Path("/opt/crypto-yall/aggressive_execution_monitor_release")) and a["handoff_sha256"]==ma["handoff_sha256"]
    assert a["journal_identity"]==ma["journal_identity"]==m._identity(m.JOURNAL,directory=True)
    assert a["transport_identity"]==m._identity(t.ROOT,directory=True)
    assert a["transport_db_identity"]==m._identity(t.ROOT/"transport.sqlite3",directory=False)
    assert md.version("hyperliquid-python-sdk")==trial.SDK_VERSION_REVIEWED=="0.24.0"
    assert TESTNET_API_URL==trial.TESTNET_ENDPOINT!=MAINNET_API_URL and trial.HOST=="api.hyperliquid-testnet.xyz"
    assert t.REVIEW_HOLD is trial.REVIEW_HOLD is trial.old_entry.ACTIVATION_HOLD is trial.old_rescue.ACTIVATION_HOLD is True
    assert risk.ALLOCATION==20 and risk.LOSS_LIMIT==risk.ALLOCATION*risk.Decimal("0.03") and risk.COOLDOWN_MS==3600000
    assert "recovery_sha256" in ma
    # Fresh completed-candle receipt from the actual keyless model. Check
    # early, then do public reads outside the lifecycle lock. The real sender
    # will require a new fresh model/monitor receipt at every admission.
    signal,model_observed=b.read_signal(a)
    with automatic._bounded(automatic.TERMINAL_BUDGET):trial._snapshot()
    day=risk.read_day()
    with tempfile.TemporaryDirectory() as tmp:
        tp=Path(tmp)/t.STATE_NAME;tp.mkdir(mode=0o700)
        phase_b.backup_transport(t.ROOT/"transport.sqlite3",tp/"transport.sqlite3")
        with t.TransportLedger(tp,nonce_floor=a["nonce_floor"]) as transport:
            for _ in range(25):
                try:
                    with l.ReviewJournal(m.JOURNAL) as j:
                        assert j.state=="IDLE" and len(j._events)==4
                        receipt=t.read_monitor_gate(j,now=int(time.time()),assignment=ma)
                        assert receipt.outcome=="FLAT_VERIFIED" and receipt.incident is None
                        recovery._transport_exact(transport,j._events[1],j._events[2],wire_factory=trial._wire)
                        now=int(time.time()*1000)
                        result=risk.assess(j,day,now_ms=now)
                        assert result.outcome=="ENTRY_RISK_CHECK_PASSED"
                        assert result.cooldown_until_ms is None or result.cooldown_until_ms<=now
                        proof={"scope":SCOPE,"result":result.outcome,"phase_c_commit":PHASE_C,
                               "release_sha256":hashlib.sha256(raw).hexdigest(),
                               "monitor_sha256":hashlib.sha256(mr).hexdigest(),"terminal_head":m._head(j),
                               "monitor_observed_at_s":receipt.observed_at_s,"reviewed_at_ms":now,
                               "day_start_ms":day.start_ms,"day_end_ms":day.end_ms,
                               "daily_loss_usdc":str(result.daily_loss_usdc),"daily_limit_usdc":str(risk.LOSS_LIMIT),
                               "cooldown_seconds_remaining":0,"model_action":signal.action,
                               "model_observed_at_s":model_observed,"positions":0,"open_orders":0,
                               "may_trade":False,"may_close":False}
                        print(trial._canonical(proof).decode("ascii"),flush=True);return
                except (BlockingIOError,t.TransportHold):time.sleep(1)
    raise RuntimeError("fresh green admission unavailable")

if __name__=="__main__":
    try:main()
    except Exception as exc:
        print("HOLD: protected Testnet restart review failed ("+type(exc).__name__+")",file=sys.stderr)
        raise SystemExit(2)
