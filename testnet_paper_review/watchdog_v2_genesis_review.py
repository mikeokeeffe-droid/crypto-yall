"""One-time monitoring-only genesis candidate; no operational CLI.

Stage a read-only legacy backup and new V2 bytes under root control. Publish
the V2 ledger and protected anchor only after independently authenticated
approval of the exact stage binding. Existing, partial or competing genesis
state is a HOLD, never an automatic reset/retry. No order or service start.
"""
from dataclasses import asdict
import hashlib
import hmac
import json
import os
import pwd
import secrets
import selectors
import subprocess
from pathlib import Path
import sqlite3
import stat
from tempfile import TemporaryDirectory
import time

from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as store
from testnet_paper_review import watchdog_v2_host_context_review as host
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary
from testnet_paper_review import watchdog_v2_ledger_binding_review as binding
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger

REVIEW_HOLD=True
LEGACY=Path("/home/testadmin/crypto-yall-watchdog-state")
V2=Path("/home/testadmin/crypto-yall-watchdog-v2-state")
STAGED_LEDGER="v2-initial-ledger.sqlite3"
BINDING="genesis-binding.json"
STARTED="genesis-started.json"
STAGED="genesis-staged.json"
INSTALLING="genesis-install-started.json"
MAX_SECONDS=8


class GenesisHold(RuntimeError):
    pass


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(value):
    return json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")


def _directory(path,owner,*,empty=False):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if (info.st_uid!=owner or stat.S_IMODE(info.st_mode)!=0o700
                or (empty and os.listdir(fd))):
            raise GenesisHold("HOLD: directory is not private and empty")
        return fd
    except Exception:
        os.close(fd)
        raise


def _write_once(fd,name,raw,*,owner,gid=None):
    if type(raw) is not bytes:
        raise GenesisHold("HOLD: invalid genesis bytes")
    dest=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=fd)
    with os.fdopen(dest,"wb") as stream:
        os.fchmod(stream.fileno(),0o600)
        # Keep root ownership while writing; transfer only after complete bytes.
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
        if os.fstat(stream.fileno()).st_uid!=owner or gid is not None:
            os.fchown(stream.fileno(),owner,-1 if gid is None else gid)
        os.fsync(stream.fileno())
    os.fsync(fd)


def _legacy_backup_bytes(directory,*,owner,clock=time.monotonic):
    """Run ONLY as the unprivileged legacy owner, on a read-only mount.

    SQLite online backup captures a consistent committed snapshot even while
    the old watchdog cycles. Never open the original for write, migrate it,
    or serialize a clear incident. The root supervisor hashes but never
    parses this user-owned database.
    """
    if os.getuid()!=owner or owner==0:
        raise GenesisHold("HOLD: backup must run as unprivileged legacy owner")
    dfd=_directory(directory,owner)
    try:
        path=Path(directory)/boundary.LEDGER
        before=path.lstat()
        if (not stat.S_ISREG(before.st_mode) or before.st_uid!=owner
                or stat.S_IMODE(before.st_mode)!=0o600 or before.st_nlink!=1
                or not 0<before.st_size<=host.MAX_BACKUP_BYTES):
            raise GenesisHold("HOLD: unsafe original ledger")
        started=clock()
        src=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=1)
        dst=sqlite3.connect(":memory:")
        try:
            src.execute("PRAGMA query_only=ON")
            page_size=src.execute("PRAGMA page_size").fetchone()[0]
            def progress(status,remaining,total):
                if not 0<=clock()-started<=MAX_SECONDS or total*page_size>host.MAX_BACKUP_BYTES:
                    raise GenesisHold("HOLD: backup deadline or size exceeded")
            src.backup(dst,pages=16,progress=progress,sleep=.05)
            if dst.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
                raise GenesisHold("HOLD: backup integrity failure")
            rows=dst.execute("SELECT id,pending,incident FROM watchdog").fetchall()
            if (len(rows)!=1 or rows[0][0]!=1 or rows[0][1] not in (0,1)
                    or type(rows[0][2]) is not str or not rows[0][2]):
                raise GenesisHold("HOLD: backup does not preserve unresolved incident")
            raw=dst.serialize()
        finally:
            dst.close()
            src.close()
        after=path.lstat()
        if ((before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino)
                or (os.fstat(dfd).st_dev,os.fstat(dfd).st_ino)!=(Path(directory).lstat().st_dev,Path(directory).lstat().st_ino)
                or not 0<=clock()-started<=MAX_SECONDS
                or not 0<len(raw)<=host.MAX_BACKUP_BYTES):
            raise GenesisHold("HOLD: backup source continuity unverified")
        return raw
    finally:
        os.close(dfd)


