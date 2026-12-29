"""One-cycle Aggressive SOL scheduler connected to the signed Testnet transport.

The operational entry point is held *before* any journal or credential access.
The scheduler's core is exercised offline with injected public reads and
transport. Production uses the pinned model and real signed adapter. No
service activation, automatic retry of any claimed order, or mainnet path.
"""
from dataclasses import dataclass
import argparse
import copy
import secrets
import time

from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import aggressive_sol_close_evidence_review as close
from testnet_paper_review import aggressive_sol_monitor_service_review as monitor
from testnet_paper_review import aggressive_sol_signal_review as model
from testnet_paper_review import aggressive_sol_risk_review as risk
from testnet_paper_review import aggressive_sol_signed_transport_review as signed
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_sol_autoexit_trial as automatic

REVIEW_HOLD = True
PUBLIC_AGE_S = 12
HOLD_STATES = frozenset(("ENTRY_CLAIMED","MODEL_WIRE_CLAIMED","HALTED"))


class SchedulerHold(RuntimeError):
    pass


@dataclass(frozen=True)
class Result:
    outcome: str
    state: str
    status: str = "SIGNED_SCHEDULER_REVIEW_HOLD"


def capture(j):
    return (monitor._head(j),j.state,j.last_bar,copy.deepcopy(j.attempt),
            copy.deepcopy(j.response),j.close_intent,copy.deepcopy(j.close_action),
            copy.deepcopy(j.close_response))


def require_same(j,head,state):
    if monitor._head(j)!=head or j.state!=state:
        raise SchedulerHold("HOLD: journal changed during public reads")


def current(when,clock):
    if not 0<=clock()-when<=PUBLIC_AGE_S:
        raise SchedulerHold("HOLD: public evidence too old")


def receipt(j,gate,clock,expected):
    now=int(clock())
    r=gate(j,now=now)
    if (type(r) is not monitor.MonitorReceipt or r.outcome!=expected
            or r.incident is not None or r.journal_head!=monitor._head(j)
            or r.journal_state!=j.state or r.may_trade is not False
            or r.may_close is not False or type(r.observed_at_s) is not int
            or not 0<=now-r.observed_at_s<=monitor.MAX_ADMISSION_AGE_S):
        raise SchedulerHold("HOLD: missing exact fresh delivered monitor evidence")
    return r


def _terminal(path,head,state,attempt,response,intent,action,close_response,
              *,collect,clock):
    # Public proof collection happens without holding the journal lock; replay
    # verifies both evidence views again under the exact unchanged head.
    supplied,evidence=collect(attempt,response,intent=intent,action=action,
                              close_response=close_response)
    def checked(a,r,*,intent=None,action=None,close_response=None):
        if (a,r,intent,action,close_response)!=(attempt,response,
                original_intent,original_action,original_response):
            raise SchedulerHold("HOLD: terminal identity changed")
        return supplied,evidence
    original_intent,original_action,original_response=intent,action,close_response
    with lifecycle.ReviewJournal(path) as j:
        require_same(j,head,state)
        proof=j.reconcile_terminal_live_review(clock=clock,collect=checked)
        return Result(proof.result,j.state)


