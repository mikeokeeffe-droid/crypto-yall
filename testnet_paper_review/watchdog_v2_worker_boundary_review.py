"""Held V2 supervisor/worker boundary; no service or network release.

The supervisor owns the checkpoint. The future authenticated fixed sandbox
worker owns the V2 ledger and returns only a bounded receipt; the supervisor
reads the ledger bytes itself rather than accepting a worker-supplied digest.
Private callbacks are test/integration seams, not authentication. Exclusive
host ownership, fixed sandbox transport and authenticated context are still
external prerequisites. No legacy access, signers, orders or recovery here.
"""
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import stat

from testnet_paper_review import watchdog_v2_operational_supervisor_review as supervisor
from testnet_paper_review import watchdog_v2_checkpoint_review as checkpoint
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt, run_cycle
from testnet_paper_review import watchdog_v2_monitoring_adapter as monitor
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
from testnet_paper_review.watchdog_v2_continuity_review import STATE_DIRECTORY
from testnet_paper_review.watchdog_v2_ledger_binding_review import MAX_INITIAL_BYTES

REVIEW_HOLD = True
LEDGER = "watchdog-incidents.sqlite3"
MAX_RECEIPT_BYTES = 512
OUTCOMES = frozenset(("FLAT", "BRACKET_OBSERVED", "UNVERIFIED", "UNKNOWN_ACK",
    "MISSING_STOP", "FOREIGN_EXPOSURE", "EMERGENCY_ATTEMPT", "READ_FAILED",
    "STALE_OBSERVATION", "INTERRUPTED_OR_COMPETING_WATCH", "UNEXPECTED_COMPLETION"))
FIELDS = frozenset(("outcome", "incident", "needs_operator", "may_trade", "may_close"))


class BoundaryHold(RuntimeError):
    pass


def _inode(info):
    return info.st_dev, info.st_ino


