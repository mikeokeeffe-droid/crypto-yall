"""Held real Testnet signing/POST adapter and durable send claim.

The reviewed SDK and fixed Testnet HTTPS transport are wired, unlike the
prior fake coordinator. No executable sender CLI, credential provisioning,
service activation, or automatic retry is granted by this candidate.
"""
from dataclasses import asdict, dataclass
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import time

from testnet_paper_review import aggressive_sol_close_evidence_review as close
from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import aggressive_sol_monitor_service_review as monitor
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_ack_review as ack
from testnet_paper_review import supervised_sol_autoexit_trial as automatic

REVIEW_HOLD=True
STATE_NAME="aggressive-sol-testnet-transport"
ROOT=monitor.ROOT/STATE_NAME
MAX_RESPONSE=65536
MAX_CLOCK_DRIFT_MS=10000
SHA=re.compile(r"[a-f0-9]{64}")


class TransportHold(RuntimeError):
    pass


@dataclass(frozen=True)
class WireClaim:
    identity:str
    kind:str
    journal_head:str
    wire_sha256:str
    nonce_ms:int
    expires_ms:int


def ordered_digest(action):
    # The signature hashes MessagePack field order. Bind ordered wire JSON
    # as well as equality to the reconstructed lifecycle action.
    return hashlib.sha256(json.dumps(action,ensure_ascii=True,separators=(",",":"),
        allow_nan=False).encode("ascii")).hexdigest()


def read_monitor_gate(journal,*,now,assignment,path=monitor.MONITOR):
    """Read the actual delivered watchdog snapshot without writing its DB.

    A future operational service must receive the root-pinned assignment
    through its own protected credential mount, never from user input.
    """
    if type(journal) is not lifecycle.ReviewJournal:
        raise TransportHold("HOLD: wrong strategy journal")
    if (type(assignment) is not dict or assignment.get("monitor_only") is not True
            or assignment.get("scope")!="AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1"
            or assignment.get("journal_identity")!=monitor._identity(journal.path,directory=True)
            or assignment.get("monitor_identity")!=monitor._identity(Path(path),directory=True)
            or assignment.get("database_identity")!=monitor._identity(Path(path)/"monitor.sqlite3",directory=False)):
        raise TransportHold("HOLD: monitor state identity differs")
    expected={"IDLE":"FLAT_VERIFIED","WATCHING":"PROTECTED_BRACKET_OBSERVED"}.get(journal.state)
    if expected is None:raise TransportHold("HOLD: journal state cannot admit send")
    p=Path(path)/"monitor.sqlite3"
    db=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,timeout=1,isolation_level=None)
    try:
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        rows=db.execute("SELECT pending,incident,outcome,last_good,head,journal_state,transition_since,observed FROM current WHERE id=1").fetchall()
        from testnet_paper_review import aggressive_sol_recovery_review as recovery
        try:recovered_at=recovery.verify_fault_history(db,journal,assignment.get("recovery_sha256"))
        except Exception as exc:raise TransportHold("HOLD: monitor history unavailable or latched") from exc
        db.execute("COMMIT")
    finally:db.close()
    if len(rows)!=1:raise TransportHold("HOLD: monitor history unavailable or latched")
    pending,incident,outcome,good,head,state,since,observed=rows[0]
    if (pending!=0 or incident is not None or outcome!=expected or type(good) is not int
            or recovered_at is not None and not recovered_at<=good<=now
            or good!=observed or not 0<=now-good<=monitor.MAX_ADMISSION_AGE_S
            or head!=monitor._head(journal) or state!=journal.state or since is not None):
        raise TransportHold("HOLD: monitor receipt missing, stale or mismatched")
    return monitor.MonitorReceipt(outcome,None,good,head,state)