def _coordinate(path,ledger,*,read_model,manifest,gate,dispatch,
                snapshot=trial._snapshot,wire=trial._wire,
                observer=lifecycle.observe_owned,quote=close.read_close_quote,
                collect=close.collect_terminal,clock=time.time,
                budget=automatic._bounded,request_id=lambda:secrets.token_hex(16),
                risk_reader=risk.read_day):
    """Run one decision; no sleeps, retries or manual-order fallback.

    Only narrow, final claim/send transactions lock the lifecycle journal;
    model computation and public reads happen *outside* its lock. An
    exclusive transport ledger is held across the cycle by the caller.
    """
    with lifecycle.ReviewJournal(path) as j:
        head,state,last_bar,attempt,response,intent,action,close_response=capture(j)
    if state in HOLD_STATES:
        return Result("HOLD_UNKNOWN_NO_RETRY",state)
    if state=="MODEL_CLOSE_ACK_OBSERVED":
        return _terminal(path,head,state,attempt,response,intent,action,close_response,
                         collect=collect,clock=clock)
    if state not in ("IDLE","WATCHING","EXIT_CLAIMED"):
        return Result("HOLD_UNEXPECTED_STATE",state)

    # Reconcile a naturally triggered bracket even when model data is absent.
    if state in ("WATCHING","EXIT_CLAIMED"):
        exposure=observer(attempt,response)
        if exposure=="FLAT_RECONCILE":
            return _terminal(path,head,state,attempt,response,None,None,None,
                             collect=collect,clock=clock)
        if exposure!="PROTECTED_BRACKET_OBSERVED":
            return Result("HOLD_PROTECTION_UNVERIFIED",state)
        if state=="EXIT_CLAIMED":
            return Result("HOLD_PRIOR_EXIT_CLAIM_NO_RETRY",state)
    signal,observed=read_model()
    lifecycle._validate_signal(signal,now=int(clock()),observed_at=observed)

    if state=="IDLE":
        if not model.is_new_buy(signal) or last_bar is not None and signal.bar_close_ms<=last_bar:
            return Result("STAY_FLAT_NO_NEW_BUY",state)
        # Read both public fill views and funding while unlocked. A missing
        # response or discrepancy blocks new orders before any key access.
        try:
            day=risk_reader(clock=clock)
        except risk.RiskHold:
            return Result("HOLD_RISK_EVIDENCE_UNAVAILABLE",state)
        with budget(automatic.TERMINAL_BUDGET):
            mid,decimals,asset=snapshot()
        plan=trial.build_plan(mid=mid,decimals=decimals,asset=asset,
                             manifest=manifest,now=int(clock()),request_id=request_id())
        order_action=wire(plan)
        started=clock()
        with budget(automatic.TERMINAL_BUDGET):
            second=snapshot()
        # Re-read the same completed candle after bounded public reads.
        # A newer or changed model decision must not authorize this cycle.
        latest,latest_observed=read_model()
        if latest!=signal:
            return Result("HOLD_MODEL_CHANGED_DURING_RISK_CHECK",state)
        observed=latest_observed
        with lifecycle.ReviewJournal(path) as j:
            require_same(j,head,state)
            r=receipt(j,gate,clock,"FLAT_VERIFIED")
            try:
                check=risk.assess(j,day,now_ms=int(clock()*1000))
            except risk.RiskHold:
                return Result("HOLD_RISK_EVIDENCE_UNAVAILABLE",state)
            if check.outcome!="ENTRY_RISK_CHECK_PASSED":
                return Result(check.outcome,state)
            # Full preflight already checked account-wide flatness, funding,
            # isolated 1x and exact metadata. Bind its freshness and drift
            # immediately before persisting a claim.
            def fresh_flat():
                current(started,clock)
                trial._fresh(plan,second,int(clock()))
                return True
            if ledger.db.execute("SELECT count(*) FROM attempts WHERE acknowledged!=1").fetchone()!=(0,):
                raise SchedulerHold("HOLD: unsettled send ledger")
            j.claim_entry_review(signal=signal,observed_at=observed,now=int(clock()),
                                  plan=plan,action=order_action,flat_check=fresh_flat)
            try:
                # Revalidate the exact same day and risk receipt immediately
                # before dispatch. No rollover or stale evidence can sign.
                if risk.assess(j,day,now_ms=int(clock()*1000),pending=True).outcome!="ENTRY_RISK_CHECK_PASSED":
                    raise SchedulerHold("HOLD: risk changed after entry claim")
                dispatch(j,ledger,r)
                if j.state!="WATCHING":raise SchedulerHold("HOLD: exact entry ACK missing")
            except Exception:
                return Result("HOLD_ENTRY_SEND_OR_ACK_UNKNOWN_NO_RETRY",j.state)
            return Result("ENTRY_ACK_OBSERVED_AWAIT_MONITOR",j.state)

    if signal.signal!=0:
        return Result("KEEP_PROTECTED_LONG",state)
    # Fetch a fresh quote and exact live bracket state OUTSIDE the lock.
    # A fill can race the check; the close is strictly reduce-only. If the
    # observation changes, do not claim or send anything.
    quote_started=clock()
    with budget(close.READ_BUDGET):
        q=quote()
    obs_started=clock()
    exposure=observer(attempt,response)
    if exposure=="FLAT_RECONCILE":
        return _terminal(path,head,state,attempt,response,None,None,None,
                         collect=collect,clock=clock)
    if exposure!="PROTECTED_BRACKET_OBSERVED":
        return Result("HOLD_PROTECTION_UNVERIFIED",state)
    def observed_owned(a,r):
        current(obs_started,clock)
        if a!=attempt or r!=response:
            raise SchedulerHold("HOLD: owned position changed")
        return exposure
    def fresh_quote():
        current(quote_started,clock)
        return q
    with lifecycle.ReviewJournal(path) as j:
        require_same(j,head,state)
        r=receipt(j,gate,clock,"PROTECTED_BRACKET_OBSERVED")
        current(quote_started,clock);current(obs_started,clock)
        # Prevalidate the exact prospective close before recording the exit
        # edge, so malformed quote/metadata does not consume that decision.
        close.build_close(trial.TrialPlan(**attempt["plan"]),
                          bar_close_ms=signal.bar_close_ms,reference=q[0],
                          decimals=q[1],asset=q[2],now_ms=int(clock()*1000))
        if ledger.db.execute("SELECT count(*) FROM attempts WHERE acknowledged!=1").fetchone()!=(0,):
            raise SchedulerHold("HOLD: unsettled send ledger")
        j.claim_model_exit_review(signal=signal,observed_at=observed,now=int(clock()),
                                  observer=observed_owned)
        try:
            j.prepare_model_close_review(clock=clock,observer=observed_owned,
                                         quote=fresh_quote,budget=budget)
            dispatch(j,ledger,r)
            if j.state!="MODEL_CLOSE_ACK_OBSERVED":raise SchedulerHold("HOLD: exact close ACK missing")
        except Exception:
            return Result("HOLD_EXIT_CLAIM_OR_ACK_UNKNOWN_NO_RETRY",j.state)
        return Result("CLOSE_ACK_OBSERVED_AWAIT_TERMINAL_PROOF",j.state)


def operational_cycle(*,manifest,monitor_assignment,read_model):
    """Fixed paths and real public reads/SDK transport. Not yet commissioned.

    A separately reviewed root-owned service must authenticate the release,
    assignment, state identities, exclusive Testnet signer and model process
    before changing either release hold. No flags can bypass these holds.
    """
    if REVIEW_HOLD is not False or signed.REVIEW_HOLD is not False:
        raise SchedulerHold("HOLD: Aggressive scheduler not commissioned")
    with signed.TransportLedger(signed.ROOT) as ledger:
        return _coordinate(monitor.JOURNAL,ledger,read_model=read_model,manifest=manifest,
                           gate=lambda j,now:signed.read_monitor_gate(j,now=now,
                               assignment=monitor_assignment),
                           dispatch=signed.send_claimed_testnet)


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held Aggressive SOL signed scheduler review")
    parser.add_argument("--review-only",action="store_true")
    args=parser.parse_args(argv)
    print("HOLD: automatic Aggressive sender is not commissioned; no order sent")
    return 0 if args.review_only else 2


if __name__=="__main__":
    raise SystemExit(main())
