"""Install only the unarmed risk-controlled sender source after Phase B.
No monitor change, journal write, signing-key read or approval creation.
"""
import json
import os
from pathlib import Path
import pwd
import re
import sys
import time

BASE=Path("/opt/crypto-yall")
PREVIOUS="3c190195386e90ec835169bd3db9badef6f21b57"


def main():
    if os.getuid()!=0 or len(sys.argv)!=4:raise RuntimeError("root operator invocation required")
    mode,stage,commit=sys.argv[1:];stage=Path(stage)
    if mode not in ("preflight","install") or stage.parent!=BASE or not re.fullmatch(r"\.aggressive-risk-c\.[A-Za-z0-9]+",stage.name) or not re.fullmatch(r"[a-f0-9]{40}",commit):
        raise RuntimeError("invalid root staging")
    if Path(__file__).resolve()!=stage/"testnet_paper_review"/"deployment"/"aggressive_risk_install_phase_c.py":
        raise RuntimeError("invalid source")
    sys.path.insert(0,str(stage))
    from testnet_paper_review.deployment import aggressive_stop_install_phase_a as p
    from testnet_paper_review.deployment import aggressive_stop_bind_phase_b as phase_b
    from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
    from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as mb
    from testnet_paper_review import aggressive_sol_monitor_service_review as mon
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    q=p.require
    bak=p.BACKUP/"phase-b-before-recovery-binding";archive=p.BACKUP/"phase-c-before-risk-release"
    sourcebak=BASE/"aggressive_stop_risk_backup_20261229"
    for path in (BASE,*BASE.parents,stage,p.SENDER,p.MONITOR,p.SC,p.MC,p.BACKUP,p.CODE_BACKUP,bak):
        p.root_dir(path,private=path in (p.SC,p.MC,p.BACKUP,p.CODE_BACKUP,bak))
    q(not p.present(archive) and not p.present(sourcebak),"Phase C already started")
    q(not p.present(p.SC/"approval") and not p.present(Path("/etc/crypto-yall/daily-execution-sender/approval")) and not p.present(Path("/etc/crypto-yall/daily-execution-sender/agent.key")),"sending authority unexpectedly present")
    p.private_file(p.SC/"agent.key",0o400) # Metadata only.
    b.validate_exclusive_fence();p.unit_files(stage);p.stopped(("model","sender"))
    q(p.prop(p.UNIT+"monitor.timer","ActiveState")=="active" and p.prop(p.UNIT+"monitor.timer","UnitFileState")=="enabled","independent monitor not active")
    sr=p.read_private(p.SC/"release.json");mr=p.read_private(p.MC/"assignment.json");hr=p.read_private(p.MC/"handoff.json")
    before_s=p.read_private(bak/"phase-a-release.json");before_m=p.read_private(bak/"phase-a-assignment.json")
    auth=json.loads(p.read_private(bak/"monitor-recovery-authorized.json"));audit=json.loads(p.read_private(bak/"monitor-recovery-record.json"))
    phase_b.validate_record(audit,auth)
    q(auth["sender_sha256"]==p.digest(before_s) and auth["monitor_sha256"]==p.digest(before_m) and auth["phase_a_commit"]==PREVIOUS and auth["scope"]==phase_b.SCOPE,"archived authorization mismatch")
    q((sr,mr)==phase_b.bind_assignments(json.loads(before_s),json.loads(before_m),trial._digest(audit)),"not exact Phase B bound release")
    model=pwd.getpwnam(b.MODEL_USER);admin=pwd.getpwnam("testadmin")
    def ident(path,directory=True,uid=admin.pw_uid,mode=None):
        return b.identity(path,uid=uid,mode=mode if mode is not None else (0o700 if directory else 0o600),directory=directory)
    sig=ident(b.SIGNAL,uid=model.pw_uid,mode=0o750)
    a=b.parse_release(sr,manifest=b.measure(p.SENDER),model_uid=model.pw_uid,signal_identity=sig);b.signal_dir(a)
    ma=json.loads(mr);h=json.loads(hr)
    ids={"journal_identity":ident(mon.JOURNAL),"monitor_identity":ident(mon.MONITOR),"database_identity":ident(mon.MONITOR/"monitor.sqlite3",False)}
    url=p.read_private(p.MC/"check.url").decode("ascii").strip()
    mb.validate_assignment(ma,url,manifest=mb.measure(p.MONITOR),identities=ids)
    mon._destination(url,(ma["legacy_sha256"],ma["v2_sha256"],ma["daily_sha256"]))
    q(a["commit"]==ma["release_commit"]==PREVIOUS and a["monitor_assignment_sha256"]==p.digest(mr)
        and a["journal_identity"]==ids["journal_identity"] and a["transport_identity"]==ident(t.ROOT)
        and a["transport_db_identity"]==ident(t.ROOT/"transport.sqlite3",False)
        and a["handoff_sha256"]==ma["handoff_sha256"]==p.digest(hr)
        and h["result"]=="DAILY_HANDOFF_FLAT_VERIFIED" and h["nonce_floor"]==a["nonce_floor"],"release/state identity mismatch")
    terminal=phase_b.read_terminal(mon.JOURNAL,admin.pw_uid);fault,row,record=phase_b.monitor_snapshot(mon.MONITOR/"monitor.sqlite3")
    pending,incident,outcome,good,head,state,since,observed=row
    q(fault==audit["fault"] and record==audit and terminal["sha256"]==audit["terminal_head"]==head
      and incident is None and outcome=="FLAT_VERIFIED" and state=="IDLE" and since is None
      and type(good) is int and 0<=int(time.time())-good<=45,"healthy bound recovery required")
    # Preserve all original strategy inputs and model logic. Only the
    # Aggressive sender coordinator, tests and new risk tooling may differ.
    for name in b.NAMES-{"testnet_paper_review"}:
        q((stage/name).read_bytes()==(p.SENDER/name).read_bytes(),"original strategy changed")
    oldfiles={f.relative_to(p.SENDER).as_posix() for f in p.SENDER.rglob("*") if f.is_file()}
    newfiles={f.relative_to(stage).as_posix() for f in stage.rglob("*") if f.is_file()}
    permitted_changes={"testnet_paper_review/aggressive_sol_sender_service_review.py","testnet_paper_review/test_aggressive_sol_execution_review.py"}
    q(oldfiles<=newfiles,"source file removed")
    q(all((p.SENDER/f).read_bytes()==(stage/f).read_bytes() for f in oldfiles-permitted_changes),"unexpected installed source edit")
    # Only the independently reviewed new sender source and release identity
    # change; the original green monitor assignment and recovery audit remain.
    digest=b.measure(stage)
    new=p.canonical(dict(a,manifest=digest,commit=commit))
    b.parse_release(new,manifest=digest,model_uid=model.pw_uid,signal_identity=sig)
    if mode=="preflight":
        print("EXACT PHASE B RECOVERY, SENDER HOLD, ORIGINAL STRATEGY AND CANDIDATE SOURCE VERIFIED");return
    archive.mkdir(mode=0o700)
    os.rename(p.SC/"release.json",archive/"phase-b-release.json");p.fsync_dir(archive);p.fsync_dir(p.SC)
    os.rename(p.SENDER,sourcebak);os.rename(stage,p.SENDER);p.fsync_dir(BASE)
    p.write_new(p.SC/"release.json",new)
    q(not p.present(p.SC/"approval") and p.read_private(p.MC/"assignment.json")==mr,"monitor or approval changed")
    p.stopped(("model","sender"))
    print("RISK-CONTROLLED SENDER INSTALLED UNARMED - GREEN MONITOR AND ORIGINAL RECOVERY PRESERVED")

if __name__=="__main__":
    try:main()
    except Exception as exc:
        print(str(exc) if isinstance(exc,RuntimeError) and str(exc).startswith("HOLD: ") else "HOLD: Phase C install validation failed ("+type(exc).__name__+")",file=sys.stderr)
        raise SystemExit(2)
