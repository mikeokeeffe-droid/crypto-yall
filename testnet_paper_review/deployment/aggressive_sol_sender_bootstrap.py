"""Root-assigned operational entry points for the virtual SOL Aggressive pilot.

Two separate services: a keyless original-model producer under a distinct UID,
and an exact Testnet sender under testadmin. The legacy review holds are never
changed. The sender requires the root-issued approval credential, measured
source, immutable assignment, matching monitor/journal/transport identities,
and fresh model/monitor evidence before the claimed signed adapter is used.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import struct
import sys
import tempfile
import time

STAGE=Path("/opt/crypto-yall/aggressive_execution_sender_release")
SIGNAL=Path("/var/lib/crypto-yall-aggressive-execution-signal")
MODEL_USER="crypto-yall-model"
MODEL_UNIT="testnet-aggressive-execution-model.service"
SENDER_UNIT="testnet-aggressive-execution-sender.service"
SCOPE="AGGRESSIVE_SOL_VIRTUAL_TESTNET_AUTOMATION_V1"
NAMES={"testnet_paper_review","signal_utils.py","aggressive_strategy.py","intraday_strategy.py","hyperliquid_executor.py",
       "intraday_data_loader.py","indicators.py","intraday_executor.py","aggressive_executor.py","backtester.py"}
SHA=re.compile(r"[0-9a-f]{64}")
SIGNAL_NAME="signal.json"
MAX_SIGNAL_BYTES=4096


class ReleaseHold(RuntimeError): pass
class SignalUnavailable(ReleaseHold): pass


def _root_path(p,directory=True):
    s=Path(p).lstat()
    if (s.st_uid!=0 or s.st_mode&0o022 or not
            (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
            or not directory and s.st_nlink!=1):
        raise ReleaseHold("unsafe root-owned release path")
    return s


def measure(stage=STAGE):
    stage=Path(stage)
    for p in (stage,*stage.parents):_root_path(p)
    if {p.name for p in stage.iterdir()}!=NAMES:
        raise ReleaseHold("unexpected release source tree")
    rows=[];total=0
    for root,dirs,files in os.walk(stage,followlinks=False):
        for name in dirs:
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+",name):raise ReleaseHold("unsafe directory")
            _root_path(Path(root)/name)
        for name in files:
            p=Path(root)/name;s=_root_path(p,False)
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+",name) or len(rows)>=4096 or total+s.st_size>64*1024*1024:
                raise ReleaseHold("unsafe source file")
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                a=os.fstat(f.fileno());raw=f.read(s.st_size+1);b=os.fstat(f.fileno())
            if ((a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns,a.st_ctime_ns)!=
                (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
                or (b.st_size,b.st_mtime_ns,b.st_ctime_ns)!=(a.st_size,a.st_mtime_ns,a.st_ctime_ns)
                or len(raw)!=s.st_size):raise ReleaseHold("source changed")
            total+=len(raw);rows.append((p.relative_to(stage).as_posix(),hashlib.sha256(raw).hexdigest()))
    return hashlib.sha256("".join(h+"  ./"+p+"\n" for p,h in sorted(rows)).encode("ascii")).hexdigest()


def _credential(unit,name):
    root=Path("/run/credentials")/unit
    if os.environ.get("CREDENTIALS_DIRECTORY")!=str(root):
        raise ReleaseHold("wrong credential mount")
    fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(f,"rb") as stream:
            s=os.fstat(stream.fileno());uid=os.getuid()
            if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or not 0<s.st_size<=4096
                    or not os.fstatvfs(stream.fileno()).f_flag&os.ST_RDONLY):
                raise ReleaseHold("unsafe credential")
            mode=stat.S_IMODE(s.st_mode)
            if not (mode==0o400 and s.st_uid in (0,uid)):
                if mode!=0o440 or s.st_uid!=0 or s.st_gid!=0:
                    raise ReleaseHold("unsafe credential mode")
                raw=os.getxattr(stream.fileno(),"system.posix_acl_access")
                expected=[(1,4,0xffffffff),(2,4,uid),(4,0,0xffffffff),
                          (16,4,0xffffffff),(32,0,0xffffffff)]
                if (len(raw)!=44 or struct.unpack_from("<I",raw)[0]!=2 or
                        [struct.unpack_from("<HHI",raw,i) for i in range(4,len(raw),8)]!=expected):
                    raise ReleaseHold("unsafe credential ACL")
            raw=stream.read(4097)
            if len(raw)!=s.st_size:raise ReleaseHold("credential changed")
            return raw
    finally:os.close(fd)


def identity(path,*,uid,mode,directory):
    s=Path(path).lstat()
    if (s.st_uid!=uid or stat.S_IMODE(s.st_mode)!=mode or
            not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
            or not directory and s.st_nlink!=1):
        raise ReleaseHold("state identity invalid")
    return [s.st_dev,s.st_ino]


def parse_release(raw,*,manifest,model_uid,signal_identity):
    a=json.loads(raw)
    fields={"scope","manifest","commit","model_uid","signal_identity","journal_identity",
            "transport_identity","transport_db_identity","monitor_assignment_sha256","handoff_sha256","nonce_floor"}
    if (type(a) is not dict or set(a)!=fields or a["scope"]!=SCOPE or a["manifest"]!=manifest
            or type(a["model_uid"]) is not int or a["model_uid"]!=model_uid
            or a["signal_identity"]!=signal_identity
            or type(a["nonce_floor"]) is not int or a["nonce_floor"]<0
            or not isinstance(a["commit"],str) or not re.fullmatch(r"[0-9a-f]{40}",a["commit"])
            or any(type(a[k]) is not str or SHA.fullmatch(a[k]) is None
                   for k in ("manifest","monitor_assignment_sha256","handoff_sha256"))
            or any(type(a[k]) is not list or len(a[k])!=2 or
                   any(type(v) is not int or v<=0 for v in a[k])
                   for k in ("journal_identity","transport_identity","transport_db_identity","signal_identity"))):
        raise ReleaseHold("assignment mismatch")
    return a


def validate_approval(release_raw,approval_raw):
    if approval_raw.strip()!=hashlib.sha256(release_raw).hexdigest().encode("ascii"):
        raise ReleaseHold("exact virtual sender release not approved")


def signal_dir(a,path=SIGNAL):
    s=Path(path).lstat()
    if (identity(path,uid=a["model_uid"],mode=0o750,directory=True)!=a["signal_identity"]
            or s.st_gid!=pwd.getpwnam("testadmin").pw_gid):
        raise ReleaseHold("model handoff directory changed")


def write_signal(a,signal,observed,*,path=SIGNAL):
    signal_dir(a,path)
    from dataclasses import asdict
    raw=json.dumps({"scope":SCOPE,"manifest":a["manifest"],"observed":observed,
                    "signal":asdict(signal)},sort_keys=True,allow_nan=False).encode("ascii")
    if len(raw)>MAX_SIGNAL_BYTES:raise ReleaseHold("oversized signal")
    fd,tmp=tempfile.mkstemp(prefix=".signal-",dir=path)
    try:
        with os.fdopen(fd,"wb") as stream:
            os.fchmod(stream.fileno(),0o640)
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        os.replace(tmp,Path(path)/SIGNAL_NAME)
        d=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:os.fsync(d)
        finally:os.close(d)
    finally:
        if os.path.lexists(tmp):os.unlink(tmp)


def read_signal(a,*,path=SIGNAL,clock=time.time):
    from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
    from testnet_paper_review import aggressive_sol_signal_review as model
    try:
        signal_dir(a,path)
        p=Path(path)/SIGNAL_NAME
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or stat.S_IMODE(s.st_mode)!=0o640
                    or s.st_uid!=a["model_uid"] or s.st_gid!=pwd.getpwnam("testadmin").pw_gid
                    or not 0<s.st_size<=MAX_SIGNAL_BYTES):
                raise ReleaseHold("invalid model receipt")
            raw=f.read(MAX_SIGNAL_BYTES+1)
            if len(raw)!=s.st_size:raise ReleaseHold("incomplete model receipt")
        v=json.loads(raw)
        if (type(v) is not dict or set(v)!={"scope","manifest","observed","signal"}
                or v["scope"]!=SCOPE or v["manifest"]!=a["manifest"]):
            raise ReleaseHold("unbound model receipt")
        signal=model.Observation(**v["signal"])
        lifecycle._validate_signal(signal,now=int(clock()),observed_at=v["observed"])
        return signal,v["observed"]
    except Exception as exc:
        raise SignalUnavailable("no fresh verified completed-candle model receipt") from exc


def _verify_release(unit):
    # The bootstrap itself is invoked by a root-owned unit from the root-owned
    # release. Before importing package code, measure the entire source tree.
    uid=pwd.getpwnam(MODEL_USER if unit==MODEL_UNIT else "testadmin").pw_uid
    model_uid=pwd.getpwnam(MODEL_USER).pw_uid
    if os.getuid()==0 or os.getuid()!=uid or model_uid==pwd.getpwnam("testadmin").pw_uid:
        raise ReleaseHold("wrong service UID")
    raw=_credential(unit,"release.json")
    digest=measure()
    ids=identity(SIGNAL,uid=model_uid,mode=0o750,directory=True)
    a=parse_release(raw,manifest=digest,model_uid=model_uid,signal_identity=ids)
    signal_dir(a)
    if unit==SENDER_UNIT:validate_approval(raw,_credential(unit,"approval"))
    sys.path.insert(0,str(STAGE))
    from testnet_paper_review import aggressive_sol_signal_review as model
    if model.original.verify_sources() is not True:
        raise ReleaseHold("model source differs")
    return a


def run_model():
    a=_verify_release(MODEL_UNIT)
    # No key or send authority is provided to this separate service UID.
    from testnet_paper_review import aggressive_sol_signal_review as execution
    signal,observed=execution.fresh_model()
    write_signal(a,signal,observed)
    print(json.dumps({"scope":SCOPE,"action":signal.action,"bar_close_ms":signal.bar_close_ms,
                      "result":"FRESH_MODEL_RECEIPT","may_trade":False},sort_keys=True),flush=True)


def validate_exclusive_fence():
    # The archived Daily units remain masked; a root rollback is outside
    # the trust boundary. Never authorize concurrent senders.
    for role in ("model","sender","monitor"):
        for suffix in ("service","timer"):
            p=Path("/etc/systemd/system")/f"testnet-daily-execution-{role}.{suffix}"
            if not p.is_symlink() or os.readlink(p)!="/dev/null":
                raise ReleaseHold("Daily unit fence missing")


def validate_sender(a):
    validate_exclusive_fence()
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    import importlib.metadata
    if (a["journal_identity"]!=m._identity(m.JOURNAL,directory=True)
            or a["transport_identity"]!=m._identity(t.ROOT,directory=True)
            or a["transport_db_identity"]!=m._identity(t.ROOT/"transport.sqlite3",directory=False)):
        raise ReleaseHold("execution state changed")
    raw=_credential(SENDER_UNIT,"monitor-assignment.json")
    if hashlib.sha256(raw).hexdigest()!=a["monitor_assignment_sha256"]:
        raise ReleaseHold("monitor assignment changed")
    monitor_assignment=json.loads(raw)
    if (monitor_assignment.get("scope")!="AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1"
            or monitor_assignment.get("monitor_only") is not True
            or monitor_assignment.get("handoff_sha256")!=a["handoff_sha256"]
            or monitor_assignment.get("journal_identity")!=a["journal_identity"]
            or monitor_assignment.get("monitor_identity")!=m._identity(m.MONITOR,directory=True)
            or monitor_assignment.get("database_identity")!=m._identity(m.MONITOR/"monitor.sqlite3",directory=False)):
        raise ReleaseHold("monitor identities changed")
    from hyperliquid.utils.constants import TESTNET_API_URL,MAINNET_API_URL
    if (importlib.metadata.version("hyperliquid-python-sdk")!=trial.SDK_VERSION_REVIEWED
            or TESTNET_API_URL!=trial.TESTNET_ENDPOINT or TESTNET_API_URL==MAINNET_API_URL
            or trial.HOST!="api.hyperliquid-testnet.xyz"
            or trial.REVIEW_HOLD is not True
            or trial.old_entry.ACTIVATION_HOLD is not True or trial.old_rescue.ACTIVATION_HOLD is not True
            or t.REVIEW_HOLD is not True):
        raise ReleaseHold("SDK, endpoint or legacy hold mismatch")
    return monitor_assignment


def run_sender():
    a=_verify_release(SENDER_UNIT)
    monitor_assignment=validate_sender(a)
    from testnet_paper_review import aggressive_sol_signed_transport_review as t
    from testnet_paper_review import aggressive_sol_sender_service_review as c
    from testnet_paper_review import aggressive_sol_monitor_service_review as m
    from testnet_paper_review import supervised_sol_testnet_trial as trial
    from hyperliquid.utils.signing import sign_l1_action
    # The root-issued release is the new commission boundary. The original
    # review-only callable and all historical sender holds remain unchanged.
    # This closure is reachable only after the actual service mount, release,
    # state identities and explicit operator approval have been checked.
    def dispatch(j,ledger,r):
        return t._send_claimed(j,ledger,r,wallet_loader=t.load_service_agent,
                              sign=sign_l1_action,post=trial._post)
    try:
        with t.TransportLedger(t.ROOT,nonce_floor=a["nonce_floor"]) as ledger:
            result=c._coordinate(m.JOURNAL,ledger,read_model=lambda:read_signal(a),
                    manifest=a["manifest"],gate=lambda j,now:t.read_monitor_gate(j,now=now,
                        assignment=monitor_assignment),dispatch=dispatch)
    except SignalUnavailable:
        print("HOLD: no fresh model receipt; no new entry or model close",flush=True);return 0
    except BlockingIOError:
        print("HOLD: journal or transport busy; no replay",flush=True);return 0
    except (c.SchedulerHold,t.TransportHold) as exc:
        print("HOLD: preclaim admission or proof unavailable; no retry of a claim",flush=True);return 0
    print(json.dumps({"scope":SCOPE,"result":result.outcome,"state":result.state},sort_keys=True),flush=True)
    return 3 if result.outcome.startswith("HOLD_") else 0


def main():
    parser=argparse.ArgumentParser(description="Assigned virtual Testnet Aggressive SOL service")
    parser.add_argument("mode",choices=("model","sender"))
    args=parser.parse_args()
    try:
        if args.mode=="model":run_model();return 0
        return run_sender()
    except Exception as exc:
        # Never output credential values, signatures, or raw HTTP responses.
        print("HOLD: virtual Aggressive service failure ("+type(exc).__name__+")",flush=True)
        return 2


if __name__=="__main__":raise SystemExit(main())
