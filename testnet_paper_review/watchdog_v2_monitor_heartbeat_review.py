"""Held, same-invocation monitoring/heartbeat integration candidate.

No external observation receipt is accepted, persisted or replayed. A future
trusted supervisor must authenticate credentials, provenance and exclusive
execution before this candidate can be released. The separate systemd units
remain inert; this module does not claim cross-service authentication.
"""
import time
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt
from testnet_paper_review import watchdog_v2_monitoring_adapter as monitor
from testnet_paper_review import watchdog_v2_heartbeat_review as heartbeat

INTEGRATION_HOLD = True
MAX_OBSERVATION_SECONDS = 12

class IntegrationHold(RuntimeError):
    pass

def _candidate_observe_and_ping(v2_url, legacy_digest, *, binding_record=None, deployment=None):
    """Observe exactly once, then attempt one success ping only on fresh flat."""
    if (INTEGRATION_HOLD is not False or monitor.COMMISSIONING_HOLD is not False
            or heartbeat.HEARTBEAT_HOLD is not False):
        raise IntegrationHold("HOLD: V2 integration not commissioned")
    try:
        # Validate the distinct destination before observing; never log it.
        heartbeat._destination(v2_url, legacy_digest)
        if type(binding_record) is not dict or type(deployment) is not dict:
            raise IntegrationHold("HOLD: missing initial ledger binding inputs")
        started=time.monotonic()
        result=monitor._candidate_cycle(binding_record=binding_record, deployment=deployment)
        ended=time.monotonic()
        if (type(result) is not CycleReceipt or result.outcome!="FLAT"
                or result.incident is not None or result.needs_operator is not False
                or result.may_trade is not False or result.may_close is not False
                or not 0<=ended-started<=MAX_OBSERVATION_SECONDS):
            raise IntegrationHold("HOLD: no fresh verified flat observation")
        heartbeat._candidate_send(v2_url,legacy_digest)
    except Exception:
        raise IntegrationHold("HOLD: verified V2 observation and delivery not established") from None
    # This is delivery evidence only; it never resolves the historical incident
    # and does not authorize trading or future sends.
    return "V2_MONITORING_ONLY_HEARTBEAT_ACCEPTED_LEGACY_UNRESOLVED"

def main():
    return 2

if __name__=="__main__":
    raise SystemExit(main())
