"""Read-only deployment measurement for the held monitoring candidate.

The measurement is compatible with the existing sorted sha256sum manifest
using LC_ALL=C for the restricted ASCII filenames accepted here. It is not independent
approval, interpreter verification, or protection against a malicious root.
A trusted supervisor must establish those boundaries before importing code.
"""
import hashlib
import os
from pathlib import Path
import re
import stat

DEPLOYMENT = Path("/opt/crypto-yall/testnet_watchdog_v2")
MAX_FILES = 4096
MAX_BYTES = 64 * 1024 * 1024
_NAME = re.compile(r"[A-Za-z0-9_.-]+")
class ManifestHold(RuntimeError):
    pass

def _check(info, kind, owner):
    if (not kind(info.st_mode) or info.st_uid != owner
            or info.st_mode & 0o022):
        raise ManifestHold("HOLD: unsafe deployment ownership or mode")

def _measure(root, *, owner):
    """Measure a protected package tree; owner is injectable for offline tests."""
    if not root.is_absolute():
        raise ManifestHold("HOLD: deployment path must be absolute")
    _check(root.lstat(),stat.S_ISDIR,owner)
    if {p.name for p in root.iterdir()}!={"testnet_paper_review"}:
        raise ManifestHold("HOLD: unexpected deployment root entry")
    package=root/"testnet_paper_review"
    _check(package.lstat(),stat.S_ISDIR,owner)
    rows=[]
    total=0
    def visit(directory):
        nonlocal total
        for path in directory.iterdir():
            if not _NAME.fullmatch(path.name):
                raise ManifestHold("HOLD: unsupported deployment filename")
            info=path.lstat()
            if stat.S_ISDIR(info.st_mode):
                _check(info,stat.S_ISDIR,owner)
                visit(path)
                continue
            _check(info,stat.S_ISREG,owner)
            if info.st_nlink!=1 or len(rows)>=MAX_FILES or total+info.st_size>MAX_BYTES:
                raise ManifestHold("HOLD: unsafe deployment file")
            fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
            with os.fdopen(fd,"rb") as stream:
                before=os.fstat(stream.fileno())
                _check(before,stat.S_ISREG,owner)
                if before!=info or before.st_nlink!=1:
                    raise ManifestHold("HOLD: deployment changed during measurement")
                data=stream.read(info.st_size+1)
                after=os.fstat(stream.fileno())
                # Reading may legitimately change atime; compare content metadata.
                if (len(data)!=info.st_size or after.st_mtime_ns!=before.st_mtime_ns
                        or after.st_ctime_ns!=before.st_ctime_ns
                        or after.st_size!=before.st_size):
                    raise ManifestHold("HOLD: deployment changed during measurement")
            total+=len(data)
            name=path.relative_to(root).as_posix().encode("ascii")
            rows.append((name,hashlib.sha256(data).hexdigest().encode("ascii")))
    visit(package)
    if not rows:
        raise ManifestHold("HOLD: empty deployment")
    return hashlib.sha256(b"".join(digest+b"  "+name+b"\n"
                    for name,digest in sorted(rows))).hexdigest()

def measure_installed_manifest():
    try:
        for parent in DEPLOYMENT.parents:
            _check(parent.lstat(),stat.S_ISDIR,0)
        return _measure(DEPLOYMENT,owner=0)
    except (OSError,ValueError,RecursionError):
        raise ManifestHold("HOLD: deployment measurement failed") from None
