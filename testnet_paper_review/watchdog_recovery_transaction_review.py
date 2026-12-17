"""Draft transaction for operator-reviewed READ_FAILED watchdog recovery.

Not a CLI or deployment approval. The caller must independently authenticate
the operator, bind approval to the exact host/incident and verified backup,
exclude all watchdog/sender processes, and collect fresh public observations.
This module has no signing, exchange, order, notification or service authority.
Never use to clear a trading journal. Only the watchdog latch may change.
"""
from dataclasses import dataclass
import hashlib
import re
import sqlite3

from testnet_paper_review.offline_watchdog_recovery_review import (
    RecoveryHold, review_recovery, MAX_AGE_SECONDS,
)
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger

@dataclass(frozen=True)
class OperatorApproval:
    approval_id: str
    backup_sha256: str
    approved_at_s: int
    action: str
    incident_revision: int

ACTION = "ARCHIVE_READ_FAILED_RESTORE_READ_ONLY_WATCHDOG"
MAX_BACKUP_BYTES = 4 * 1024 * 1024

def _snapshot(db):
    if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise RecoveryHold("HOLD: database integrity check failed")
    tables = set(db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall())
    required = {("watchdog",),("watchdog_events",)}
    if tables not in (required, required | {("recovery_history",)}):
        raise RecoveryHold("HOLD: legacy or unexpected database schema")
    state = db.execute("SELECT id,pending,incident FROM watchdog").fetchall()
    history = None
    if ("recovery_history",) in tables:
        history = db.execute(
            "SELECT approval_id,incident,backup_sha256,approved_at_s,"
            "first_sample_s,second_sample_s,recovered_at_s,incident_revision "
            "FROM recovery_history ORDER BY approval_id").fetchall()
    events = db.execute("SELECT revision,event FROM watchdog_events ORDER BY revision").fetchall()
    if (not events or events[0] != (1,"INITIALIZED") or
            any(revision != i or type(event) is not str for i,(revision,event)
                in enumerate(events,1))):
        raise RecoveryHold("HOLD: invalid watchdog event history")
    return state, history, events

def _eligible_revision(snapshot, revision):
    events = snapshot[2]
    if events[-1][0] != revision:
        raise RecoveryHold("HOLD: approval revision mismatch")
    boundary = max(i for i,(_,event) in enumerate(events)
                   if event in ("INITIALIZED","RECOVERED"))
    active = events[boundary+1:]
    if not active or any(event != "READ_FAILED" for _,event in active):
        raise RecoveryHold("HOLD: additional fault or no recorded read failure")

def archive_read_failure(directory, *, approval, backup_bytes,
                         observe, clock):
    """Draft atomic archive/clear. Caller authentication and host exclusion
    are external prerequisites, not established by this transaction.
    observe returns a freshly collected receipt, not a cached input.
    """
    if (type(approval) is not OperatorApproval
            or approval.action != ACTION
            or type(approval.approval_id) is not str
            or not re.fullmatch(r"[a-f0-9]{32}", approval.approval_id)
            or type(approval.approved_at_s) is not int
            or type(approval.incident_revision) is not int
            or approval.incident_revision < 2
            or type(backup_bytes) is not bytes
            or not 0 < len(backup_bytes) <= MAX_BACKUP_BYTES
            or hashlib.sha256(backup_bytes).hexdigest() != approval.backup_sha256):
        raise RecoveryHold("HOLD: invalid approval or backup binding")
    # Deserialize only the backup in memory; no writes to the original backup.
    backup = sqlite3.connect(":memory:")
    try:
        backup.deserialize(backup_bytes)
        backup.execute("PRAGMA query_only=ON")
        previous = _snapshot(backup)
        _eligible_revision(previous, approval.incident_revision)
    finally:
        backup.close()
    with WatchdogLedger(directory) as ledger:
        db = ledger.db
        db.execute("BEGIN IMMEDIATE")
        try:
            if ledger.view() != (0,"READ_FAILED") or _snapshot(db) != previous:
                raise RecoveryHold("HOLD: live incident differs from backup")
            _eligible_revision(previous, approval.incident_revision)
            started = clock()
            if (type(started) is not int or
                    not 0 <= started-approval.approved_at_s <= MAX_AGE_SECONDS):
                raise RecoveryHold("HOLD: approval not fresh")
            first = observe()
            first_at = clock()
            second = observe()
            second_at = clock()
            now = clock()
            proposal = review_recovery(
                ledger_view=ledger.view(), backup_sha256=approval.backup_sha256,
                first_receipt=first,second_receipt=second,
                first_sample_s=first_at,second_sample_s=second_at,now_s=now)
            if not (started <= first_at and
                    0 <= now-approval.approved_at_s <= MAX_AGE_SECONDS):
                raise RecoveryHold("HOLD: approval expired or clock reversed")
            db.execute("CREATE TABLE IF NOT EXISTS recovery_history ("
                       "approval_id TEXT PRIMARY KEY NOT NULL, "
                       "incident TEXT NOT NULL, backup_sha256 TEXT NOT NULL, "
                       "approved_at_s INTEGER NOT NULL, first_sample_s INTEGER NOT NULL, "
                       "second_sample_s INTEGER NOT NULL, recovered_at_s INTEGER NOT NULL, "
                       "incident_revision INTEGER NOT NULL)")
            db.execute("INSERT INTO recovery_history VALUES(?,?,?,?,?,?,?,?)",
                       (approval.approval_id,proposal.incident,proposal.backup_sha256,
                        approval.approved_at_s,first_at,second_at,now,approval.incident_revision))
            db.execute("INSERT INTO watchdog_events(revision,event) VALUES(?,?)",
                       (approval.incident_revision+1,"RECOVERED"))
            changed = db.execute("UPDATE watchdog SET incident=NULL "
                                 "WHERE id=1 AND pending=0 AND incident='READ_FAILED'")
            if changed.rowcount != 1 or ledger.view() != (0,None):
                raise RecoveryHold("HOLD: unexpected watchdog transition")
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
    return "WATCHDOG_INCIDENT_ARCHIVED_NO_TRADING_AUTHORITY"
