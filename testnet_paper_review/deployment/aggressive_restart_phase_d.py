"""Root-local approval for the already installed, measured Phase C release.
Only the existing virtual Testnet release may be armed. No source, secret,
monitor, journal, transport, strategy parameter or Mainnet changes.
"""
from decimal import Decimal
import json
import os
from pathlib import Path
import pwd
import re
import sys
import time

BASE=Path("/opt/crypto-yall")
PHASE_A="3c190195386e90ec835169bd3db9badef6f21b57"
PHASE_C="7962e05c5be6525268c7d785712c7e107fc79f8e"
SCOPE="AGGRESSIVE_PHASE_D_VIRTUAL_TESTNET_PREARM_V1"
FIELDS={"scope","result","phase_c_commit","release_sha256","monitor_sha256","terminal_head",
        "monitor_observed_at_s","reviewed_at_ms","day_start_ms","day_end_ms","daily_loss_usdc",
        "daily_limit_usdc","cooldown_seconds_remaining","model_action","model_observed_at_s",
        "positions","open_orders","may_trade","may_close"}


def require(ok,message="Phase D approval precondition failed"):
    if not ok:raise RuntimeError("HOLD: "+message)


def validate_proof(proof,*,release_sha,monitor_sha,head,now_ms):
    from testnet_paper_review import aggressive_sol_risk_review as r
    require(type(proof) is dict and set(proof)==FIELDS and proof["scope"]==SCOPE
        and proof["result"]=="ENTRY_RISK_CHECK_PASSED" and proof["phase_c_commit"]==PHASE_C
        and proof["release_sha256"]==release_sha and proof["monitor_sha256"]==monitor_sha
        and proof["terminal_head"]==head,"exact fresh keyless proof required")
    require(all(type(proof[k]) is int for k in ("reviewed_at_ms","day_start_ms","day_end_ms",
        "monitor_observed_at_s","model_observed_at_s","cooldown_seconds_remaining","positions","open_orders"))
        and proof["day_start_ms"]==r.utc_start(now_ms)
        and proof["day_start_ms"]<proof["day_end_ms"]<=proof["reviewed_at_ms"]<=now_ms
        and 0<=now_ms-proof["day_end_ms"]<=r.MAX_AGE_MS
        and 0<=now_ms//1000-proof["monitor_observed_at_s"]<=45
        and 0<=proof["reviewed_at_ms"]//1000-proof["model_observed_at_s"]<=75
        and proof["model_action"] in ("buy","hold_long","sell_exit","flat"),"review freshness or model evidence changed")
    loss=r.signed_decimal(proof["daily_loss_usdc"])
    require(type(proof["daily_limit_usdc"]) is str and Decimal(proof["daily_limit_usdc"])==r.LOSS_LIMIT==Decimal("0.60")
        and 0<=loss<r.LOSS_LIMIT and proof["cooldown_seconds_remaining"]==proof["positions"]==proof["open_orders"]==0
        and proof["may_trade"] is proof["may_close"] is False,"risk gate or flatness not admitted")


