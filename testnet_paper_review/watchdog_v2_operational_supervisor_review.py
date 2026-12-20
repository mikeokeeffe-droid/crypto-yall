"""Held supervisor orchestration; never an operational release entrypoint.

The root-side checkpoint store is separate from the unprivileged observer.
A future reviewed adapter must authenticate the binding and approval, supply
a fixed sandboxed worker, establish exclusive ledger ownership, verify the
actual ledger snapshots, and constrain network destinations. The private
interfaces here are dependency seams, not authentication or a public API.
No live adapter, service installation, signing, order or reset is provided.
"""
import time
from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage

REVIEW_HOLD = True
MAX_SECONDS = 12

class SupervisorHold(RuntimeError):
    pass

def _cycle(store, *, binding_id, worker, verify_context,allow_active=False):
    """Run one locked cycle using the supervisor-owned continuity anchor.

    Worker interface: snapshot() returns stable verified SQLite bytes,
    observe() performs exactly one sandboxed read-only cycle, and
    success() sends only to the independently authenticated V2 destination.
    verify_context() must establish authenticated, current authority or raise.
    The lock remains held through delivery; a failed/ambiguous delivery
    is not retried within the invocation. No receipt is accepted externally.
    """
    try:
        verify_context()
        current = store.load()
        # The protected store is the sequence authority, not the worker.
        sequence = current.sequence
        started = time.monotonic()
        pending = cp.prepare_cycle(current, binding_id=binding_id,
            expected_sequence=sequence, snapshot=worker.snapshot(),allow_active=allow_active)
        store.advance(current, pending)
        receipt = worker.observe()
        ready = cp.complete_cycle(pending, binding_id=binding_id,
            expected_sequence=sequence, snapshot=worker.snapshot(), receipt=receipt,allow_active=allow_active)
        if not 0 <= time.monotonic()-started <= MAX_SECONDS:
            raise SupervisorHold("HOLD: stale monitoring cycle")
        verify_context()
        store.advance(pending, ready)
        if store.load() != ready:
            raise SupervisorHold("HOLD: checkpoint not committed")
        verify_context()
        if not 0 <= time.monotonic()-started <= MAX_SECONDS:
            raise SupervisorHold("HOLD: stale monitoring delivery")
        # No delivery capability is exercised for a protected open position.
        # Only the distinct, durable READY phase can produce a flat heartbeat.
        if ready.phase=="READY":
            worker.success()
        elif ready.phase!="WATCHING":
            raise SupervisorHold("HOLD: invalid completed monitoring phase")
        return ready.sequence
    except Exception:
        # Worker errors can contain private details. No exception is logged.
        raise SupervisorHold("HOLD: monitoring completion or delivery unverified") from None

def _candidate(*, binding_id, worker, verify_context):
    """Held root-side orchestration; no production worker is wired."""
    if REVIEW_HOLD is not False:
        raise SupervisorHold("HOLD: supervisor not commissioned")
    with storage._root_store() as store:
        return _cycle(store, binding_id=binding_id, worker=worker,
                      verify_context=verify_context)

def main():
    # Deliberately inert even if an internal hold is altered.
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
