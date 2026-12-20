"""Offline checkpoint transition review for V2 ledger continuity.

No persistence, network, service activation or authenticated authority.
A trusted independent supervisor must supply the latest durable checkpoint
and sequence, serialize execution, fsync PENDING before a cycle, and fsync
READY before any flat success heartbeat. The separate WATCHING state permits
only repeated verified open-bracket observation, never a success heartbeat.
Never auto-recover either pending checkpoint.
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
PHASES=frozenset(("READY","PENDING","WATCHING","WATCHING_PENDING"))
START_PHASES=frozenset(("READY","WATCHING"))
PENDING_PHASES=frozenset(("PENDING","WATCHING_PENDING"))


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
            or type(checkpoint.phase) is not str or checkpoint.phase not in PHASES
            or checkpoint.phase != phase
            or (checkpoint.phase in ("WATCHING","WATCHING_PENDING") and expected_sequence==0)):
        raise ContinuityHold("HOLD: invalid, stale or interrupted checkpoint")

def initial_checkpoint(binding_record, *, deployment, snapshot):
    try:
        validate_initial_binding(binding_record, deployment=deployment,
                                 ledger_bytes=snapshot)
    except LedgerBindingHold:
        raise ContinuityHold("HOLD: genesis binding invalid") from None
    return Checkpoint(_binding_id(binding_record), 0, "READY", _digest(snapshot))

def pending_phase(state,*,allow_active=False):
    """Only the fixed active-monitoring candidate may proceed from WATCHING."""
    if type(state) is not Checkpoint or type(allow_active) is not bool:
        raise ContinuityHold("HOLD: invalid monitoring mode")
    if state.phase=="READY":
        return "PENDING"
    if state.phase=="WATCHING" and allow_active is True:
        return "WATCHING_PENDING"
    raise ContinuityHold("HOLD: previous monitoring cycle interrupted or unreleased")


def prepare_cycle(checkpoint, *, binding_id, expected_sequence, snapshot,allow_active=False):
    """Persist the appropriate durable pending phase before observation."""
    target=pending_phase(checkpoint,allow_active=allow_active)
    _verify(checkpoint, binding_id=binding_id,
            expected_sequence=expected_sequence, phase=checkpoint.phase)
    if (expected_sequence == MAX_SEQUENCE or
            not hmac.compare_digest(checkpoint.ledger_sha256, _digest(snapshot))):
        raise ContinuityHold("HOLD: ledger changed or sequence exhausted")
    return replace(checkpoint, phase=target)


def complete_cycle(checkpoint, *, binding_id, expected_sequence, snapshot, receipt,allow_active=False):
    """Commit a clean flat or explicitly verified bracket continuation.

    WATCHING retains a distinct durable phase, so the existing flat-only
    heartbeat cannot be sent. WATCHING_PENDING never returns to READY:
    unexpected flatness, unknown exit outcome and any fault require review.
    Neither pending state has a reset or automatic recovery transition.
    """
    if (type(checkpoint) is not Checkpoint or type(allow_active) is not bool
            or type(checkpoint.phase) is not str or checkpoint.phase not in PENDING_PHASES
            or (checkpoint.phase=="WATCHING_PENDING" and allow_active is not True)):
        raise ContinuityHold("HOLD: no matching monitoring mode and pending state")
    _verify(checkpoint, binding_id=binding_id,
            expected_sequence=expected_sequence, phase=checkpoint.phase)
    if (expected_sequence == MAX_SEQUENCE or type(receipt) is not CycleReceipt
            or receipt.incident is not None
            or receipt.may_trade is not False or receipt.may_close is not False):
        raise ContinuityHold("HOLD: no clean completed cycle")
    if (checkpoint.phase=="PENDING" and receipt.outcome=="FLAT"
            and receipt.needs_operator is False):
        target="READY"
    elif (allow_active is True and receipt.outcome=="BRACKET_OBSERVED"
            and receipt.needs_operator is True):
        target="WATCHING"
    else:
        raise ContinuityHold("HOLD: missing protection, uncertain exit or unexpected flatness")
    return Checkpoint(binding_id, expected_sequence + 1, target, _digest(snapshot))