def _held_backup_entry():
    """Fixed child entry; launch only in the independently reviewed sandbox."""
    if REVIEW_HOLD is not False or os.geteuid()==0:
        return 2
    try:
        import sys
        raw=_legacy_backup_bytes(LEGACY,owner=os.getuid())
        sys.stdout.buffer.write(raw)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        return 2


def _stage(*,trust_dir,anchor_dir,v2_dir,admin_uid,v2_uid,reviewed_commit,
           manifest_sha256,backup_once):
    """Fixture-compatible protected staging; root never parses legacy bytes."""
    trust=anchor=v2=None
    try:
        if not host._hex(reviewed_commit,40) or not host._hex(manifest_sha256):
            raise GenesisHold("HOLD: invalid reviewed deployment identity")
        trust=_directory(trust_dir,admin_uid,empty=True)
        anchor=_directory(anchor_dir,admin_uid,empty=True)
        v2=_directory(v2_dir,v2_uid,empty=True)
        # Persist an irreversible start marker before the first backup. No
        # retry after a partial sequence, even if the backup itself failed.
        _write_once(anchor,STARTED,_json({"phase":"STARTED"}),owner=admin_uid)
        legacy=backup_once()
        if (type(legacy) is not bytes or not 0<len(legacy)<=host.MAX_BACKUP_BYTES
                or not legacy.startswith(b"SQLite format 3\0")):
            raise GenesisHold("HOLD: invalid legacy backup receipt")
        _write_once(trust,host.LEGACY_BACKUP,legacy,owner=admin_uid)
        # Generate the new database from reviewed code in a protected private
        # scratch directory. This is not a copy/reset of the legacy database.
        with TemporaryDirectory(dir=trust_dir) as scratch:
            with WatchdogLedger(Path(scratch),initialize=True):
                pass
            fresh=(Path(scratch)/boundary.LEDGER).read_bytes()
        record={"scope":binding.SCOPE,"reviewed_commit":reviewed_commit,
                "manifest_sha256":manifest_sha256,"legacy_backup_sha256":_hash(legacy),
                "initial_ledger_sha256":_hash(fresh)}
        deployment={k:record[k] for k in ("reviewed_commit","manifest_sha256","legacy_backup_sha256")}
        initial=cp.initial_checkpoint(record,deployment=deployment,snapshot=fresh)
        if os.listdir(v2):
            raise GenesisHold("HOLD: V2 directory changed during genesis")
        _write_once(trust,STAGED_LEDGER,fresh,owner=admin_uid)
        _write_once(trust,BINDING,_json(record),owner=admin_uid)
        _write_once(anchor,STAGED,_json({"binding_id":initial.binding_id}),owner=admin_uid)
        return record
    except Exception:
        raise GenesisHold("HOLD: genesis staging unverified; never retry automatically") from None
    finally:
        for fd in (trust,anchor,v2):
            if fd is not None:
                os.close(fd)


