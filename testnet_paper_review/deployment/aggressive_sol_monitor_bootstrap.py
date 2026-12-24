"""Operational read-only monitor bootstrap; no order transport or signer.

The service uses a root-provisioned assignment, bound to the measured
root-owned source tree and exact new state identities. No initialization,
incident clearing, or trade permission is ever performed by this process.
"""
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import stat
import struct
import sys
import time

STAGE=Path("/opt/crypto-yall/aggressive_execution_monitor_release")
SERVICE="testnet-aggressive-execution-monitor.service"
CREDENTIALS=Path("/run/credentials")/SERVICE
SCOPE="AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1"
HEX=re.compile(r"[a-f0-9]{64}")


def measure(root,*,owner=0):
    """Match sorted sha256sum of ./relative paths; reject mutable/symlinked code."""
    root=Path(root)
    def check(p,directory):
        s=p.lstat()
        if (s.st_uid!=owner or s.st_mode&0o022 or
                not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
                or not directory and s.st_nlink!=1):
            raise ValueError("unsafe source")
        return s
    check(root,True)
    if {p.name for p in root.iterdir()}!={"testnet_paper_review","signal_utils.py"}:
        raise ValueError("unexpected source root")
    rows=[];total=0
    def visit(directory):
        nonlocal total
        for p in directory.iterdir():
            if not re.fullmatch(r"[a-zA-Z0-9_.-]+",p.name):raise ValueError("unsafe source name")
            if stat.S_ISDIR(p.lstat().st_mode):
                check(p,True);visit(p);continue
            s=check(p,False)
            if len(rows)>=4096 or total+s.st_size>64*1024*1024:raise ValueError("oversized source")
            fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as f:
                a=os.fstat(f.fileno());raw=f.read(s.st_size+1);b=os.fstat(f.fileno())
            if ((a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns,a.st_ctime_ns)!=
                (s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns,s.st_ctime_ns)
                or (b.st_size,b.st_mtime_ns,b.st_ctime_ns)!=(a.st_size,a.st_mtime_ns,a.st_ctime_ns)
                or len(raw)!=s.st_size):raise ValueError("source changed")
            total+=len(raw);rows.append((p.relative_to(root).as_posix(),hashlib.sha256(raw).hexdigest()))
    visit(root)
    if not rows:raise ValueError("empty source")
    return hashlib.sha256("".join(digest+"  ./"+name+"\n" for name,digest in sorted(rows)).encode("ascii")).hexdigest()


def _credential_access(fd,s,uid):
    """Allow systemd's direct owner mode or exact Linux POSIX user ACL.

    The group bits of mode 0440 are the ACL mask, not a group grant.
    Require a read-only credential mount, and verify all ACL entries rather
    than relaxing group permissions on the original secret file.
    """
    if (not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or not 0<s.st_size<=4096
            or not os.fstatvfs(fd).f_flag&os.ST_RDONLY):
        raise ValueError("unsafe credential")
    mode=stat.S_IMODE(s.st_mode)
    if mode==0o400 and s.st_uid in (0,uid):
        return
    if mode!=0o440 or s.st_uid!=0 or s.st_gid!=0:
        raise ValueError("unsafe credential mode")
    raw=os.getxattr(fd,"system.posix_acl_access")
    # Linux POSIX ACL xattr v2: header + exactly five 8-byte entries.
    if len(raw)!=44 or struct.unpack_from("<I",raw)[0]!=2:
        raise ValueError("unsafe credential ACL")
    entries=[struct.unpack_from("<HHI",raw,offset) for offset in range(4,len(raw),8)]
    expected=[(1,4,0xffffffff),(2,4,uid),(4,0,0xffffffff),
              (16,4,0xffffffff),(32,0,0xffffffff)]
    if entries!=expected:
        raise ValueError("unsafe credential ACL")


def credential(name):
    if name not in ("assignment.json","check-url") or os.environ.get("CREDENTIALS_DIRECTORY")!=str(CREDENTIALS):
        raise ValueError("wrong credential mount")
    fd=os.open(CREDENTIALS,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        f=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=fd)
        with os.fdopen(f,"rb") as stream:
            s=os.fstat(stream.fileno())
            _credential_access(stream.fileno(),s,os.getuid())
            raw=stream.read(4097)
            if len(raw)!=s.st_size:raise ValueError("credential changed")
        return raw.decode("ascii").strip()
    finally:os.close(fd)


def validate_assignment(a,url,*,manifest,identities):
    required={"scope","monitor_only","manifest_sha256","release_commit","journal_identity",
              "monitor_identity","database_identity","legacy_sha256","v2_sha256","daily_sha256","check_sha256","handoff_sha256"}
    if (type(a) is not dict or set(a) not in (required,required|{"recovery_sha256"})
            or "recovery_sha256" in a and (type(a["recovery_sha256"]) is not str or not HEX.fullmatch(a["recovery_sha256"]))
            or a["scope"]!=SCOPE or a["monitor_only"] is not True
            or not isinstance(a["release_commit"],str) or not re.fullmatch(r"[a-f0-9]{40}",a["release_commit"])
            or any(not isinstance(a[k],str) or not HEX.fullmatch(a[k])
                   for k in ("manifest_sha256","legacy_sha256","v2_sha256","daily_sha256","check_sha256","handoff_sha256"))
            or a["manifest_sha256"]!=manifest or a["check_sha256"]!=hashlib.sha256(url.encode("ascii")).hexdigest()
            or len({a[k] for k in ("legacy_sha256","v2_sha256","daily_sha256","check_sha256")})!=4
            or any(a.get(k)!=identities[k] for k in ("journal_identity","monitor_identity","database_identity"))):
        raise ValueError("assignment mismatch")


def main():
    try:
        if os.getuid()==0 or os.getuid()!=pwd.getpwnam("testadmin").pw_uid:
            raise ValueError("wrong service user")
        for p in STAGE.parents:
            s=p.lstat()
            if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or s.st_mode&0o022:raise ValueError("source parent unsafe")
        a=json.loads(credential("assignment.json"));url=credential("check-url")
        digest=measure(STAGE)
        if type(a) is not dict or a.get("manifest_sha256")!=digest:raise ValueError("manifest mismatch")
        sys.path.insert(0,str(STAGE))
        from testnet_paper_review import aggressive_sol_monitor_service_review as m
        if m.REVIEW_HOLD is not True:raise ValueError("review sender hold changed")
        ids={"journal_identity":m._identity(m.JOURNAL,directory=True),
             "monitor_identity":m._identity(m.MONITOR,directory=True),
             "database_identity":m._identity(m.MONITOR/"monitor.sqlite3",directory=False)}
        validate_assignment(a,url,manifest=digest,identities=ids)
        forbidden=(a["legacy_sha256"],a["v2_sha256"],a["daily_sha256"])
        m._destination(url,forbidden)
        result=m.run_once(alert=lambda receipt:m.deliver(receipt,url=url,forbidden_digests=forbidden))
        # No journal head or credentials in service log; monitor is not a sender.
        print(json.dumps({"scope":SCOPE,"result":result.outcome,"incident":result.incident,
                          "observed_at_s":result.observed_at_s,"may_trade":False,"may_close":False},sort_keys=True))
        return 3 if result.incident is not None else 0
    except Exception:
        print("HOLD: monitor release or alert unavailable")
        return 2


if __name__=="__main__":raise SystemExit(main())
