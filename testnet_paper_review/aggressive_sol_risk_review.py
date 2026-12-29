"""Aggressive SOL virtual Testnet entry-only circuit breaker.

Fixed operator-approved $20 pilot allocation. UTC calendar day, gross
realized adverse price moves + positive fees + negative funding. Profits
and credits do not restore spent allowance. No sizing or exit changes.
Only independently replayed lifecycle events and fresh public Testnet
history may admit a NEW entry. No trading capability in this module.
"""
from dataclasses import dataclass
from decimal import Decimal, ROUND_CEILING, localcontext
import http.client
import json
import re
import ssl
import time

from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import aggressive_sol_close_evidence_review as close
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_ack_review as ack
from testnet_paper_review import supervised_trial_exit_review as exits

ALLOCATION=Decimal("20")
LOSS_LIMIT=ALLOCATION*Decimal("0.03")
COOLDOWN_MS=60*60*1000
DAY_MS=24*60*60*1000
MAX_AGE_MS=45000
MAX_FUNDING=100
DECIMAL=re.compile(r"-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{1,16})?\Z")
TERMINAL={"PROTECTIVE_TERMINAL_CROSSCHECK_REVIEW","MODEL_TERMINAL_CROSSCHECK_REVIEW"}


class RiskHold(RuntimeError):
    pass


def require(ok):
    if not ok:raise RiskHold("HOLD: Aggressive risk evidence missing, stale or inconsistent")


def signed_decimal(value):
    require(type(value) is str and DECIMAL.fullmatch(value.strip()) is not None)
    return Decimal(value.strip())


def utc_start(ms):
    require(type(ms) is int and ms>0)
    return ms//DAY_MS*DAY_MS


@dataclass(frozen=True)
class DayEvidence:
    start_ms:int
    end_ms:int
    timed:list
    recent:list
    funding:list


@dataclass(frozen=True)
class Assessment:
    outcome:str
    adverse_fills_usdc:Decimal
    fees_usdc:Decimal
    funding_usdc:Decimal
    daily_loss_usdc:Decimal
    cooldown_until_ms:int|None


def funding_history(start,end,*,connection_factory=None):
    require(type(start) is type(end) is int and start==utc_start(end) and 0<end-start<DAY_MS)
    if connection_factory is None:
        connection_factory=lambda:http.client.HTTPSConnection(close.HOST,443,timeout=8,context=ssl.create_default_context())
    conn=connection_factory()
    try:
        conn.request("POST","/info",body=trial._canonical({"type":"userFunding","user":trial.TESTNET_ACCOUNT,
            "startTime":start,"endTime":end}),headers={"Content-Type":"application/json","Connection":"close"})
        res=conn.getresponse();require(res.status==200)
        raw=res.read(exits.MAX_FILL_BYTES+1);require(len(raw)<=exits.MAX_FILL_BYTES)
        rows=json.loads(raw.decode("utf-8"));require(type(rows) is list and len(rows)<MAX_FUNDING)
        return rows
    finally:conn.close()


def read_day(*,clock=time.time,history=close.fetch_history,funding=funding_history,budget=automatic._bounded):
    # No journal lock is held during these bounded independent public reads.
    try:
        end=int(clock()*1000);start=utc_start(end);require(start<end)
        with budget(close.READ_BUDGET):
            timed=history(start,end,recent=False);recent=history(start,end,recent=True)
            fees=funding(start,end)
        evidence=DayEvidence(start,end,timed,recent,fees)
        valid_day(evidence,int(clock()*1000))
        return evidence
    except Exception as exc:
        raise RiskHold("HOLD: Aggressive daily public history unavailable") from exc


def index_day(rows,start,end,*,recent):
    require(type(rows) is list and len(rows)<exits.MAX_FILLS)
    found={};seen=set()
    for f in rows:
        require(type(f) is dict)
        tid=ack._oid(f.get("tid"));when=f.get("time")
        require(tid not in seen and type(when) is int and 0<when<=end)
        seen.add(tid)
        if when<start:
            require(recent);continue
        found[tid]=f
    return found