def _publish(*,trust_dir,anchor_dir,v2_dir,admin_uid,v2_uid,v2_gid,verify_bundle):
    """Publish once, ONLY after the real signed policy authenticates this stage.

    verify_bundle is a private seam supplied by the fixed root host verifier
    in the held adapter, not an operator-provided boolean or receipt.
    """
    trust=anchor=v2=None
    try:
        trust=_directory(trust_dir,admin_uid)
        anchor=_directory(anchor_dir,admin_uid)
        v2=_directory(v2_dir,v2_uid,empty=True)
        if set(os.listdir(anchor))!={STARTED,STAGED}:
            raise GenesisHold("HOLD: prior or partial publication exists")
        record=host._json(host._read_at(trust,BINDING,4096,owner=admin_uid),4096)
        legacy=host._read_at(trust,host.LEGACY_BACKUP,host.MAX_BACKUP_BYTES,owner=admin_uid)
        fresh=host._read_at(trust,STAGED_LEDGER,binding.MAX_INITIAL_BYTES,owner=admin_uid)
        deployment={"reviewed_commit":record["reviewed_commit"],
                    "manifest_sha256":record["manifest_sha256"],
                    "legacy_backup_sha256":_hash(legacy)}
        initial=cp.initial_checkpoint(record,deployment=deployment,snapshot=fresh)
        if host._json(host._read_at(anchor,STAGED,4096,owner=admin_uid),4096)!={"binding_id":initial.binding_id}:
            raise GenesisHold("HOLD: genesis stage identity mismatch")
        scope=verify_bundle(trust,initial.binding_id)
        policy_raw=host._read_at(trust,host.POLICY,host.MAX_POLICY_BYTES,owner=admin_uid)
        if type(scope) is not host._VerifiedScope or not hmac.compare_digest(_hash(policy_raw),scope.policy_sha256):
            raise GenesisHold("HOLD: unsigned genesis scope")
        policy=host._json(policy_raw,host.MAX_POLICY_BYTES)
        if (scope.binding_id!=initial.binding_id or policy["binding_id"]!=initial.binding_id
                or any(policy[k]!=deployment[k] for k in deployment)):
            raise GenesisHold("HOLD: approval does not bind this genesis")
        # No writes to the V2 state until signed bundle has been verified.
        _write_once(anchor,INSTALLING,_json({"binding_id":initial.binding_id}),owner=admin_uid)
        _write_once(v2,boundary.LEDGER,fresh,owner=v2_uid,gid=v2_gid)
        actual,_=boundary._snapshot(v2_dir,owner=v2_uid)
        if actual!=fresh or set(os.listdir(v2))!={boundary.LEDGER}:
            raise GenesisHold("HOLD: published ledger does not match stage")
        if verify_bundle(trust,initial.binding_id)!=scope:
            raise GenesisHold("HOLD: approval changed during publication")
        _write_once(anchor,store.LOCK,b"",owner=admin_uid)
        _write_once(anchor,store.STATE,_json(asdict(initial)),owner=admin_uid)
        with store._lock_directory(anchor,admin_uid) as current:
            if current.load()!=initial:
                raise GenesisHold("HOLD: initial checkpoint mismatch")
        # Last durable marker gates runtime; a crash before this marker HOLDS.
        _write_once(anchor,store.GENESIS_COMPLETE,_json({
            "binding_id":initial.binding_id,"initial_ledger_sha256":initial.ledger_sha256}),owner=admin_uid)
        return initial
    except Exception:
        raise GenesisHold("HOLD: genesis publication incomplete; operator inspection required") from None
    finally:
        for fd in (trust,anchor,v2):
            if fd is not None:
                os.close(fd)


def _backup_argv(unit):
    """Fixed legacy snapshot sandbox, separate from the running legacy unit."""
    from testnet_paper_review import watchdog_v2_service_launcher_review as svc
    from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
    if svc._identity(unit)[0]!="legacy-snapshot":
        raise GenesisHold("HOLD: invalid snapshot unit")
    hidden=("-"+ipc.TRADING_STATE+" -"+ipc.V2_STATE+" -/etc/crypto-yall"
            " -/var/lib/crypto-yall -/etc/testnet-watchdog-heartbeat.url"
            " -/etc/testnet-watchdog-v2-heartbeat.url /proc")
    properties=svc.COMMON+("User=testadmin","Group=testadmin",
        "BindReadOnlyPaths="+str(LEGACY),"InaccessiblePaths="+hidden,
        "PrivateNetwork=yes","IPAddressDeny=any","RestrictAddressFamilies=AF_UNIX",
        "TimeoutStartSec=10s")
    code=("import sys; sys.path.insert(0,"+repr(ipc.DEPLOYMENT)+"); "
          "from testnet_paper_review.watchdog_v2_genesis_review import _held_backup_entry; "
          "raise SystemExit(_held_backup_entry())")
    args=[ipc.SYSTEMD_RUN,"--system","--quiet","--wait","--pipe","--collect",
          "--service-type=oneshot","--unit="+unit]
    for prop in properties:
        args.extend(("--property",prop))
    args.extend(("--",ipc.PYTHON,"-I","-B","-c",code))
    return tuple(args)


