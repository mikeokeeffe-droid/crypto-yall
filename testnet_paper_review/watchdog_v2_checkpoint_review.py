"""Offline checkpoint transition review for V2 ledger continuity.

No persistence, network, service activation or authenticated authority.
A trusted independent supervisor must supply the latest durable checkpoint
and sequence, serialize execution, fsync PENDING before a cycle, and fsync
READY before any success heartbeat. Never auto-recover a PENDING checkpoint.
A snapshot hash alone cannot distinguish byte-identical copies.
"""
from dataclasses import dataclass, replace
import hashlib
import hmac
import re
from testnet_paper_review.watchdog_v2_ledger_binding_review import (
    validate_initial_binding, MAX_INITIAL_BYTES, LedgerBindingHold,
)
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt

MAX_SEQUENCE = 2**63 - 1

class ContinuityHold(ValueError):
    pass

@dataclass(frozen=True)
class Checkpoint:
    binding_id: str
    sequence: int
    phase: str
    ledger_sha256: str

def _hex(value):
    return type(value) is str and re.fullmatch("[0-9a-f]{64}", value) is not None

def _digest(snapshot):
    if type(snapshot) is not bytes or not 0 < len(snapshot) <= MAX_INITIAL_BYTES:
        raise ContinuityHold("HOLD: invalid snapshot")
    return hashlib.sha256(snapshot).hexdigest()

def _binding_id(binding_record):
    # The original binding has already been structurally validated at genesis.
    # This digest is only an identifier, not a signature.
    import json
    if type(binding_record) is not dict:
        raise ContinuityHold("HOLD: invalid binding")
    try:
        return hashlib.sha256(json.dumps(binding_record, sort_keys=True,
            separators=(",", ":"), allow_nan=False).encode("ascii")).hexdigest()
    except (TypeError, ValueError, UnicodeError):
        raise ContinuityHold("HOLD: invalid binding") from None

def _verify(checkpoint, *, binding_id, expected_sequence, phase):
    if (type(checkpoint) is not Checkpoint or not _hex(binding_id)
            or not _hex(checkpoint.binding_id) or not _hex(checkpoint.ledger_sha256)
            or not hmac.compare_digest(checkpoint.binding_id, binding_id)
            or type(expected_sequence) is not int
            or type(checkpoint.sequence) is not int
            or not 0 <= expected_sequence <= MAX_SEQUENCE
            or checkpoint.sequence != expected_sequence
            or checkpoint.phase != phase):
        raise ContinuityHold("HOLD: invalid, stale or interrupted checkpoint")

def initial_checkpoint(binding_record, *, deployment, snapshot):
    try:
        validate_initial_binding(binding_record, deployment=deployment,
                                 ledger_bytes=snapshot)
    except LedgerBindingHold:
        raise ContinuityHold("HOLD: genesis binding invalid") from None
    return Checkpoint(_binding_id(binding_record), 0, "READY", _digest(snapshot))

def prepare_cycle(checkpoint, *, binding_id, expected_sequence, snapshot):
    """Pure transition; persist returned PENDING before any observation."""
    _verify(checkpoint, binding_id=binding_id,
            expected_sequence=expected_sequence, phase="READY")
    if (expected_sequence == MAX_SEQUENCE or
            not hmac.compare_digest(checkpoint.ledger_sha256, _digest(snapshot))):
        raise ContinuityHold("HOLD: ledger changed or sequence exhausted")
    return replace(checkpoint, phase="PENDING")

def complete_cycle(checkpoint, *, binding_id, expected_sequence, snapshot, receipt):
    """Pure transition; requires same-invocation receipt, not a replay API.

    Caller must ensure the snapshot reflects the completed cycle under
    exclusive access, and persist READY before sending any heartbeat.
    A failure leaves the durable PENDING state untouched.
    """
    _verify(checkpoint, binding_id=binding_id,
            expected_sequence=expected_sequence, phase="PENDING")
    if (expected_sequence == MAX_SEQUENCE or type(receipt) is not CycleReceipt
            or receipt.outcome != "FLAT" or receipt.incident is not None
            or receipt.needs_operator is not False or receipt.may_trade is not False
            or receipt.may_close is not False):
        raise ContinuityHold("HOLD: no clean completed cycle")
    return Checkpoint(binding_id, expected_sequence + 1, "READY", _digest(snapshot))
