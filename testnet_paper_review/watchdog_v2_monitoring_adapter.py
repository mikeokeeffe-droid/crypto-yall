"""Candidate operational V2 adapter. NOT commissioned or authorized.

The service template remains inert. The hard hold must remain in place
until independent review, provenance binding, authenticated approval,
exclusive process checks and external alert commissioning are complete.
This adapter neither signs nor submits orders, sends heartbeats, clears
incidents, initializes a ledger, or touches the historical watchdog.
"""
import os
import stat
import sqlite3
import sys
from testnet_paper_review.watchdog_v2_continuity_review import STATE_DIRECTORY
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure

COMMISSIONING_HOLD = True

class MonitoringHold(RuntimeError):
    pass

def _verify_existing_ledger():
    """Reject missing or legacy-format ledgers before any observation.

    Full authenticated commissioning provenance remains a separate release
    requirement. A new empty history is not proof of legacy recovery.
    """
    path=STATE_DIRECTORY / "watchdog-incidents.sqlite3"
    try:
        root=STATE_DIRECTORY.lstat()
        info=path.lstat()
        if (not stat.S_ISDIR(root.st_mode) or root.st_uid!=os.getuid()
                or stat.S_IMODE(root.st_mode)!=0o700
                or not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid()
                or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1):
            raise MonitoringHold("HOLD: unsafe V2 ledger or directory")
        db=sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)
        try:
            if db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:
                raise MonitoringHold("HOLD: invalid V2 ledger")
            events=db.execute("SELECT revision,event FROM watchdog_events ORDER BY revision").fetchall()
            if (not events or events[0]!=(1,"INITIALIZED")
                    or any(row[0]!=index for index,row in enumerate(events,1))):
                raise MonitoringHold("HOLD: missing V2 event history")
        finally:
            db.close()
    except (OSError,sqlite3.Error) as exc:
        raise MonitoringHold("HOLD: V2 ledger unavailable or invalid") from exc

def _candidate_cycle():
    """Fixed-path integration; no caller-provided observer or state path."""
    if COMMISSIONING_HOLD:
        raise MonitoringHold("HOLD: V2 commissioning incomplete")
    _verify_existing_ledger()
    return run_cycle(STATE_DIRECTORY,inspect=inspect_one_shot_exposure)

def main(argv=None):
    # This candidate has deliberately no release/approval command-line option.
    # Even altering the internal hold flag does not enable the service CLI.
    print("HOLD: V2 monitoring not commissioned; legacy incident unresolved",
          file=sys.stderr)
    return 2

if __name__=="__main__":
    raise SystemExit(main())