class TransportLedger:
    """Exclusive durable intent/nonce ledger; no silent reinit or response retry.

    A future root release must bind the directory and database identity;
    this is not protection against a privileged rollback.
    """
    def __init__(self,path,*,initialize=False,nonce_floor=0):
        if type(nonce_floor) is not int or nonce_floor<0:
            raise TransportHold("HOLD: invalid prior signer nonce floor")
        self.nonce_floor=nonce_floor
        self.root=Path(path)
        if self.root.name!=STATE_NAME or type(initialize) is not bool:
            raise TransportHold("HOLD: wrong new transport state")
        s=self.root.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=0o700:
            raise TransportHold("HOLD: transport state not private")
        p=self.root/"transport.sqlite3"
        if initialize:
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
        monitor._identity(p,directory=False)
        import fcntl
        self.lockfd=os.open(self.root,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        try:
            fcntl.flock(self.lockfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.db=sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,timeout=2,isolation_level=None)
        except BaseException:os.close(self.lockfd);raise
        try:
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA journal_mode=DELETE")
            if initialize:
                self.db.executescript("BEGIN IMMEDIATE;"
                    "CREATE TABLE attempts(identity TEXT PRIMARY KEY,kind TEXT NOT NULL,head TEXT NOT NULL,"
                    "wire TEXT NOT NULL,nonce INTEGER NOT NULL UNIQUE,expires INTEGER NOT NULL,"
                    "response BLOB,acknowledged INTEGER NOT NULL CHECK(acknowledged IN(0,1)));COMMIT;")
                os.fsync(self.lockfd)
            if self.db.execute("PRAGMA quick_check").fetchall()!=[("ok",)]:raise TransportHold("HOLD: transport DB corrupt")
            # Verify table exists rather than silently recreate missing state.
            self.db.execute("SELECT count(*) FROM attempts").fetchone()
        except BaseException:self.db.close();os.close(self.lockfd);raise

    def __enter__(self):return self
    def __exit__(self,*_):self.db.close();os.close(self.lockfd)

    def claim(self,c):
        if (type(c) is not WireClaim or c.kind not in ("ENTRY","MODEL_CLOSE")
                or any(type(v) is not str or SHA.fullmatch(v) is None for v in (c.identity,c.journal_head,c.wire_sha256))
                or type(c.nonce_ms) is not int or c.nonce_ms<=self.nonce_floor or type(c.expires_ms) is not int
                or not 0<c.expires_ms-c.nonce_ms<=MAX_CLOCK_DRIFT_MS):
            raise TransportHold("HOLD: invalid exact send claim")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if self.db.execute("SELECT count(*) FROM attempts WHERE acknowledged!=1").fetchone()!=(0,):
                raise TransportHold("HOLD: unresolved prior transport claim")
            last=self.db.execute("SELECT max(nonce) FROM attempts").fetchone()[0]
            if last is not None and c.nonce_ms<=last:raise TransportHold("HOLD: signer clock/nonce not increasing")
            self.db.execute("INSERT INTO attempts VALUES(?,?,?,?,?,?,NULL,0)",
                (c.identity,c.kind,c.journal_head,c.wire_sha256,c.nonce_ms,c.expires_ms))
            self.db.execute("COMMIT")
        except BaseException:self.db.execute("ROLLBACK");raise

    def record_response(self,c,response):
        raw=trial._canonical(response)
        if type(response) is not dict or not 0<len(raw)<=MAX_RESPONSE:raise TransportHold("HOLD: invalid transport response")
        # No signature, key, or signed payload (which could be replayed) stored.
        result=self.db.execute("UPDATE attempts SET response=? WHERE identity=? AND head=? AND wire=? AND nonce=? AND expires=? AND response IS NULL AND acknowledged=0",
            (raw,c.identity,c.journal_head,c.wire_sha256,c.nonce_ms,c.expires_ms))
        if result.rowcount!=1:raise TransportHold("HOLD: response does not belong to unused claim")

    def acknowledge(self,c,journal,response):
        # Only the exact lifecycle ACK event can retire the send receipt.
        events=journal._events
        expected="ENTRY_ACK_OBSERVED" if c.kind=="ENTRY" else "MODEL_CLOSE_ACK_REVIEW_OBSERVED"
        if (len(events)<2 or events[-2]["sha256"]!=c.journal_head
                or events[-1]["kind"]!=expected or events[-1]["payload"]["response"]!=response
                or journal.state!=("WATCHING" if c.kind=="ENTRY" else "MODEL_CLOSE_ACK_OBSERVED")):
            raise TransportHold("HOLD: missing exact subsequent lifecycle ACK")
        result=self.db.execute("UPDATE attempts SET acknowledged=1 WHERE identity=? AND head=? AND wire=? AND nonce=? AND response=? AND acknowledged=0",
            (c.identity,c.journal_head,c.wire_sha256,c.nonce_ms,trial._canonical(response)))
        if result.rowcount!=1:raise TransportHold("HOLD: no matching unacknowledged send")


def _bind_preclaim(journal,receipt,now_ms,kind):
    # Entry: one claim after IDLE. Close: exit decision and exact wire claim
    # after WATCHING. Neither stale receipts nor an arbitrary claimed action
    # may be substituted at this point.
    n=2 if kind=="ENTRY" else 3
    expected_state,expected_outcome=("IDLE","FLAT_VERIFIED") if kind=="ENTRY" else ("WATCHING","PROTECTED_BRACKET_OBSERVED")
    if (len(journal._events)<n or type(receipt) is not monitor.MonitorReceipt
            or receipt.incident is not None or receipt.outcome!=expected_outcome
            or receipt.journal_state!=expected_state or receipt.journal_head!=journal._events[-n]["sha256"]
            or receipt.may_trade is not False or receipt.may_close is not False
            or type(receipt.observed_at_s) is not int or not 0<=now_ms//1000-receipt.observed_at_s<=monitor.MAX_ADMISSION_AGE_S):
        raise TransportHold("HOLD: no exact fresh preclaim watchdog evidence")


def _claimed_wire(journal,receipt,*,now_ms,wire=trial._wire):
    if type(now_ms) is not int or now_ms<=0:raise TransportHold("HOLD: invalid transport clock")
    if journal.state=="ENTRY_CLAIMED":
        kind="ENTRY";_bind_preclaim(journal,receipt,now_ms,kind)
        if journal._events[-1]["kind"]!="ENTRY_REVIEW_CLAIMED":raise TransportHold("HOLD: wrong claim event")
        plan=trial.TrialPlan(**journal.attempt["plan"])
        trial._validate_plan(plan,now_ms//1000)
        action=wire(plan);trial._validate_wire(plan,action)
        if action!=journal.attempt["action"]:raise TransportHold("HOLD: regenerated entry differs")
        identity=journal.attempt["approval_sha256"]
        nonce=now_ms;expires=min(now_ms+MAX_CLOCK_DRIFT_MS,plan.expires*1000)
    elif journal.state=="MODEL_WIRE_CLAIMED":
        kind="MODEL_CLOSE";_bind_preclaim(journal,receipt,now_ms,kind)
        if journal._events[-1]["kind"]!="MODEL_CLOSE_WIRE_REVIEW_CLAIMED" or journal._events[-2]["kind"]!="MODEL_EXIT_REVIEW_CLAIMED":
            raise TransportHold("HOLD: wrong model wire event")
        plan=trial.TrialPlan(**journal.attempt["plan"])
        intent=journal.close_intent;action=close.close_wire(plan,intent)
        if action!=journal.close_action:raise TransportHold("HOLD: regenerated reduce-only exit differs")
        identity=trial._digest(asdict(intent))
        nonce=intent.nonce_ms;expires=intent.expires_ms
        if not nonce<=now_ms<expires:raise TransportHold("HOLD: expired model close")
    else:raise TransportHold("HOLD: no exact pending lifecycle claim")
    if plan.endpoint!=trial.TESTNET_ENDPOINT or plan.agent!=trial.AGENT_ADDRESS or not nonce<=now_ms<expires:
        raise TransportHold("HOLD: invalid signer/endpoint/expiry")
    c=WireClaim(identity,kind,monitor._head(journal),ordered_digest(action),nonce,expires)
    return c,action,plan


def _send_claimed(journal,ledger,receipt,*,wallet_loader,sign,post,
                  clock=time.time,wire=trial._wire,budget=automatic._bounded):
    """Core with injectable dependencies; production wrapper remains held."""
    if type(journal) is not lifecycle.ReviewJournal or type(ledger) is not TransportLedger:
        raise TransportHold("HOLD: wrong strategy state")
    c,action,plan=_claimed_wire(journal,receipt,now_ms=int(clock()*1000),wire=wire)
    # Durable, exact claim BEFORE key access or signing; no retry even when
    # key load, signing, post, ACK or journal fsync fails.
    ledger.claim(c)
    with budget(automatic.SUBMIT_BUDGET):
        wallet=wallet_loader()
        if wallet.address.lower()!=trial.AGENT_ADDRESS.lower() or wallet.address.lower()==trial.TESTNET_ACCOUNT.lower():
            raise TransportHold("HOLD: wrong Testnet API agent")
        if not c.nonce_ms<=int(clock()*1000)<c.expires_ms:
            raise TransportHold("HOLD: send claim expired")
        signature=sign(wallet,action,None,c.nonce_ms,c.expires_ms,False)
        if not c.nonce_ms<=int(clock()*1000)<c.expires_ms or ordered_digest(action)!=c.wire_sha256:
            raise TransportHold("HOLD: signed action changed/expired")
        response=post({"action":action,"nonce":c.nonce_ms,"signature":signature,
                       "vaultAddress":None,"expiresAfter":c.expires_ms})
        ledger.record_response(c,response)
    if c.kind=="ENTRY":journal.record_entry_ack_review(response)
    else:journal.record_model_close_ack_review(response)
    ledger.acknowledge(c,journal,response)
    return c,response


def load_service_agent():
    """Only the future sender's read-only systemd credential, never home/env key."""
    from testnet_paper_review.deployment import daily_sol_monitor_bootstrap as bootstrap
    from testnet_paper_review.testnet_sdk_server_client_preflight import KEY_RE
    cred=Path("/run/credentials/testnet-aggressive-execution-sender.service")
    if os.getuid()==0 or os.environ.get("CREDENTIALS_DIRECTORY")!=str(cred):
        raise TransportHold("HOLD: missing exact sender credential mount")
    parent=os.open(cred,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fd=os.open("testnet-agent-key",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=parent)
        with os.fdopen(fd,"rb") as stream:
            st=os.fstat(stream.fileno())
            bootstrap._credential_access(stream.fileno(),st,os.getuid())
            if not 64<=st.st_size<=66:raise TransportHold("HOLD: invalid agent credential size")
            raw=stream.read(67)
            if len(raw)!=st.st_size or not KEY_RE.fullmatch(raw.strip()):
                raise TransportHold("HOLD: invalid agent credential")
    finally:os.close(parent)
    try:
        from eth_account import Account
        wallet=Account.from_key(bytes.fromhex(raw.decode("ascii").strip().removeprefix("0x")))
        if wallet.address.lower()!=trial.AGENT_ADDRESS.lower() or wallet.address.lower()==trial.TESTNET_ACCOUNT.lower():
            raise TransportHold("HOLD: wrong Testnet signer")
        return wallet
    except Exception:
        raise TransportHold("HOLD: unable to validate exact Testnet agent") from None


def send_claimed_testnet(journal,ledger,receipt):
    """REAL pinned SDK signing and fixed /exchange POST, release NOT enabled.

    No CLI, no automatic key access, no mainnet. The future service must
    independently commission UID/mount, source, credential, nonce ownership,
    and operator release boundaries before this hold can change.
    """
    if REVIEW_HOLD is not False:raise TransportHold("HOLD: signed Testnet service not commissioned")
    if os.getuid()==0 or importlib.metadata.version("hyperliquid-python-sdk")!=trial.SDK_VERSION_REVIEWED:
        raise TransportHold("HOLD: signer runtime not reviewed")
    from hyperliquid.utils.constants import TESTNET_API_URL,MAINNET_API_URL
    from hyperliquid.utils.signing import sign_l1_action
    if TESTNET_API_URL!=trial.TESTNET_ENDPOINT or TESTNET_API_URL==MAINNET_API_URL or trial.HOST!="api.hyperliquid-testnet.xyz":
        raise TransportHold("HOLD: wrong Testnet endpoint")
    return _send_claimed(journal,ledger,receipt,wallet_loader=load_service_agent,
                         sign=sign_l1_action,post=trial._post)


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held Aggressive signed Testnet transport review")
    parser.add_argument("--review-only",action="store_true")
    args=parser.parse_args(argv)
    print("HOLD: signed transport not commissioned; no order sent")
    return 0 if args.review_only else 2


if __name__=="__main__":raise SystemExit(main())
