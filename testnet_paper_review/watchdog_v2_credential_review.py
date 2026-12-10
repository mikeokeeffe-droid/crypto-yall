"""Held V2 credential validation. No monitor, transport or release action.

The fixed credential mount is defense in depth, not proof of independently
reviewed deployment. The unit is still inert. A root-controlled supervisor
must authenticate the approval and independently measure deployment and
backup identities; this candidate compares records, not actual code bytes.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import time
from testnet_paper_review import watchdog_v2_commissioning_review as approval
from testnet_paper_review import watchdog_v2_heartbeat_review as heartbeat

CREDENTIALS = Path("/run/credentials/testnet-readonly-watchdog-v2.service")
KEY = Path("/home/testadmin/crypto-yall-testnet-state/testnet-agent.key")
LEGACY_URL = Path("/etc/testnet-watchdog-heartbeat.url")
REVIEW_HOLD = True

class CredentialHold(RuntimeError):
    pass

def _read(name, maximum):
    fd=os.open(CREDENTIALS/name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    with os.fdopen(fd,"rb") as stream:
        info=os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid not in (0,os.getuid())
                or stat.S_IMODE(info.st_mode)&0o377 or not 0<info.st_size<=maximum):
            raise CredentialHold("HOLD: unsafe credential")
        data=stream.read(maximum+1)
        if len(data)!=info.st_size or len(data)>maximum:
            raise CredentialHold("HOLD: invalid credential length")
        return data

def _json(raw):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:
                raise CredentialHold("HOLD: duplicate credential field")
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique)

def _review_context():
    if (os.getuid()==0 or os.environ.get("CREDENTIALS_DIRECTORY")!=str(CREDENTIALS)
            or CREDENTIALS.is_symlink()
            or not os.statvfs(CREDENTIALS).f_flag&os.ST_RDONLY
            or os.access(KEY,os.R_OK) or os.access(LEGACY_URL,os.R_OK)):
        raise CredentialHold("HOLD: unverified credential context")

def _candidate_review():
    if REVIEW_HOLD is not False:
        raise CredentialHold("HOLD: credential review not released")
    try:
        _review_context()
        expected=_json(_read("deployment.json",4096))
        if type(expected) is not dict or set(expected)!={"reviewed_commit",
                "manifest_sha256","legacy_backup_sha256"}:
            raise CredentialHold("HOLD: invalid deployment identity")
        url=_read("v2-url",256).decode("ascii").strip()
        digest=_read("legacy-digest",128).decode("ascii").strip()
        heartbeat._destination(url,digest)
        record=_json(_read("approval.json",16384))
        return approval.validate_record(record,**expected,
                legacy_destination_sha256=digest,
                v2_destination_sha256=hashlib.sha256(url.encode("ascii")).hexdigest(),
                now=int(time.time()))
    except Exception:
        raise CredentialHold("HOLD: V2 commissioning credentials not verified") from None

def main():
    return 2

if __name__=="__main__":
    raise SystemExit(main())
