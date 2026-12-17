"""Offline first-start ledger provenance check, not runtime authorization.

A trusted supervisor must authenticate the root-controlled binding and
measure deployment/backup identities independently. This checks the exact
initial database bytes; it is not a continuity proof after writes.
"""
from dataclasses import dataclass
import hashlib
import hmac
import re

MAX_INITIAL_BYTES = 16 * 1024 * 1024
SCOPE = "TESTNET_MONITORING_ONLY"
FIELDS = {"scope", "reviewed_commit", "manifest_sha256",
          "legacy_backup_sha256", "initial_ledger_sha256"}

class LedgerBindingHold(ValueError):
    pass

@dataclass(frozen=True)
class InitialLedgerReview:
    matches_binding: bool = True
    authenticated: bool = False
    may_monitor: bool = False
    may_send_heartbeat: bool = False
    may_trade: bool = False
    may_close: bool = False
    legacy_incident_unresolved: bool = True

def validate_initial_binding(record, *, deployment, ledger_bytes):
    """Validate a snapshot against independently supplied expected identities.

    Pure check only: no file access, ledger creation, network or approval.
    Caller must provide the exact stable snapshot and separately establish
    that it is a freshly initialized V2 ledger under exclusive ownership.
    """
    if (type(record) is not dict or set(record) != FIELDS
            or record["scope"] != SCOPE
            or type(deployment) is not dict
            or set(deployment) != FIELDS - {"scope", "initial_ledger_sha256"}
            or type(ledger_bytes) is not bytes
            or not 0 < len(ledger_bytes) <= MAX_INITIAL_BYTES):
        raise LedgerBindingHold("HOLD: invalid initial ledger binding")
    expected = dict(deployment)
    expected["initial_ledger_sha256"] = hashlib.sha256(ledger_bytes).hexdigest()
    for key, value in expected.items():
        size = 40 if key == "reviewed_commit" else 64
        actual = record[key]
        if (type(value) is not str or type(actual) is not str
                or re.fullmatch("[0-9a-f]{%d}" % size, value) is None
                or re.fullmatch("[0-9a-f]{%d}" % size, actual) is None
                or not hmac.compare_digest(value, actual)):
            raise LedgerBindingHold("HOLD: initial ledger identity mismatch")
    return InitialLedgerReview()