def main():
    require(os.getuid()==0 and len(sys.argv) in (3,4),"root operator invocation required")
    mode=sys.argv[1];stage=Path(sys.argv[2])
    require(mode in ("preflight","arm","revoke") and stage.parent==BASE and re.fullmatch(r"\.aggressive-restart-d\.[A-Za-z0-9]+",stage.name),"wrong staged source")
    require(Path(__file__).resolve()==stage/"testnet_paper_review"/"deployment"/"aggressive_restart_phase_d.py","wrong root entry point")
    sys.path.insert(0,str(stage))
    from testnet_paper_review.deployment import aggressive_stop_install_phase_a as p
    from testnet_paper_review.deployment import aggressive_stop_bind_phase_b as phase_b
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as mb
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    approval=p.SC/"approval"
    archive=p.BACKUP/"phase-d-restart-20261229"
    for path in (BASE,*BASE.parents,stage,p.SENDER,p.MONITOR,p.SC,p.MC,p.BACKUP):
        p.root_dir(path,private=path in (p.SC,p.MC,p.BACKUP))
    sr=p.read_private(p.SC/"release.json")
    if mode=="revoke":
        # After an incomplete activation, retire only this operation's exact
        # new approval, never terminate an in-flight sender or edit its state.
        if not p.present(approval):print("NO SENDER APPROVAL PRESENT");return
        p.root_dir(archive,private=True)
        require(p.read_private(archive/"phase-c-release.json")==sr and json.loads(sr)["commit"]==PHASE_C,"unexpected approval identity")
        b.validate_approval(sr,p.read_private(approval,0o400))
        require(not p.present(archive/"withdrawn-approval"),"approval already archived")
        os.rename(approval,archive/"withdrawn-approval");p.fsync_dir(archive);p.fsync_dir(p.SC)
        print("PARTIAL RESTART APPROVAL RETIRED - NO NEW SENDS ADMITTED");return
    require(not p.present(archive) and not p.present(approval),"restart already attempted or approval present")
    require(not p.present(Path("/etc/crypto-yall/daily-execution-sender/approval")) and not p.present(Path("/etc/crypto-yall/daily-execution-sender/agent.key")),"Daily authority present")
    s=p.private_file(p.SC/"agent.key",0o400)
    require(64<=s.st_size<=66,"Testnet credential metadata changed") # metadata only
    b.validate_exclusive_fence();p.unit_files(stage);p.stopped(("model","sender"))
    require(p.prop(p.UNIT+"monitor.timer","ActiveState")=="active" and p.prop(p.UNIT+"monitor.timer","UnitFileState")=="enabled","monitor timer not active")
    past=p.BACKUP/"phase-b-before-recovery-binding";c_bak=p.BACKUP/"phase-c-before-risk-release"
    sourcebak=BASE/"aggressive_stop_risk_backup_20261229"
    for path in (past,c_bak,sourcebak):p.root_dir(path,private=path in (past,c_bak))
    mr=p.read_private(p.MC/"assignment.json");hr=p.read_private(p.MC/"handoff.json")
    original_s=p.read_private(past/"phase-a-release.json");original_m=p.read_private(past/"phase-a-assignment.json")
    auth=json.loads(p.read_private(past/"monitor-recovery-authorized.json"));audit=json.loads(p.read_private(past/"monitor-recovery-record.json"))
    phase_b.validate_record(audit,auth)
    require(auth["sender_sha256"]==p.digest(original_s) and auth["monitor_sha256"]==p.digest(original_m) and auth["phase_a_commit"]==PHASE_A and auth["scope"]==phase_b.SCOPE,"wrong Phase B authorization")
    prior_s=p.read_private(c_bak/"phase-b-release.json")
    require((prior_s,mr)==phase_b.bind_assignments(json.loads(original_s),json.loads(original_m),trial._digest(audit)),"Phase B binding changed")
    admin=pwd.getpwnam("testadmin");model=pwd.getpwnam(b.MODEL_USER)
    def ident(path,directory=True,uid=admin.pw_uid,mode=None):
        return b.identity(path,uid=uid,mode=mode if mode is not None else (0o700 if directory else 0o600),directory=directory)
    sig=ident(b.SIGNAL,uid=model.pw_uid,mode=0o750)
    old=b.parse_release(prior_s,manifest=b.measure(sourcebak),model_uid=model.pw_uid,signal_identity=sig)
    digest=b.measure(p.SENDER)
    a=b.parse_release(sr,manifest=digest,model_uid=model.pw_uid,signal_identity=sig);b.signal_dir(a)
    require(old["commit"]==PHASE_A and sr==p.canonical(dict(old,commit=PHASE_C,manifest=digest)),"not exact Phase C release binding")
    # Phase D adds only operator tools: all installed measured bytes must
    # match the pinned candidate tree. No installation or patching here.
    b.measure(stage)
    oldfiles={f.relative_to(p.SENDER).as_posix() for f in p.SENDER.rglob("*") if f.is_file()}
    newfiles={f.relative_to(stage).as_posix() for f in stage.rglob("*") if f.is_file()}
    require(oldfiles<=newfiles and all((p.SENDER/f).read_bytes()==(stage/f).read_bytes() for f in oldfiles),"installed Phase C source differs")
    ma=json.loads(mr);h=json.loads(hr)
    ids={"journal_identity":ident(m.JOURNAL),"monitor_identity":ident(m.MONITOR),"database_identity":ident(m.MONITOR/"monitor.sqlite3",False)}
    url=p.read_private(p.MC/"check.url").decode("ascii").strip()
    mb.validate_assignment(ma,url,manifest=mb.measure(p.MONITOR),identities=ids)
    m._destination(url,(ma["legacy_sha256"],ma["v2_sha256"],ma["daily_sha256"]))
    require(ma["release_commit"]==PHASE_A and a["monitor_assignment_sha256"]==p.digest(mr)
        and a["journal_identity"]==ids["journal_identity"] and a["transport_identity"]==ident(t.ROOT)
        and a["transport_db_identity"]==ident(t.ROOT/"transport.sqlite3",False)
        and a["handoff_sha256"]==ma["handoff_sha256"]==p.digest(hr)
        and h["result"]=="DAILY_HANDOFF_FLAT_VERIFIED" and h["nonce_floor"]==a["nonce_floor"],"release/state identity changed")
    terminal=phase_b.read_terminal(m.JOURNAL,admin.pw_uid);fault,row,record=phase_b.monitor_snapshot(m.MONITOR/"monitor.sqlite3")
    pending,incident,outcome,good,head,state,since,observed=row
    require(fault==audit["fault"] and record==audit and terminal["sha256"]==audit["terminal_head"]==head
        and incident is None and outcome=="FLAT_VERIFIED" and state=="IDLE" and since is None
        and type(good) is int and 0<=int(time.time())-good<=45,"healthy bound Phase B monitor required")
    if mode=="preflight":
        print("EXACT PHASE C SOURCE, PRIOR RECOVERY, MONITOR AND SENDER HOLD VERIFIED");return
    require(mode=="arm" and len(sys.argv)==4 and len(sys.argv[3])<=4096,"fresh keyless pre-arm proof missing")
    proof=json.loads(sys.argv[3])
    validate_proof(proof,release_sha=p.digest(sr),monitor_sha=p.digest(mr),head=head,now_ms=int(time.time()*1000))
    archive.mkdir(mode=0o700)
    p.write_new(archive/"phase-c-release.json",sr)
    p.write_new(archive/"prearm-proof.json",p.canonical(proof))
    # Recheck the exclusive fence and pause immediately before approval.
    b.validate_exclusive_fence();p.stopped(("model","sender"))
    require(not p.present(approval) and p.read_private(p.SC/"release.json")==sr and p.read_private(p.MC/"assignment.json")==mr,"release or approval changed")
    fd=os.open(approval,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o400)
    with os.fdopen(fd,"wb") as stream:
        stream.write(p.digest(sr).encode("ascii"));stream.flush();os.fsync(stream.fileno())
    p.fsync_dir(p.SC)
    print("EXACT PROTECTED VIRTUAL AGGRESSIVE TESTNET RELEASE APPROVED")

if __name__=="__main__":
    try:main()
    except Exception as exc:
        print(str(exc) if isinstance(exc,RuntimeError) and str(exc).startswith("HOLD: ") else "HOLD: Phase D approval validation failed ("+type(exc).__name__+")",file=sys.stderr)
        raise SystemExit(2)
