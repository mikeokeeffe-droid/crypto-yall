"""Review-only host adapter for the read-only watchdog recovery transaction.

Trust boundary: an independently reviewed, root-controlled systemd service
must supply approval and a verified backup via LoadCredential. A Python
dataclass is not authentication. Never invoke directly on the host. This
adapter is deliberately not installed, enabled, or called by a timer.
"""
import argparse
import json
import os
from pathlib import Path
import stat
import sys
import time

from testnet_paper_review.testnet_durable_watchdog_cycle import STATE_DIRECTORY
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
from testnet_paper_review.watchdog_recovery_transaction_review import (
    OperatorApproval, archive_read_failure, MAX_BACKUP_BYTES,
)

EXPECTED_UNIT = "testnet-watchdog-operator-recovery.service"
CREDENTIALS = Path("/run/credentials") / EXPECTED_UNIT
KEY = Path("/home/testadmin/crypto-yall-testnet-state/testnet-agent.key")
REVIEW_HOLD = True

def _read_credential(name, maximum):
    path = CREDENTIALS / name
    # Fixed name, no symlink, bounded read. The surrounding root-owned unit
    # and credential mount, not the contents of the file, establish trust.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError("invalid credential")
        data = stream.read(maximum+1)
        if len(data) != info.st_size or len(data) > maximum:
            raise ValueError("invalid credential length")
        return data

def _approval(raw):
    def no_duplicates(pairs):
        result = {}
        for key,value in pairs:
            if key in result:
                raise ValueError("duplicate approval field")
            result[key] = value
        return result
    doc = json.loads(raw,object_pairs_hook=no_duplicates)
    if type(doc) is not dict or set(doc) != {
            "approval_id","backup_sha256","approved_at_s","action","incident_revision"}:
        raise ValueError("invalid approval fields")
    return OperatorApproval(**doc)

def main(argv=None):
    parser = argparse.ArgumentParser(description="Review-only watchdog recovery")
    parser.add_argument("--operator-recovery", action="store_true")
    args = parser.parse_args(argv)
    if not args.operator_recovery or REVIEW_HOLD:
        print("HOLD: watchdog operator recovery not released")
        return 2
    try:
        # Fixed systemd credential mount. This is a defense-in-depth check,
        # not proof that the administrator has verified exclusivity.
        if (os.getuid() == 0 or os.environ.get("CREDENTIALS_DIRECTORY") != str(CREDENTIALS)
                or os.access(KEY,os.R_OK)):
            raise ValueError("invalid execution context")
        approval = _approval(_read_credential("approval.json",4096))
        backup = _read_credential("incident.sqlite3",MAX_BACKUP_BYTES)
        count = 0
        def observe():
            nonlocal count
            if count:
                time.sleep(1.05)  # Distinct integer-second observations.
            count += 1
            return inspect_one_shot_exposure()
        result = archive_read_failure(STATE_DIRECTORY,approval=approval,
            backup_bytes=backup,observe=observe,clock=lambda:int(time.time()))
    except Exception:
        print("HOLD: operator recovery failed; preserve incident evidence",
              file=sys.stderr)
        return 2
    print(result)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
