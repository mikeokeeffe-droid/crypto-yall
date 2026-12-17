"""Offline review of a separate monitoring continuity service.

The historical incident remains unresolved. This module has no operational
entrypoint, transport, recovery action, or notification credentials.
A separate release must authenticate provenance and commissioning approval.
"""
import argparse
from dataclasses import dataclass
from pathlib import Path
import sys

STATE_DIRECTORY = Path("/home/testadmin/crypto-yall-watchdog-v2-state")
LEGACY_DIRECTORY = Path("/home/testadmin/crypto-yall-watchdog-state")
REVIEW_HOLD = True

@dataclass(frozen=True)
class ContinuityReview:
    state_directory: str
    legacy_incident_unresolved: bool = True
    monitoring_authorized: bool = False
    may_trade: bool = False
    may_close: bool = False
    may_clear_incident: bool = False
    may_send_heartbeat: bool = False

def review_configuration(directory=STATE_DIRECTORY):
    """Pure configuration review; no filesystem access or network."""
    if type(directory) is not type(STATE_DIRECTORY) or directory != STATE_DIRECTORY:
        raise ValueError("HOLD: unexpected monitoring state directory")
    return ContinuityReview(str(directory))

def main(argv=None):
    parser = argparse.ArgumentParser(description="Held watchdog V2 continuity review")
    parser.add_argument("--offline-review",action="store_true")
    args = parser.parse_args(argv)
    if args.offline_review and REVIEW_HOLD:
        review_configuration()
    # Deliberately no success/heartbeat code, even if a flag is edited.
    print("HOLD: monitoring continuity not commissioned; legacy incident unresolved",
          file=sys.stderr)
    return 2

if __name__ == "__main__":
    raise SystemExit(main())