def valid_day(day,now_ms):
    require(type(day) is DayEvidence and day.start_ms==utc_start(now_ms)
            and type(day.end_ms) is int and day.start_ms<day.end_ms<=now_ms
            and 0<=now_ms-day.end_ms<=MAX_AGE_MS)
    timed=index_day(day.timed,day.start_ms,day.end_ms,recent=False)
    recent=index_day(day.recent,day.start_ms,day.end_ms,recent=True)
    require(timed==recent)
    return timed


def funding_debits(rows,start,end):
    require(type(rows) is list and len(rows)<MAX_FUNDING)
    total=Decimal(0);seen=set()
    for row in rows:
        require(type(row) is dict and type(row.get("time")) is int and start<=row["time"]<=end
                and type(row.get("delta")) is dict)
        d=row["delta"];key=(row["time"],d.get("coin"))
        require(d.get("type")=="funding" and d.get("coin")=="SOL" and key not in seen)
        seen.add(key);total+=max(Decimal(0),-signed_decimal(d.get("usdc")))
    return total


def assess(j,day,*,now_ms,pending=False):
    """Call under the original lifecycle lock, before claim or after its
    exact entry claim and before dispatch. Replay verifies the history first.
    The persisted journal, not a mutable daily counter, survives reboots.
    """
    try:
        require(type(j) is lifecycle.ReviewJournal and
                (j.state=="ENTRY_CLAIMED" and j._events[-1]["kind"]=="ENTRY_REVIEW_CLAIMED" if pending else j.state=="IDLE"))
        actual=valid_day(day,now_ms)
        adverse=fees=Decimal(0);expected={};last_stop=None;last_end=0
        for e in j._events:
            if e["kind"] not in TERMINAL:continue
            p=e["payload"];ev=p["evidence"];fills=ev["fills"]
            require(type(p["now_ms"]) is int and last_end<=p["now_ms"]<=now_ms
                    and type(fills) is list and fills)
            buys=[f for f in fills if f["dir"]=="Open Long"]
            sells=[f for f in fills if f["dir"]=="Close Long"]
            require(buys and sells and len(buys)+len(sells)==len(fills))
            qty=sum(ack._decimal(f["sz"]) for f in buys)
            require(qty>0 and qty==sum(ack._decimal(f["sz"]) for f in sells))
            # Compare monetary numerators rather than rounding average entry
            # price before multiplying. The default Decimal precision is
            # ample for the pinned SOL size/price bounds.
            basis=sum(ack._decimal(f["px"])*ack._decimal(f["sz"]) for f in buys)
            close_ms=max(f["time"] for f in sells)
            require(last_end<=min(f["time"] for f in buys)<=close_ms<=p["now_ms"])
            last_end=p["now_ms"]
            if p["proof"]["result"]=="STOP_LOSS_FILL_VERIFIED":last_stop=close_ms
            for f in fills:
                require(type(f["time"]) is int and 0<f["time"]<=p["now_ms"])
                if f["time"]<day.start_ms:continue
                tid=ack._oid(f["tid"]);require(tid not in expected and f["time"]<=day.end_ms)
                expected[tid]=f
                require(f.get("feeToken")=="USDC")
                fees+=max(Decimal(0),signed_decimal(f.get("fee")))
                if f["dir"]=="Close Long":
                    # Charge adverse fills separately; profitable fills and
                    # rebates never replenish the daily loss allowance.
                    with localcontext() as ctx:
                        ctx.prec=50;ctx.rounding=ROUND_CEILING
                        debit=max(Decimal(0),(basis/qty-ack._decimal(f["px"]))*ack._decimal(f["sz"]))
                        adverse+=debit.quantize(Decimal("0.00000001"),rounding=ROUND_CEILING)
        require(actual==expected)
        funding=funding_debits(day.funding,day.start_ms,day.end_ms)
        loss=adverse+fees+funding
        until=last_stop+COOLDOWN_MS if last_stop is not None else None
        outcome=("HOLD_DAILY_LOSS_LIMIT" if loss>=LOSS_LIMIT else
                 "HOLD_STOP_LOSS_COOLDOWN" if until is not None and now_ms<until else
                 "ENTRY_RISK_CHECK_PASSED")
        return Assessment(outcome,adverse,fees,funding,loss,until)
    except RiskHold:raise
    except Exception as exc:raise RiskHold("HOLD: Aggressive risk accounting unavailable") from exc
