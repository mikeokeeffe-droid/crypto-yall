"""Offline validation of a proposed monitoring-only commissioning record.

A record is not an authenticated approval merely because its fields pass.
A reviewed root-controlled supervisor must establish its provenance, verify
the actual deployed manifest and credential identity, and enforce isolation.
No service startup, observation, heartbeat, or trading authorization here.
"""
from dataclasses import dataclass
import hmac
import re

SCOPE = "TESTNET_MONITORING_ONLY"
MAX_APPROVAL_AGE_SECONDS = 900
REQUIRED_EVIDENCE = (
    "independent_review", "root_owned_deployment", "dependency_integrity",
    "exclusive_execution", "sender_locks", "read_only_journals",
    "signer_isolation", "legacy_state_preservation", "legacy_alarm_preservation",
    "v2_ledger_provenance", "restricted_testnet_egress", "distinct_heartbeat",
    "fresh_flat_no_attempt", "manual_flat_confirmation", "failure_alert_delivery",
)
FORBIDDEN_AUTHORITY = ("trade","close","clear_legacy_incident","mainnet")
FIELDS = frozenset(("scope","reviewed_commit","manifest_sha256","legacy_backup_sha256",
                    "legacy_destination_sha256","v2_destination_sha256",
                    "operator_reference","issued_at","expires_at","evidence","authority"))
class CommissioningHold(ValueError):
    pass

@dataclass(frozen=True)
class CommissioningReview:
    structurally_valid: bool = True
    legacy_incident_unresolved: bool = True
    authenticated: bool = False
    may_monitor: bool = False
    may_send_heartbeat: bool = False
    may_trade: bool = False
    may_close: bool = False

def _hex(value, length):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{"+str(length)+r"}",value) is not None

def _reference(value):
    return type(value) is str and 1 <= len(value) <= 256 and value.strip()==value and value.isprintable()

def validate_record(record, *, reviewed_commit, manifest_sha256,
                    legacy_backup_sha256, legacy_destination_sha256,
                    v2_destination_sha256, now):
    """Check proposed inputs only; expected values need independent authentication."""
    if type(record) is not dict or set(record)!=FIELDS or record["scope"]!=SCOPE:
        raise CommissioningHold("HOLD: invalid approval schema or scope")
    identities={"reviewed_commit":(reviewed_commit,40),
                "manifest_sha256":(manifest_sha256,64),
                "legacy_backup_sha256":(legacy_backup_sha256,64),
                "legacy_destination_sha256":(legacy_destination_sha256,64),
                "v2_destination_sha256":(v2_destination_sha256,64)}
    for field,(expected,length) in identities.items():
        actual=record[field]
        if not _hex(actual,length) or not _hex(expected,length) or not hmac.compare_digest(actual,expected):
            raise CommissioningHold("HOLD: approval identity mismatch")
    if hmac.compare_digest(legacy_destination_sha256,v2_destination_sha256):
        raise CommissioningHold("HOLD: legacy heartbeat destination")
    issued,expires=record["issued_at"],record["expires_at"]
    if (any(type(x) is not int for x in (now,issued,expires))
            or not 0 <= issued <= now < expires
            or not 0 < expires-issued <= MAX_APPROVAL_AGE_SECONDS):
        raise CommissioningHold("HOLD: stale or invalid commissioning window")
    if not _reference(record["operator_reference"]):
        raise CommissioningHold("HOLD: missing operator reference")
    evidence=record["evidence"]
    if (type(evidence) is not dict or set(evidence)!=set(REQUIRED_EVIDENCE)
            or not all(_reference(x) for x in evidence.values())):
        raise CommissioningHold("HOLD: incomplete evidence references")
    authority=record["authority"]
    if (type(authority) is not dict
            or set(authority)!=set(FORBIDDEN_AUTHORITY)
            or any(authority[x] is not False for x in FORBIDDEN_AUTHORITY)):
        raise CommissioningHold("HOLD: forbidden or ambiguous authority")
    return CommissioningReview()
