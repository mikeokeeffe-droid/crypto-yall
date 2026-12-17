"""Offline supervisor rehearsal with real durable checkpoint writes.

Only disposable fixture state and synthetic observations are used. No network,
signing, heartbeat delivery or service entrypoint. Production still requires
an independently authenticated checkpoint store, exclusive host ownership,
credential validation and independent review.
"""
from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory, NamedTemporaryFile

from testnet_paper_review import watchdog_v2_checkpoint_review as checkpoint
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle
from testnet_paper_review.testnet_readonly_emergency_watch import ExposureWatchResult
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger

REVIEW_HOLD = True

@dataclass(frozen=True)
class SupervisorRehearsal:
    completed_cycles: int
    checkpoint_phase: str
    would_ping_count: int
    legacy_incident_unresolved: bool = True
    monitoring_authorized: bool = False
    may_send_heartbeat: bool = False
    may_trade: bool = False
    may_close: bool = False

def _save(path, state):
    """Atomic fixture save: flush file, replace, then flush parent directory."""
    tmp = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".checkpoint-",
                                delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(json.dumps(asdict(state), sort_keys=True).encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

def _load(path):
    data = json.loads(path.read_text(encoding="ascii"))
    return checkpoint.Checkpoint(**data)

def _snapshot(ledger_directory):
    path = ledger_directory / "watchdog-incidents.sqlite3"
    if any(os.path.lexists(str(path) + s) for s in ("-journal", "-wal", "-shm")):
        raise checkpoint.ContinuityHold("HOLD: unfinished SQLite transaction")
    with path.open("rb") as stream:
        data = stream.read(checkpoint.MAX_INITIAL_BYTES + 1)
    if not 0 < len(data) <= checkpoint.MAX_INITIAL_BYTES:
        raise checkpoint.ContinuityHold("HOLD: invalid ledger snapshot")
    return data

def _cycle(path, ledger_directory, *, binding_id, sequence, receipt):
    """Private fixture path; no live observer or externally supplied callback."""
    pending = checkpoint.prepare_cycle(_load(path), binding_id=binding_id,
        expected_sequence=sequence, snapshot=_snapshot(ledger_directory))
    _save(path, pending)
    result = run_cycle(ledger_directory, inspect=lambda: receipt, clock=lambda: 0)
    ready = checkpoint.complete_cycle(pending, binding_id=binding_id,
        expected_sequence=sequence, snapshot=_snapshot(ledger_directory),
        receipt=result)
    _save(path, ready)
    if _load(path) != ready:
        raise checkpoint.ContinuityHold("HOLD: checkpoint persistence mismatch")
    # Offline marker only: no transport call and no heartbeat authority.
    return ready.sequence

def rehearse(receipts):
    """Exercise bounded, isolated cycles; reload the checkpoint each time."""
    if REVIEW_HOLD is not True:
        raise RuntimeError("HOLD: offline boundary changed")
    if (type(receipts) not in (list, tuple) or not 1 <= len(receipts) <= 100
            or any(r is not None and type(r) is not ExposureWatchResult
                   for r in receipts)):
        raise ValueError("HOLD: invalid synthetic observations")
    import hashlib
    with TemporaryDirectory(prefix="v2-supervisor-offline-") as tmp:
        root = Path(tmp)
        ledger = root / "ledger"
        ledger.mkdir(mode=0o700)
        with WatchdogLedger(ledger, initialize=True):
            pass
        path = root / "checkpoint.json"
        initial = _snapshot(ledger)
        deployment = {"reviewed_commit": "a"*40, "manifest_sha256": "b"*64,
                      "legacy_backup_sha256": "c"*64}
        binding = dict(deployment, scope="TESTNET_MONITORING_ONLY",
                       initial_ledger_sha256=hashlib.sha256(initial).hexdigest())
        genesis = checkpoint.initial_checkpoint(binding, deployment=deployment,
                                                 snapshot=initial)
        _save(path, genesis)
        sequence = 0
        for receipt in receipts:
            try:
                sequence = _cycle(path, ledger, binding_id=genesis.binding_id,
                                  sequence=sequence, receipt=receipt)
            except checkpoint.ContinuityHold:
                break
        return SupervisorRehearsal(sequence, _load(path).phase, sequence)

def main():
    return 2
