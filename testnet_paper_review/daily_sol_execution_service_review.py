"""Held one-cycle Daily SOL execution coordinator, fake transport rehearsal.

No CLI real sender, no key loading, no network order POST. This composes
the tested lifecycle, actual quote/bracket review and independent monitor
admission. The explicit injected transport is a TEST FIXTURE only. Do not
substitute a live signer without a separately commissioned service.
"""
from dataclasses import dataclass
import argparse
import secrets
import time

from testnet_paper_review import daily_sol_lifecycle_review as lifecycle
from testnet_paper_review import daily_sol_close_evidence_review as close
from testnet_paper_review import daily_sol_monitor_service_review as monitor
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review import read_only_original_daily_sol_signal as model

REVIEW_HOLD=True


class CoordinatorHold(RuntimeError):
    pass


@dataclass(frozen=True)
class Cycle:
    outcome:str
    status:str="FAKE_TRANSPORT_REVIEW_ONLY_HOLD"
    may_trade:bool=False
    may_close:bool=False


def fresh_model(*,reader=model.run_readonly_model,verify=model.verify_readonly_daily_model_sources,
                clock=time.time):
    began=int(clock());bar=lifecycle._bar(began)
    if verify() is not True:raise CoordinatorHold("HOLD: source unverified")
    signal=reader();end=int(clock())
    if not 0<=end-began<=600 or lifecycle._bar(end)!=bar or verify() is not True:
        raise CoordinatorHold("HOLD: stale or changed model computation")
    lifecycle._validate_signal(signal,now=end,observed_at=end)
    return signal,end


def _gate(journal,gate,now,expected):
    head=monitor._head(journal)
    result=gate(now=now,head=head,state=journal.state)
    if (type(result) is not monitor.MonitorReceipt or result.outcome!=expected
            or result.incident is not None or result.journal_head!=head
            or result.journal_state!=journal.state or result.may_trade is not False
            or result.may_close is not False or not 0<=now-result.observed_at_s<=monitor.MAX_ADMISSION_AGE_S):
        raise CoordinatorHold("HOLD: independent monitoring/alert delivery not fresh")


def reconcile_if_flat(journal,*,observer=lifecycle.observe_owned,collect=close.collect_terminal,
                      clock=time.time):
    if journal.state=="MODEL_CLOSE_ACK_OBSERVED":
        journal.reconcile_terminal_live_review(clock=clock,collect=collect)
        return True
    if journal.state in ("WATCHING","EXIT_CLAIMED"):
        state=observer(journal.attempt,journal.response)
        if state=="FLAT_RECONCILE":
            journal.reconcile_terminal_live_review(clock=clock,collect=collect)
            return True
        if state!="PROTECTED_BRACKET_OBSERVED":raise CoordinatorHold("HOLD: exact exposure not established")
    return False


