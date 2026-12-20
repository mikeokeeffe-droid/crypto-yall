"""Held, privileged checkpoint-store candidate; no operational entrypoint.

The root-owned store is the trusted local continuity anchor. It does not
protect against rollback by root or whole-host restoration. A reviewed
supervisor must hold the lock across the entire monitoring invocation and
establish the actual deployment, ledger, credentials and observation.
No genesis creation, incident reset, network or trade authorization here.
"""
from contextlib import contextmanager
from dataclasses import asdict
import fcntl
import json
import os
import secrets
import stat

from testnet_paper_review import watchdog_v2_checkpoint_review as cp

DIRECTORY = "/var/lib/crypto-yall/watchdog-v2-supervisor"
STATE = "checkpoint.json"
LOCK = "checkpoint.lock"
GENESIS_COMPLETE = "genesis-complete.json"
MAX_BYTES = 4096
REVIEW_HOLD = True

class StoreHold(RuntimeError):
    pass

def _private(info, uid, directory=False):
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    mode = 0o700 if directory else 0o600
    if (not kind(info.st_mode) or info.st_uid != uid
            or stat.S_IMODE(info.st_mode) != mode
            or (not directory and info.st_nlink != 1)):
        raise StoreHold("HOLD: unsafe checkpoint object")

def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise StoreHold("HOLD: duplicate checkpoint field")
        result[key] = value
    return result

def _validate(state):
    if type(state) is not cp.Checkpoint or type(state.phase) is not str or state.phase not in cp.PHASES:
        raise StoreHold("HOLD: invalid checkpoint")
    try:
        cp._verify(state, binding_id=state.binding_id,
                   expected_sequence=state.sequence, phase=state.phase)
    except cp.ContinuityHold:
        raise StoreHold("HOLD: invalid checkpoint") from None
    return state

class _LockedStore:
    """Internal store; its caller must already hold the exclusive lock."""
    def __init__(self, dirfd, uid):
        self.dirfd = dirfd
        self.uid = uid
        self.closed = False
        self.failed = False

    def _guard(self):
        if self.closed or self.failed:
            raise StoreHold("HOLD: checkpoint session unavailable")

    def load(self):
        self._guard()
        try:
            fd = os.open(STATE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                         dir_fd=self.dirfd)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                _private(info, self.uid)
                if not 0 < info.st_size <= MAX_BYTES:
                    raise StoreHold("HOLD: invalid checkpoint length")
                data = stream.read(MAX_BYTES + 1)
                if len(data) != info.st_size:
                    raise StoreHold("HOLD: checkpoint changed")
            value = json.loads(data.decode("ascii"), object_pairs_hook=_unique)
            if type(value) is not dict or set(value) != {
                    "binding_id", "sequence", "phase", "ledger_sha256"}:
                raise StoreHold("HOLD: invalid checkpoint schema")
            return _validate(cp.Checkpoint(**value))
        except (OSError, ValueError, TypeError):
            self.failed = True
            raise StoreHold("HOLD: checkpoint unreadable") from None
        except StoreHold:
            self.failed = True
            raise

    def advance(self, expected, next_state):
        """Compare-and-swap for flat and active monitoring transitions.

        WATCHING_PENDING cannot transition to flat READY. No rollback or
        reset is allowed for either interrupted pending phase.

        A failed persistence call poisons the session; never emit success
        from that invocation. No operation resets PENDING to the old READY.
        """
        self._guard()
        _validate(expected)
        _validate(next_state)
        if self.load() != expected or expected.binding_id != next_state.binding_id:
            raise StoreHold("HOLD: stale or foreign checkpoint")
        transitions={
            "READY":("PENDING",),
            "WATCHING":("WATCHING_PENDING",),
            "PENDING":("READY","WATCHING"),
            "WATCHING_PENDING":("WATCHING",),
        }
        valid=expected.sequence<cp.MAX_SEQUENCE and next_state.phase in transitions[expected.phase]
        if expected.phase in cp.START_PHASES:
            valid=valid and next_state.sequence==expected.sequence and next_state.ledger_sha256==expected.ledger_sha256
        else:
            valid=valid and next_state.sequence==expected.sequence+1
        if not valid:
            raise StoreHold("HOLD: invalid checkpoint transition")
        name = ".checkpoint-" + secrets.token_hex(16)
        created = False
        try:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=self.dirfd)
            created = True
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                _private(os.fstat(stream.fileno()), self.uid)
                stream.write(json.dumps(asdict(next_state), sort_keys=True,
                                        separators=(",", ":")).encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, STATE, src_dir_fd=self.dirfd, dst_dir_fd=self.dirfd)
            created = False
            os.fsync(self.dirfd)
            if self.load() != next_state:
                raise StoreHold("HOLD: checkpoint verification failed")
        except (OSError, StoreHold):
            self.failed = True
            raise StoreHold("HOLD: checkpoint persistence unverified") from None
        finally:
            if created:
                try:
                    os.unlink(name, dir_fd=self.dirfd)
                except OSError:
                    self.failed = True

@contextmanager
def _lock_directory(dirfd, uid):
    """Fixture-compatible private helper; never creates the lock or state."""
    _private(os.fstat(dirfd), uid, directory=True)
    fd = None
    store = None
    try:
        fd = os.open(LOCK, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK,
                     dir_fd=dirfd)
        _private(os.fstat(fd), uid)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        store = _LockedStore(dirfd, uid)
        store.load()
        yield store
    except OSError:
        raise StoreHold("HOLD: checkpoint lock unavailable") from None
    finally:
        if store is not None:
            store.closed = True
        if fd is not None:
            os.close(fd)

def _require_genesis(dirfd,uid,state):
    """Runtime refuses an anchor without the final durable genesis marker."""
    try:
        fd=os.open(GENESIS_COMPLETE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=dirfd)
        with os.fdopen(fd,"rb") as stream:
            info=os.fstat(stream.fileno())
            _private(info,uid)
            if not 0<info.st_size<=MAX_BYTES:
                raise StoreHold("HOLD: invalid genesis marker length")
            raw=stream.read(MAX_BYTES+1)
            if len(raw)!=info.st_size:
                raise StoreHold("HOLD: genesis marker changed")
        value=json.loads(raw.decode("ascii"),object_pairs_hook=_unique)
        if (type(value) is not dict or set(value)!={"binding_id","initial_ledger_sha256"}
                or value["binding_id"]!=state.binding_id or not cp._hex(value["initial_ledger_sha256"])
                or (state.sequence==0 and state.ledger_sha256!=value["initial_ledger_sha256"])):
            raise StoreHold("HOLD: genesis marker not bound to checkpoint")
    except Exception:
        raise StoreHold("HOLD: completed genesis not verified") from None


@contextmanager
def _root_store():
    """Held production candidate. Existing root-controlled directory only."""
    if REVIEW_HOLD is not False or os.geteuid() != 0:
        raise StoreHold("HOLD: privileged store not released")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for component in DIRECTORY.strip("/").split("/"):
            info = os.fstat(fd)
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise StoreHold("HOLD: untrusted checkpoint ancestor")
            child = os.open(component, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        with _lock_directory(fd, 0) as store:
            _require_genesis(fd,0,store.load())
            yield store
    finally:
        os.close(fd)

def main():
    return 2
