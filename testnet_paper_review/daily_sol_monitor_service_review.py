"""Independent Daily virtual-Testnet monitor and failure-heartbeat candidate.

Reads a NEW lifecycle journal without mutating it. Own SQLite incident latch
and freshness receipt; no signer/key, /exchange, cancellation, retry or
legacy incident mutation. The actual monitor service requires a distinct
root-provisioned Check and an explicit, reviewed deployment; no auto-init.
"""
from dataclasses import asdict, dataclass
import argparse
import hashlib
import fcntl
import hmac
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import time

from testnet_paper_review import daily_sol_lifecycle_review as lifecycle
from testnet_paper_review import daily_sol_close_evidence_review as close
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review.testnet_daily_readonly_preflight import fetch_public_info

ROOT=Path("/var/lib/crypto-yall-daily-execution")
JOURNAL=ROOT/lifecycle.STATE_NAME
MONITOR=Path("/var/lib/crypto-yall-daily-execution-monitor")
CHECK_HOST="hc-ping.com"
CHECK_PATTERN=re.compile(r"https://hc-ping\.com/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")
SHA=re.compile(r"[a-f0-9]{64}")
SAFE=frozenset(("FLAT_VERIFIED","PROTECTED_BRACKET_OBSERVED","TERMINAL_VERIFIED"))
FAULT=frozenset(("UNKNOWN_ACK","MISSING_PROTECTION_OR_FOREIGN_EXPOSURE","READ_FAILED","JOURNAL_INVALID",
                 "HALTED","INTERRUPTED_MONITOR","STALE_MONITOR","ALERT_FAILED"))
TRANSIENT="BUSY_OR_IN_FLIGHT"
MAX_CYCLE_S=35
MAX_TRANSITION_S=75
MAX_ADMISSION_AGE_S=45
SCOPE="DAILY_SOL_VIRTUAL_MONITOR_ONLY"
REVIEW_HOLD=True


class MonitorHold(RuntimeError):
    pass


@dataclass(frozen=True)
class Observation:
    outcome:str
    journal_head:str|None
    journal_state:str|None


@dataclass(frozen=True)
class MonitorReceipt:
    outcome:str
    incident:str|None
    observed_at_s:int
    journal_head:str|None
    journal_state:str|None
    status:str="MONITOR_ONLY_HOLD"
    may_trade:bool=False
    may_close:bool=False


def _head(journal):
    value=journal._events[-1]["sha256"]
    if type(value) is not str or SHA.fullmatch(value) is None:
        raise MonitorHold("HOLD: invalid journal head")
    return value


def _clock(clock):
    out=int(clock())
    if out<=0:raise MonitorHold("HOLD: invalid monitor clock")
    return out


def _flat_twice(*,fetch=fetch_public_info,budget=automatic._bounded):
    def snap():
        return tuple(fetch(k) for k in ("clearinghouseState","openOrders","frontendOpenOrders"))
    with budget(automatic.READ_BUDGET):
        exits._flat(snap());exits._flat(snap())
    return True