def fake_cycle(journal,*,signal,observed_at,manifest,gate,transport,
               snapshot=trial._snapshot,wire=trial._wire,observer=lifecycle.observe_owned,
               quote=close.read_close_quote,collect=close.collect_terminal,
               clock=time.time,budget=automatic._bounded,request_id=lambda:secrets.token_hex(16)):
    """Fully wired rehearsal, but no real transport object/command is shipped.

    A test-only callable returns fake exchange ACKs. Journal claims precede
    every call; unknown responses never lead to a second call on restart.
    """
    now=int(clock())
    lifecycle._validate_signal(signal,now=now,observed_at=observed_at)
    if journal.state in ("ENTRY_CLAIMED","MODEL_WIRE_CLAIMED","HALTED"):
        return Cycle("HOLD_UNKNOWN_NO_RETRY")
    if journal.state=="MODEL_CLOSE_ACK_OBSERVED":
        return Cycle("VERIFY_TERMINAL_ONLY") if not reconcile_if_flat(journal,observer=observer,collect=collect,clock=clock) else Cycle("EXACT_EXIT_REVIEW_VERIFIED")
    if journal.state=="EXIT_CLAIMED":
        # A previous invocation stopped before wiring a close. No automatic
        # replay on restart; operator review is necessary.
        return Cycle("HOLD_PRIOR_EXIT_CLAIM")
    if journal.state=="IDLE":
        if not signal.is_new_daily_sol_buy or journal.last_bar is not None and signal.daily_bar_utc<=journal.last_bar:
            return Cycle("STAY_FLAT_NO_NEW_BUY")
        _gate(journal,gate,now,"FLAT_VERIFIED")
        with budget(automatic.TERMINAL_BUDGET):
            mid,decimals,asset=snapshot()
        plan=trial.build_plan(mid=mid,decimals=decimals,asset=asset,manifest=manifest,
                              now=int(clock()),request_id=request_id())
        action=wire(plan)
        with budget(automatic.TERMINAL_BUDGET):
            trial._fresh(plan,snapshot(),int(clock()))
        now=int(clock());_gate(journal,gate,now,"FLAT_VERIFIED")
        journal.claim_entry_review(signal=signal,observed_at=observed_at,now=now,
                                   plan=plan,action=action,flat_check=lambda:True)
        try:
            # This callable is deliberately a fake transport supplied by unit
            # tests; real signing/nonces/host approval are not wired here.
            receipt=transport("ENTRY",action,journal.attempt["approval_sha256"])
            journal.record_entry_ack_review(receipt)
        except Exception:
            return Cycle("HOLD_ENTRY_ACK_UNKNOWN_NO_RETRY")
        try:
            if reconcile_if_flat(journal,observer=observer,collect=collect,clock=clock):
                return Cycle("EXACT_PROTECTIVE_EXIT_REVIEW_VERIFIED")
            return Cycle("PROTECTED_ENTRY_REVIEW_OBSERVED")
        except Exception:
            return Cycle("HOLD_ENTRY_PROTECTION_UNVERIFIED")
    if journal.state!="WATCHING":return Cycle("HOLD_UNEXPECTED_STATE")
    exposure=observer(journal.attempt,journal.response)
    if exposure=="FLAT_RECONCILE":
        journal.reconcile_terminal_live_review(clock=clock,collect=collect)
        return Cycle("EXACT_PROTECTIVE_EXIT_REVIEW_VERIFIED")
    decision=lifecycle.decide(signal,observed_at=observed_at,now=int(clock()),
                             state=journal.state,exposure=exposure)
    if decision.action=="KEEP_PROTECTED_LONG":return Cycle(decision.action)
    if decision.action!="MODEL_EXIT_REVIEW":return Cycle("HOLD_UNVERIFIED_EXPOSURE")
    _gate(journal,gate,int(clock()),"PROTECTED_BRACKET_OBSERVED")
    journal.claim_model_exit_review(signal=signal,observed_at=observed_at,now=int(clock()),observer=observer)
    intent,action=journal.prepare_model_close_review(clock=clock,observer=observer,
                                                   quote=quote,budget=budget)
    try:
        if int(clock()*1000)>=intent.expires_ms:
            return Cycle("HOLD_EXPIRED_CLOSE_CLAIM")
        result=transport("MODEL_CLOSE",action,trial._digest(trial.asdict(intent)))
        journal.record_model_close_ack_review(result)
    except Exception:
        return Cycle("HOLD_CLOSE_ACK_UNKNOWN_NO_RETRY")
    try:
        journal.reconcile_terminal_live_review(clock=clock,collect=collect)
        return Cycle("EXACT_MODEL_EXIT_REVIEW_VERIFIED")
    except Exception:
        return Cycle("HOLD_TERMINAL_REVIEW_REQUIRED")


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held Daily execution service candidate")
    parser.add_argument("--review-model-only",action="store_true")
    args=parser.parse_args(argv)
    if not args.review_model_only:
        print("HOLD: no actual Daily execution service release")
        return 2
    try:
        signal,observed=fresh_model()
    except Exception:
        print("HOLD: fresh pinned model unavailable");return 2
    print(trial._canonical({"signal":trial.asdict(signal),"observed_at_s":observed,
                          "may_trade":False,"may_close":False}).decode("ascii"))
    return 0


if __name__=="__main__":raise SystemExit(main())