def _metadata(info):
    return (_inode(info), info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _snapshot(directory, *, owner, expected_identity=None):
    """Read stable bounded bytes through a pinned directory, never write SQLite.

    This is not a substitute for exclusive ownership or persistent physical
    binding. No privileged SQLite parser is used on worker-writable bytes.
    """
    if type(owner) is not int or owner < 0 or not Path(directory).is_absolute():
        raise BoundaryHold("HOLD: invalid ledger identity")
    dfd = None
    try:
        dfd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        root = os.fstat(dfd)
        if (root.st_uid != owner or stat.S_IMODE(root.st_mode) != 0o700
                or not stat.S_ISDIR(root.st_mode)):
            raise BoundaryHold("HOLD: unsafe V2 state directory")

        def no_sidecars():
            for suffix in ("-journal", "-wal", "-shm"):
                try:
                    os.stat(LEDGER + suffix, dir_fd=dfd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise BoundaryHold("HOLD: unfinished V2 ledger transaction")

        no_sidecars()
        fd = os.open(LEDGER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dfd)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner
                    or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
                    or not 0 < info.st_size <= MAX_INITIAL_BYTES):
                raise BoundaryHold("HOLD: unsafe V2 ledger")
            identity = (_inode(root), _inode(info))
            if expected_identity is not None and identity != expected_identity:
                raise BoundaryHold("HOLD: V2 ledger identity changed")
            data = stream.read(MAX_INITIAL_BYTES + 1)
            if (len(data) != info.st_size or not data.startswith(b"SQLite format 3\x00")
                    or _metadata(info) != _metadata(os.fstat(stream.fileno()))
                    or _metadata(info) != _metadata(os.stat(LEDGER, dir_fd=dfd,
                                                           follow_symlinks=False))):
                raise BoundaryHold("HOLD: unstable V2 ledger snapshot")
        no_sidecars()
        current = os.stat(directory, follow_symlinks=False)
        if (_inode(root) != _inode(current) or root.st_uid != current.st_uid
                or root.st_mode != current.st_mode):
            raise BoundaryHold("HOLD: V2 directory changed")
        return data, identity
    except (OSError, ValueError, TypeError):
        raise BoundaryHold("HOLD: V2 snapshot unavailable") from None
    finally:
        if dfd is not None:
            os.close(dfd)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise BoundaryHold("HOLD: duplicate worker receipt field")
        result[key] = value
    return result


def _decode(raw):
    """Accept only the worker's bounded non-secret CycleReceipt schema."""
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECEIPT_BYTES:
        raise BoundaryHold("HOLD: invalid worker receipt length")
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
        if (type(value) is not dict or set(value) != FIELDS
                or type(value["outcome"]) is not str or value["outcome"] not in OUTCOMES
                or (value["incident"] is not None and
                    (type(value["incident"]) is not str or value["incident"] not in OUTCOMES))
                or type(value["needs_operator"]) is not bool
                or value["may_trade"] is not False or value["may_close"] is not False
                or value["needs_operator"] is not
                    (value["outcome"] != "FLAT" or value["incident"] is not None)):
            raise BoundaryHold("HOLD: invalid worker receipt")
        return CycleReceipt(**value)
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise BoundaryHold("HOLD: invalid worker receipt") from None


def _encode(receipt):
    if type(receipt) is not CycleReceipt:
        raise BoundaryHold("HOLD: invalid cycle receipt")
    raw = json.dumps(asdict(receipt), sort_keys=True, separators=(",", ":")).encode("ascii")
    _decode(raw)
    return raw


class _WorkerBoundary:
    """Single-invocation worker facade for the existing checkpoint supervisor.

    The private callbacks must eventually be supplied by a reviewed fixed
    sandbox launcher, not a command, receipt, URL or token supplied by users.
    The delivery callback is only reached via the supervisor after durable READY.
    A failure poisons this session; it is never reused or retried.
    """
    def __init__(self, *, store, binding_id, directory, owner, observe_once, deliver_once,allow_active=False):
        self.store = store
        self.binding_id = binding_id
        if type(allow_active) is not bool:
            raise BoundaryHold("HOLD: invalid monitoring mode")
        self.allow_active=allow_active
        self.initial = None
        self.after_digest = None
        self.directory = directory
        self.owner = owner
        self._observe_once = observe_once
        self._deliver_once = deliver_once
        self.identity = None
        self.phase = "NEW"
        self.receipt = None

    def snapshot(self):
        if self.phase not in ("NEW", "OBSERVED"):
            raise BoundaryHold("HOLD: unexpected snapshot request")
        try:
            data, self.identity = _snapshot(self.directory, owner=self.owner,
                                             expected_identity=self.identity)
            current = self.store.load()
            digest = hashlib.sha256(data).hexdigest()
            if self.phase == "NEW":
                if (type(current) is not checkpoint.Checkpoint
                        or current.binding_id != self.binding_id
                        or current.ledger_sha256 != digest):
                    raise BoundaryHold("HOLD: initial checkpoint mismatch")
                checkpoint.pending_phase(current,allow_active=self.allow_active)
                self.initial = current
                self.phase = "PREPARED"
            else:
                if current != replace(self.initial, phase=checkpoint.pending_phase(self.initial,allow_active=self.allow_active)):
                    raise BoundaryHold("HOLD: checkpoint not pending")
                self.after_digest = digest
                self.phase = "VERIFIED"
            return data
        except Exception:
            self.phase = "FAILED"
            raise BoundaryHold("HOLD: worker snapshot failed") from None

    def observe(self):
        if self.phase != "PREPARED":
            raise BoundaryHold("HOLD: unexpected worker invocation")
        self.phase = "FAILED"
        try:
            if self.store.load() != replace(self.initial, phase=checkpoint.pending_phase(self.initial,allow_active=self.allow_active)):
                raise BoundaryHold("HOLD: checkpoint not pending")
            self.receipt = _decode(self._observe_once())
            self.phase = "OBSERVED"
            return self.receipt
        except Exception:
            raise BoundaryHold("HOLD: worker observation failed") from None

    def success(self):
        if (self.phase != "VERIFIED" or self.initial.phase!="READY"
                or self.receipt != CycleReceipt("FLAT", None, False)):
            raise BoundaryHold("HOLD: no verified flat worker cycle")
        self.phase = "FAILED"
        try:
            expected = checkpoint.Checkpoint(self.binding_id, self.initial.sequence + 1,
                                               "READY", self.after_digest)
            if self.store.load() != expected:
                raise BoundaryHold("HOLD: durable READY not verified")
            self._deliver_once()
            self.phase = "DELIVERED"
        except Exception:
            raise BoundaryHold("HOLD: worker delivery unverified") from None


def _review_cycle(store, *, binding_id, directory, owner, observe_once,
                  deliver_once, verify_context,allow_active=False):
    """Private integration seam; no execution context is authenticated here."""
    worker = _WorkerBoundary(store=store, binding_id=binding_id,
                             directory=directory, owner=owner,
                             observe_once=observe_once, deliver_once=deliver_once,allow_active=allow_active)
    return supervisor._cycle(store, binding_id=binding_id, worker=worker,
                             verify_context=verify_context,allow_active=allow_active)


def _held_observer():
    """Fixed-path observer candidate for future independently reviewed sandbox."""
    if REVIEW_HOLD is not False or monitor.COMMISSIONING_HOLD is not False:
        raise BoundaryHold("HOLD: worker not commissioned")
    if (os.geteuid() == 0
            or os.access("/home/testadmin/crypto-yall-testnet-state/testnet-agent.key", os.R_OK)
            or os.path.lexists("/home/testadmin/crypto-yall-watchdog-state")):
        raise BoundaryHold("HOLD: worker isolation not established")
    monitor._verify_existing_ledger()

    def inspect():
        receipt = inspect_one_shot_exposure()
        if receipt.stage == "ENTRY_CONSUMED_BUT_FLAT":
            raise BoundaryHold("HOLD: unexpected entry attempt")
        return receipt

    return _encode(run_cycle(STATE_DIRECTORY, inspect=inspect))


def main():
    # Never a live worker/service entrypoint, even if a hold flag is changed.
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