def observe_journal(path,*,journal_factory=lifecycle.ReviewJournal,flat=_flat_twice,
                    owned=lifecycle.observe_owned,terminal=close.collect_terminal):
    """Observe independent public account facts while holding read lock.

    No call to journal append/claim/halt. A lock conflict/pending submission
    is explicitly nonhealthy; monitor-cycle ledger bounds its grace period.
    """
    try:
        # Distinguish only the nonblocking journal lock from invalid storage.
        j=journal_factory(path)
    except BlockingIOError:
        return Observation(TRANSIENT,None,None)
    except Exception:
        return Observation("JOURNAL_INVALID",None,None)
    with j:
        head=_head(j);state=j.state
        if state=="HALTED":
            return Observation("HALTED",head,state)
        if state in ("ENTRY_CLAIMED","MODEL_WIRE_CLAIMED"):
            # Unknown transport while the bounded attempt is in flight.
            # No success heartbeat; a stuck claim latches in the monitor.
            return Observation(TRANSIENT,head,state)
        if state=="IDLE":
            try:
                if flat() is not True:raise MonitorHold("HOLD: flatness not established")
                return Observation("FLAT_VERIFIED",head,state)
            except Exception:
                return Observation("MISSING_PROTECTION_OR_FOREIGN_EXPOSURE",head,state)
        if state in ("WATCHING","EXIT_CLAIMED","MODEL_CLOSE_ACK_OBSERVED"):
            try:
                if state=="MODEL_CLOSE_ACK_OBSERVED":
                    proof,_=terminal(j.attempt,j.response,intent=j.close_intent,
                        action=j.close_action,close_response=j.close_response)
                    lifecycle.ReviewJournal._check_terminal(proof,j.attempt,model_exit=True)
                    return Observation("TERMINAL_VERIFIED",head,state)
                exposure=owned(j.attempt,j.response)
                if exposure=="PROTECTED_BRACKET_OBSERVED":
                    return Observation(exposure,head,state)
                if exposure=="FLAT_RECONCILE":
                    proof,_=terminal(j.attempt,j.response)
                    lifecycle.ReviewJournal._check_terminal(proof,j.attempt)
                    return Observation("TERMINAL_VERIFIED",head,state)
                raise MonitorHold("HOLD: unverified exposure")
            except Exception:
                return Observation("MISSING_PROTECTION_OR_FOREIGN_EXPOSURE",head,state)
        return Observation("JOURNAL_INVALID",head,state)


