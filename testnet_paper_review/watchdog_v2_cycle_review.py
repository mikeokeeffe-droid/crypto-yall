"""V2 cycle integration for offline fixtures only.

Reuses the existing exposure receipt classifier and durable incident ledger.
No production state path, live observer, network, heartbeat, or release action
is exposed. A future commissioned adapter must authenticate provenance,
exclusive ownership and the live observer independently.
"""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger
from testnet_paper_review.watchdog_v2_continuity_review import REVIEW_HOLD

@dataclass(frozen=True)
class V2FixtureResult:
    observations: tuple
    final_incident: str | None
    events: tuple
    legacy_incident_unresolved: bool = True
    monitoring_authorized: bool = False
    may_send_heartbeat: bool = False
    may_trade: bool = False
    may_close: bool = False

def rehearse_cycles(receipts):
    """Run synthetic receipts through a fresh, private disposable ledger.

    No caller-controlled directory, observer callback or clock is accepted.
    The existing live observer default is never used.
    """
    if REVIEW_HOLD is not True:
        raise RuntimeError("HOLD: offline fixture boundary changed")
    if type(receipts) not in (tuple,list) or not 1 <= len(receipts) <= 100:
        raise ValueError("HOLD: supply a bounded set of synthetic receipts")
    from testnet_paper_review.testnet_readonly_emergency_watch import ExposureWatchResult
    if any(item is not None and type(item) is not ExposureWatchResult for item in receipts):
        raise ValueError("HOLD: unexpected fixture type")
    with TemporaryDirectory(prefix="watchdog-v2-offline-") as tmp:
        directory=Path(tmp)
        with WatchdogLedger(directory,initialize=True):
            pass
        results=tuple(run_cycle(directory,inspect=lambda item=item:item,
                                clock=lambda:0) for item in receipts)
        with WatchdogLedger(directory) as ledger:
            pending,incident=ledger.view()
            if pending:
                raise RuntimeError("HOLD: fixture cycle incomplete")
            events=tuple(ledger.db.execute(
                "SELECT revision,event FROM watchdog_events ORDER BY revision").fetchall())
        return V2FixtureResult(results,incident,events)