def _capture_snapshot(child,*,timeout=12.0):
    """Bounded raw bytes from the directly spawned unprivileged backup child."""
    deadline=time.monotonic()+timeout
    raw=bytearray()
    fd=child.stdout.fileno()
    os.set_blocking(fd,False)
    with selectors.DefaultSelector() as selector:
        selector.register(fd,selectors.EVENT_READ)
        while True:
            left=deadline-time.monotonic()
            if left<=0 or not selector.select(left):
                raise GenesisHold("HOLD: legacy backup timed out")
            try:
                part=os.read(fd,min(65536,host.MAX_BACKUP_BYTES+1-len(raw)))
            except BlockingIOError:
                continue
            if not part:
                break
            raw.extend(part)
            if len(raw)>host.MAX_BACKUP_BYTES:
                raise GenesisHold("HOLD: legacy backup exceeded bound")
    left=deadline-time.monotonic()
    if left<=0 or child.wait(timeout=left)!=0 or not raw.startswith(b"SQLite format 3\0"):
        raise GenesisHold("HOLD: legacy backup child unverified")
    return bytes(raw)


def _held_snapshot():
    from testnet_paper_review import watchdog_v2_service_launcher_review as svc
    from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
    if REVIEW_HOLD is not False or svc.REVIEW_HOLD is not False or os.geteuid()!=0:
        raise GenesisHold("HOLD: legacy backup launcher not commissioned")
    unit=svc.PREFIX+"legacy-snapshot-"+secrets.token_hex(12)+".service"
    child=None
    try:
        child=subprocess.Popen(_backup_argv(unit),stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=ipc.ENV,close_fds=True)
        return _capture_snapshot(child)
    finally:
        try:
            if child is not None:
                if child.poll() is None:
                    child.kill()
                child.wait(timeout=2)
                child.stdout.close()
        finally:
            svc._stop_and_verify(unit)


def _create_private(path):
    """Root-only exact directory creation; no existing directory is reused."""
    path=Path(path)
    try:
        parent=host._trusted_directory(path.parent)
    except FileNotFoundError:
        # Only the single crypto-yall parent under existing /etc or /var/lib.
        if path.parent.name!="crypto-yall" or path.parent.parent not in (Path("/etc"),Path("/var/lib")):
            raise
        grand=host._trusted_directory(path.parent.parent)
        try:
            os.mkdir(path.parent.name,mode=0o755,dir_fd=grand)
            os.fsync(grand)
        finally:
            os.close(grand)
        parent=host._trusted_directory(path.parent)
    try:
        os.mkdir(path.name,mode=0o700,dir_fd=parent)
        os.fsync(parent)
    finally:
        os.close(parent)


def _held_prepare(reviewed_commit):
    """Held non-activating first phase. Explicitly no service startup."""
    if REVIEW_HOLD is not False or os.geteuid()!=0:
        raise GenesisHold("HOLD: genesis preparation not approved")
    user=pwd.getpwnam("testadmin")
    if user.pw_uid==0 or os.path.lexists(host.DIRECTORY) or os.path.lexists(store.DIRECTORY):
        raise GenesisHold("HOLD: existing administrative state; never recreate")
    fd=_directory(V2,user.pw_uid,empty=True)
    os.close(fd)
    measured=host._measure_host()
    _create_private(Path(store.DIRECTORY))
    _create_private(host.DIRECTORY)
    return _stage(trust_dir=host.DIRECTORY,anchor_dir=store.DIRECTORY,v2_dir=V2,
        admin_uid=0,v2_uid=user.pw_uid,reviewed_commit=reviewed_commit,
        manifest_sha256=measured["manifest_sha256"],backup_once=_held_snapshot)


def _held_publish():
    """Held second phase; a real signed approval must bind the staged genesis."""
    if REVIEW_HOLD is not False or os.geteuid()!=0:
        raise GenesisHold("HOLD: genesis publication not approved")
    user=pwd.getpwnam("testadmin")
    if user.pw_uid==0:
        raise GenesisHold("HOLD: invalid V2 identity")
    for path in (host.DIRECTORY,Path(store.DIRECTORY)):
        fd=host._trusted_directory(path,private=True)
        os.close(fd)
    return _publish(trust_dir=host.DIRECTORY,anchor_dir=store.DIRECTORY,v2_dir=V2,
        admin_uid=0,v2_uid=user.pw_uid,v2_gid=user.pw_gid,
        verify_bundle=lambda fd,bid:host._check_bundle(fd,owner=0,binding_id=bid,
            measure_host=host._measure_host,now=int(time.time())))


def main():
    return 2


if __name__=="__main__":
    raise SystemExit(main())