class MonitorLedger:
    """Distinct private durable monitor row and immutable fault history.

    Explicit initialization only, no silent recreation or incident clearing.
    Does not authenticate against privileged replacement/rollback; deployment
    must bind identity independently before a real sender can trust it.
    """
    def __init__(self,path,*,initialize=False):
        root=Path(path)
        if root.name!=MONITOR.name or type(initialize) is not bool:
            raise MonitorHold("HOLD: wrong new monitor state")
        st=root.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700:
            raise MonitorHold("HOLD: monitor state not private")
        self.path=root/"monitor.sqlite3"
        if initialize:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
        st=self.path.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid()
                or stat.S_IMODE(st.st_mode)!=0o600 or st.st_nlink!=1):
            raise MonitorHold("HOLD: unsafe monitor database")
        self.lockfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fcntl.flock(self.lockfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.db=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=3)
        except BaseException:
            os.close(self.lockfd);raise
        try:
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA journal_mode=DELETE")
            if initialize:
                self.db.executescript("BEGIN IMMEDIATE;"
                    "CREATE TABLE current(id INTEGER PRIMARY KEY CHECK(id=1),pending INTEGER NOT NULL,"
                    "incident TEXT,outcome TEXT,last_good INTEGER,head TEXT,journal_state TEXT,"
                    "transition_since INTEGER,observed INTEGER);"
                    "INSERT INTO current VALUES(1,0,NULL,NULL,NULL,NULL,NULL,NULL,NULL);"
                    "CREATE TABLE faults(seq INTEGER PRIMARY KEY,when_s INTEGER NOT NULL,reason TEXT NOT NULL);"
                    "COMMIT;")
                fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try:os.fsync(fd)
                finally:os.close(fd)
            if self.db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise MonitorHold("HOLD: monitor database corrupt")
            self.view()
        except BaseException:
            self.db.close();os.close(self.lockfd);raise

    def __enter__(self):return self
    def __exit__(self,*_):self.db.close();os.close(self.lockfd)

    def view(self):
        rows=self.db.execute("SELECT pending,incident,outcome,last_good,head,journal_state,transition_since,observed FROM current WHERE id=1").fetchall()
        if len(rows)!=1:raise MonitorHold("HOLD: missing monitor state")
        p,incident,outcome,good,head,state,since,observed=rows[0]
        if (type(p) is not int or p not in (0,1)
                or incident is not None and incident not in FAULT
                or outcome is not None and outcome not in SAFE|FAULT|{TRANSIENT}
                or any(x is not None and (type(x) is not int or x<=0) for x in (good,since,observed))
                or head is not None and (type(head) is not str or SHA.fullmatch(head) is None)):
            raise MonitorHold("HOLD: invalid monitor row")
        return p,incident,outcome,good,head,state,since,observed

    def _fault(self,reason,now,incident):
        if reason not in FAULT:raise MonitorHold("HOLD: invalid incident")
        if incident is None:
            self.db.execute("INSERT INTO faults(when_s,reason) VALUES(?,?)",(now,reason))
        return incident or reason

    def begin(self,now):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            pending,incident,*_=self.view()
            if pending:incident=self._fault("INTERRUPTED_MONITOR",now,incident)
            self.db.execute("UPDATE current SET pending=1,incident=? WHERE id=1",(incident,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK");raise

    def finish(self,observation,now):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            pending,incident,old_outcome,good,old_head,old_state,since,observed=self.view()
            if not pending or observed is not None and now<observed:
                incident=self._fault("INTERRUPTED_MONITOR",now,incident)
            outcome=observation.outcome
            if outcome in SAFE:
                if type(observation.journal_head) is not str or not SHA.fullmatch(observation.journal_head):
                    outcome="JOURNAL_INVALID"
                elif outcome=="FLAT_VERIFIED" and observation.journal_state!="IDLE":
                    outcome="JOURNAL_INVALID"
                elif outcome=="PROTECTED_BRACKET_OBSERVED" and observation.journal_state not in ("WATCHING","EXIT_CLAIMED"):
                    outcome="JOURNAL_INVALID"
                elif outcome=="TERMINAL_VERIFIED" and observation.journal_state not in ("WATCHING","EXIT_CLAIMED","MODEL_CLOSE_ACK_OBSERVED"):
                    outcome="JOURNAL_INVALID"
            if outcome==TRANSIENT:
                since=since or now
                # A pending claim may be normal only after a recent healthy
                # cycle, and never for longer than this bounded grace period.
                if good is None or not 0<=now-good<=MAX_TRANSITION_S or not 0<=now-since<=MAX_TRANSITION_S:
                    outcome="UNKNOWN_ACK"
            elif outcome in SAFE:
                since=None
            else:
                if outcome not in FAULT:outcome="JOURNAL_INVALID"
            if outcome in FAULT:
                incident=self._fault(outcome,now,incident)
            head=observation.journal_head if isinstance(observation.journal_head,str) and SHA.fullmatch(observation.journal_head) else None
            self.db.execute("UPDATE current SET pending=1,incident=?,outcome=?,last_good=?,head=?,journal_state=?,transition_since=?,observed=? WHERE id=1",
                (incident,outcome,good,head,observation.journal_state,since,now))
            self.db.execute("COMMIT")
            return MonitorReceipt(outcome,incident,now,head,observation.journal_state)
        except BaseException:
            self.db.execute("ROLLBACK");raise

    def delivered(self,receipt,result,now):
        """No fresh admission until same-cycle external delivery completed."""
        self.db.execute("BEGIN IMMEDIATE")
        try:
            pending,incident,outcome,good,head,state,since,observed=self.view()
            expected=("FAILURE_REPORTED" if incident is not None else
                      "SUCCESS_REPORTED" if outcome in SAFE else "PENDING_NO_HEARTBEAT")
            if (not pending or type(receipt) is not MonitorReceipt or receipt.incident!=incident
                    or receipt.outcome!=outcome or receipt.observed_at_s!=observed
                    or receipt.journal_head!=head or receipt.journal_state!=state
                    or result!=expected or not 0<=now-observed<=10):
                raise MonitorHold("HOLD: alert delivery not bound to current observation")
            if result=="SUCCESS_REPORTED":good=observed
            self.db.execute("UPDATE current SET pending=0,last_good=? WHERE id=1",(good,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK");raise

    def alert_failed(self,now):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            p,incident,*_=self.view()
            incident=self._fault("ALERT_FAILED",now,incident)
            self.db.execute("UPDATE current SET pending=0,incident=?,outcome='ALERT_FAILED' WHERE id=1",(incident,))
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK");raise

    def admission_review(self,*,now,head,state):
        """Only evidence freshness, NOT order permission."""
        pending,incident,outcome,good,stored_head,stored_state,since,observed=self.view()
        expected={"IDLE":"FLAT_VERIFIED","WATCHING":"PROTECTED_BRACKET_OBSERVED",
                  "EXIT_CLAIMED":"PROTECTED_BRACKET_OBSERVED"}.get(state)
        if (pending or incident is not None or expected is None or outcome!=expected
                or stored_head!=head or stored_state!=state or good is None or good!=observed
                or not 0<=now-good<=MAX_ADMISSION_AGE_S or since is not None):
            raise MonitorHold("HOLD: no fresh matching independent monitor receipt")
        return MonitorReceipt(outcome,None,good,stored_head,stored_state)


def _destination(url,forbidden_digests):
    if (type(url) is not str or not CHECK_PATTERN.fullmatch(url)
            or type(forbidden_digests) not in (tuple,list) or len(forbidden_digests)!=2
            or any(type(x) is not str or not SHA.fullmatch(x) for x in forbidden_digests)
            or len(set(forbidden_digests))!=2):
        raise MonitorHold("HOLD: invalid distinct Healthchecks credential")
    digest=hashlib.sha256(url.encode("ascii")).hexdigest()
    if any(hmac.compare_digest(digest,x) for x in forbidden_digests):
        raise MonitorHold("HOLD: must not ping legacy or existing V2 destination")
    return "/"+CHECK_PATTERN.fullmatch(url).group(1)


def deliver(receipt,*,url,forbidden_digests,connection_factory=None,clock=time.time):
    """One external heartbeat only for a fresh safe receipt; fault -> /fail.

    External Check is configured for Telegram/email by the operator. Never
    reveal the secret URL, account data, raw exceptions or user-controlled text.
    """
    path=_destination(url,forbidden_digests)
    if (type(receipt) is not MonitorReceipt or receipt.may_trade is not False or receipt.may_close is not False
            or not 0<=_clock(clock)-receipt.observed_at_s<=10):
        raise MonitorHold("HOLD: invalid heartbeat receipt")
    if receipt.incident is not None:path+="/fail";body=b"Daily virtual Testnet monitor HOLD"
    elif receipt.outcome in SAFE:body=b"Daily virtual Testnet monitor observed"
    elif receipt.outcome==TRANSIENT:return "PENDING_NO_HEARTBEAT"
    else:raise MonitorHold("HOLD: unverified monitoring result")
    try:
        conn=(connection_factory() if connection_factory else
              http.client.HTTPSConnection(CHECK_HOST,443,timeout=8,context=ssl.create_default_context()))
        try:
            conn.request("POST",path,body=body,headers={"Content-Type":"text/plain","Connection":"close"})
            if conn.getresponse().status!=200:raise MonitorHold("HOLD: external monitor not accepted")
        finally:conn.close()
    except Exception:
        raise MonitorHold("HOLD: external monitor delivery unavailable") from None
    return "FAILURE_REPORTED" if receipt.incident is not None else "SUCCESS_REPORTED"


def run_once(*,journal_path=JOURNAL,monitor_path=MONITOR,observe=observe_journal,
             alert,clock=time.time,mono=time.monotonic):
    """Durably mark pending before public observation; one same-cycle alert."""
    with MonitorLedger(monitor_path) as ledger:
        ledger.begin(_clock(clock));start=mono()
        try:
            observation=observe(journal_path)
            if type(observation) is not Observation:
                observation=Observation("JOURNAL_INVALID",None,None)
            if not 0<=mono()-start<=MAX_CYCLE_S:
                observation=Observation("STALE_MONITOR",None,None)
        except Exception:
            observation=Observation("READ_FAILED",None,None)
        receipt=ledger.finish(observation,_clock(clock))
        try:
            result=alert(receipt)
            ledger.delivered(receipt,result,_clock(clock))
        except Exception:
            ledger.alert_failed(_clock(clock))
            raise MonitorHold("HOLD: external alert delivery failed") from None
        return receipt


def _credential(name):
    """Only systemd's service-specific credential delivery, never argv/env URL."""
    if name not in ("check-url","assignment.json"):
        raise MonitorHold("HOLD: unexpected monitor credential")
    directory=os.environ.get("CREDENTIALS_DIRECTORY")
    if directory!="/run/credentials/testnet-daily-execution-monitor-review.service":
        raise MonitorHold("HOLD: missing service-specific credential mount")
    parent=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
        with os.fdopen(fd,"rb") as stream:
            st=os.fstat(stream.fileno())
            if (not stat.S_ISREG(st.st_mode) or st.st_uid not in (0,os.getuid())
                    or stat.S_IMODE(st.st_mode)&0o077 or st.st_nlink!=1 or not 0<st.st_size<=4096):
                raise MonitorHold("HOLD: unsafe monitor credential")
            raw=stream.read(4097)
            if len(raw)!=st.st_size:raise MonitorHold("HOLD: changing monitor credential")
        return raw.decode("ascii").strip()
    finally:os.close(parent)


def _identity(path,*,directory):
    s=path.lstat()
    if (not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
            or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=(0o700 if directory else 0o600)
            or not directory and s.st_nlink!=1):
        raise MonitorHold("HOLD: monitor state identity unavailable")
    return [s.st_dev,s.st_ino]


def _service_once():
    if REVIEW_HOLD is not False or os.getuid()==0:
        raise MonitorHold("HOLD: monitor service release not commissioned")
    # Future release requires root-owned assignment credential, dedicated
    # state identities and independent deployment/provenance checks. This
    # candidate deliberately has no release CLI or installation command.
    record=json.loads(_credential("assignment.json"))
    required={"scope","monitor_only","journal_identity","monitor_identity","database_identity",
              "legacy_sha256","v2_sha256"}
    if (type(record) is not dict or set(record)!=required or record["scope"]!=SCOPE
            or record["monitor_only"] is not True
            or record["journal_identity"]!=_identity(JOURNAL,directory=True)
            or record["monitor_identity"]!=_identity(MONITOR,directory=True)
            or record["database_identity"]!=_identity(MONITOR/"monitor.sqlite3",directory=False)):
        raise MonitorHold("HOLD: assignment does not bind state identities")
    url=_credential("check-url");forbidden=(record["legacy_sha256"],record["v2_sha256"])
    _destination(url,forbidden)
    return run_once(alert=lambda receipt:deliver(receipt,url=url,forbidden_digests=forbidden))


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held Daily SOL independent monitor; never trade")
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--review-flat-once",action="store_true")
    modes.add_argument("--monitor-once",action="store_true")
    args=parser.parse_args(argv)
    if args.monitor_once:
        try:
            result=_service_once()
            print(json.dumps(asdict(result),sort_keys=True))
            return 3 if result.incident is not None else 0
        except Exception:
            print("HOLD: independent monitor or alert unavailable")
            return 2
    if not args.review_flat_once:
        print("HOLD: independent monitor release not commissioned")
        return 2
    try:
        if os.getuid()==0 or _flat_twice() is not True:raise MonitorHold("HOLD")
    except Exception:
        print("HOLD: current Testnet account flatness not established")
        return 2
    print(json.dumps({"scope":SCOPE,"result":"FLAT_VERIFIED","may_trade":False,"may_close":False},sort_keys=True))
    return 0


if __name__=="__main__":raise SystemExit(main())
