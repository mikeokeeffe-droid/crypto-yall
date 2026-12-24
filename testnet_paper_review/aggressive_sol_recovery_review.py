"""One incident-specific, operator-reviewed recovery candidate. No CLI, signer,
service activation or automatic incident clearing. Preserve all original events
and faults; a root-pinned assignment must bind the exact recovery receipt.
This deliberately supports only the first Aggressive protective-stop incident.
"""
import hashlib
import json
from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import aggressive_sol_monitor_service_review as monitor
from testnet_paper_review import supervised_sol_testnet_trial as trial

REASON = "MISSING_PROTECTION_OR_FOREIGN_EXPOSURE"
KIND = "FIRST_VERIFIED_STOP_OPERATOR_RECOVERY_V1"

class RecoveryHold(RuntimeError):
    pass


def _require(ok):
    if not ok:
        raise RecoveryHold("HOLD: exact first-stop recovery evidence unavailable")


def _terminal(j, fault):
    _require(type(j) is lifecycle.ReviewJournal and len(j._events) >= 4)
    init, claim, ack, terminal = j._events[:4]
    _require([e["kind"] for e in (init, claim, ack, terminal)] == [
        "INITIALIZED", "ENTRY_REVIEW_CLAIMED", "ENTRY_ACK_OBSERVED", "PROTECTIVE_TERMINAL_CROSSCHECK_REVIEW"])
    p = terminal["payload"]
    proof = p["proof"]
    _require(proof["result"] == "STOP_LOSS_FILL_VERIFIED" and proof["positions"] == proof["open_orders"] == 0
        and proof["may_trade"] is proof["may_close"] is False and proof["status"] == "REVIEW_ONLY_HOLD"
        and proof["exit_quantity"] == claim["payload"]["attempt"]["plan"]["quantity"])
    fills = [f for f in p["evidence"]["fills"] if f["dir"] == "Close Long"]
    _require(bool(fills))
    closed_s = max(f["time"] for f in fills) // 1000
    seq, when, reason = fault
    # A fault before the actual complete stop fill may be missing protection,
    # not the observed historical representation issue. Do not recover it.
    _require(seq == 1 and reason == REASON and type(when) is int
             and 0 <= when - closed_s <= 120 and when <= p["now_ms"] // 1000)
    return claim, ack, terminal


def _faults(db):
    return db.execute("SELECT seq,when_s,reason FROM faults ORDER BY seq").fetchall()


def _has_recovery(db):
    return db.execute("SELECT type FROM sqlite_master WHERE name='operator_recovery'").fetchall()


def _transport_exact(transport, claim, ack, *, wire_factory):
    attempt = claim["payload"]["attempt"]
    # Same ordered wire hash as the actual sender, and exact ACK bytes.
    action=wire_factory(trial.TrialPlan(**attempt["plan"]))
    trial._validate_wire(trial.TrialPlan(**attempt["plan"]),action)
    _require(action==attempt["action"])
    wire = hashlib.sha256(json.dumps(action,ensure_ascii=True,separators=(",",":"),
        allow_nan=False).encode("ascii")).hexdigest()
    rows = transport.db.execute("SELECT identity,kind,head,wire,nonce,expires,response,acknowledged FROM attempts").fetchall()
    _require(len(rows) == 1)
    identity,kind,head,wire_digest,nonce,expires,response,acknowledged = rows[0]
    _require((identity,kind,head,wire_digest,response,acknowledged) == (
        attempt["approval_sha256"],"ENTRY",claim["sha256"],wire,trial._canonical(ack["payload"]["response"]),1)
        and type(nonce) is type(expires) is int and nonce > transport.nonce_floor
        and 0 < expires-nonce <= 10000 and claim["payload"]["now"] <= nonce//1000 < attempt["plan"]["expires"])


def candidate(j, ledger, transport, *, now, wire_factory=trial._wire):
    """Called with the existing exclusive transport, journal and monitor locks.
    Verify the first settled send and a *delivered* fresh flat monitor cycle,
    still latched red. No writes. The operator must authorize its exact digest.
    """
    _require(type(ledger) is monitor.MonitorLedger and type(now) is int and now > 0)
    from testnet_paper_review import aggressive_sol_signed_transport_review as signed
    _require(type(transport) is signed.TransportLedger and len(j._events)==4 and j.state=="IDLE")
    faults = _faults(ledger.db)
    _require(len(faults)==1 and not _has_recovery(ledger.db))
    claim, ack, terminal = _terminal(j,faults[0])
    _transport_exact(transport,claim,ack,wire_factory=wire_factory)
    pending,incident,outcome,good,head,state,since,observed = ledger.view()
    _require(pending==0 and incident==REASON and outcome=="FLAT_VERIFIED" and state=="IDLE"
        and head==terminal["sha256"] and since is None and type(observed) is int
        and terminal["payload"]["now_ms"]//1000<=observed<=now
        and now-observed<=monitor.MAX_ADMISSION_AGE_S and (good is None or good<observed))
    return {"kind":KIND,"fault":list(faults[0]),"terminal_head":head,"observed_at_s":observed,"recovered_at_s":now}


def acknowledge(j, ledger, transport, *, now, approved_digest, wire_factory=trial._wire):
    """Explicit candidate-only operation. No automatic call sites. Append audit
    + acknowledge the exact incident in one transaction. Keep all fault rows;
    revoke freshness so a new independently delivered success is mandatory.
    The sender remains fenced until a new root assignment binds this digest.
    """
    ledger.db.execute("BEGIN IMMEDIATE")
    try:
        record = candidate(j,ledger,transport,now=now,wire_factory=wire_factory)
        digest = trial._digest(record)
        _require(type(approved_digest) is str and approved_digest==digest)
        ledger.db.execute("CREATE TABLE operator_recovery(id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
        ledger.db.execute("INSERT INTO operator_recovery VALUES(1,?)",(trial._canonical(record).decode("ascii"),))
        count=ledger.db.execute("UPDATE current SET incident=NULL,last_good=NULL WHERE id=1 AND incident=? AND pending=0 AND head=? AND observed=?",
            (REASON,record["terminal_head"],record["observed_at_s"])).rowcount
        _require(count==1)
        ledger.db.execute("COMMIT")
        return digest
    except BaseException:
        ledger.db.execute("ROLLBACK")
        raise


def verify_fault_history(db,j,approved_digest):
    """Sender read-only gate. No recovery record is inferred or authorized by
    SQLite alone; assignment digest is protected by the sender release approval.
    Any later/new fault, wrong/missing root binding or damaged proof holds.
    """
    faults = _faults(db)
    table = _has_recovery(db)
    if not faults:
        _require(approved_digest is None and not table)
        return None
    _require(len(faults)==1 and table==[("table",)] and type(approved_digest) is str)
    rows=db.execute("SELECT id,body FROM operator_recovery").fetchall()
    _require(len(rows)==1 and rows[0][0]==1 and type(rows[0][1]) is str and len(rows[0][1])<=4096)
    record=json.loads(rows[0][1])
    _,_,terminal=_terminal(j,faults[0])
    _require(type(record) is dict and set(record)=={"kind","fault","terminal_head","observed_at_s","recovered_at_s"}
        and record["kind"]==KIND and record["fault"]==list(faults[0]) and record["terminal_head"]==terminal["sha256"]
        and type(record["observed_at_s"]) is type(record["recovered_at_s"]) is int
        and terminal["payload"]["now_ms"]//1000<=record["observed_at_s"]<=record["recovered_at_s"]
        and record["recovered_at_s"]-record["observed_at_s"]<=monitor.MAX_ADMISSION_AGE_S
        and trial._digest(record)==approved_digest)
    return record["recovered_at_s"]
