"""Held Daily SOL lifecycle controller, with a durable no-replay review journal.

No signing, order endpoint, runnable sender, timer, or legacy-state mutation.
The existing supervised transport and independent bracket observer are reused
as data validators. The journal is deliberately restricted to a NEW directory
and review-only claims. A claim is not permission to send; incomplete claims
survive restart and block further plans. This is the next execution boundary,
not a deployed strategy bot.
"""
from dataclasses import asdict, dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
import fcntl
import json
import os
import stat
import time

from signal_utils import classify_signal
from testnet_paper_review import read_only_original_daily_sol_signal as model
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review import supervised_trial_ack_review as ack
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import daily_sol_close_evidence_review as close

SCOPE = "DAILY_SOL_VIRTUAL_TESTNET_LIFECYCLE_REVIEW_ONLY"
MAX_BYTES = 65536
MAX_EVENTS = 4096
MAX_SIGNAL_AGE_S = 15
STATE_NAME = "daily-sol-lifecycle-review"
REVIEW_HOLD = True


class LifecycleHold(RuntimeError):
    pass


@dataclass(frozen=True)
class Decision:
    action: str
    bar_utc: str
    status: str = "REVIEW_ONLY_HOLD"
    may_trade: bool = False
    may_close: bool = False


def _bar(now):
    if type(now) is not int or now <= 0:
        raise LifecycleHold("HOLD: invalid UTC clock")
    return (datetime.fromtimestamp(now, timezone.utc).date()-timedelta(days=1)).isoformat()


def _validate_signal(signal, *, now, observed_at):
    bar = _bar(now)
    if (type(observed_at) is not int or not 0 <= now-observed_at <= MAX_SIGNAL_AGE_S
            or type(signal) is not model.DailySolObservation
            or signal.ticker != "SOL-USD" or signal.daily_bar_utc != bar
            or signal.original_daily_source_verified is not True
            or signal.may_send is not False
            or type(signal.trial_leverage) is not int or signal.trial_leverage != 1
            or type(signal.last_signal) is not int or signal.last_signal not in (0,1)
            or type(signal.prior_signal) is not int or signal.prior_signal not in (0,1)
            or signal.regime not in ("Bull","Bear","Chop")
            or signal.action != classify_signal(signal.last_signal,signal.prior_signal,signal.regime)):
        raise LifecycleHold("HOLD: unverified/stale Daily observation")
    is_buy = signal.action == "buy" and signal.regime != "Bear"
    if (signal.is_new_daily_sol_buy is not is_buy
            or signal.status != ("NEW_SOL_BUY_REVIEW_ONLY_HOLD" if is_buy else "NO_NEW_SOL_DAILY_ENTRY_HOLD")
            or (signal.action == "buy" and not is_buy)):
        raise LifecycleHold("HOLD: inconsistent new BUY")
    return bar


def decide(signal, *, observed_at, now, state, exposure):
    """Strategy policy only; never authority. Actual position != model signal.

    A missed sell edge must not leave an owned long running: a verified zero
    desired position also proposes a close. No new long from hold_long.
    A flat observation with an active claim requires exact fill reconciliation.
    """
    bar = _validate_signal(signal, now=now, observed_at=observed_at)
    if state in ("ENTRY_CLAIMED","EXIT_CLAIMED","MODEL_WIRE_CLAIMED","MODEL_CLOSE_ACK_OBSERVED","HALTED"):
        action = "HOLD_UNCERTAIN_NO_RETRY"
    elif state == "IDLE" and exposure == "FLAT_VERIFIED":
        action = "NEW_LONG_REVIEW" if signal.is_new_daily_sol_buy else "STAY_FLAT"
    elif state == "WATCHING" and exposure == "PROTECTED_BRACKET_OBSERVED":
        action = "MODEL_EXIT_REVIEW" if signal.last_signal == 0 else "KEEP_PROTECTED_LONG"
    elif state == "WATCHING" and exposure == "FLAT_RECONCILE":
        action = "RECONCILE_EXIT_BEFORE_NEW_ENTRY"
    else:
        action = "HOLD_UNEXPECTED_EXPOSURE"
    return Decision(action,bar)


def observe_owned(attempt, response, *, observe=automatic.observe_once, budget=automatic._bounded):
    """Independently verify exact position and both existing protective IDs."""
    bundle, _ = exits._prepared(attempt)
    plan = trial.TrialPlan(**attempt["plan"])
    trial._validate_plan(plan,plan.expires-trial.TTL)
    ack.decode_trial_ack(response,bundle)
    with budget(automatic.READ_BUDGET):
        state = observe(bundle,response)
    if state not in ("PROTECTED_BRACKET_OBSERVED","FLAT_RECONCILE"):
        raise LifecycleHold("HOLD: exact exposure not verified")
    return state


class ReviewJournal:
    """Exclusive append-only review records in a separate private directory.

    Only tests/explicit review callers create this folder. No automatic
    reinitialisation if missing. The file sequence/hash chain detects partial
    writes and ordinary corruption, NOT privileged tampering or rollback.
    A future operational release needs an external durable identity binding.
    """
    def __init__(self, path, *, create=False):
        self.path = Path(path)
        if self.path.name != STATE_NAME:
            raise LifecycleHold("HOLD: wrong new review journal directory")
        if type(create) is not bool:
            raise LifecycleHold("HOLD: invalid initialization mode")
        if create:
            self.path.mkdir(mode=0o700,exist_ok=False)
        self.fd = os.open(self.path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
        self._poisoned = False
        try:
            s = os.fstat(self.fd)
            if s.st_uid != os.getuid() or stat.S_IMODE(s.st_mode) != 0o700:
                raise LifecycleHold("HOLD: directory is not private")
            fcntl.flock(self.fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            if create:
                self._events = []
                self._append("INITIALIZED",{"scope":SCOPE})
                parent = os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
                try: os.fsync(parent)
                finally: os.close(parent)
            else:
                self._events = self._load()
            self._replay()
        except BaseException:
            os.close(self.fd)
            raise

    def __enter__(self): return self
    def __exit__(self,*_): os.close(self.fd)

    def _load(self):
        names = sorted(os.listdir(self.fd))
        if not 1 <= len(names) <= MAX_EVENTS:
            raise LifecycleHold("HOLD: missing/excessive review history")
        prev = "0"*64
        result=[]
        for i,name in enumerate(names,1):
            if name != f"{i:08d}.json":
                raise LifecycleHold("HOLD: missing/unexpected history record")
            value = exits._read_record(self.fd,name)
            if (type(value) is not dict or set(value)!={"index","previous","kind","payload","sha256"}
                    or type(value["index"]) is not int or value["index"]!=i
                    or value["previous"]!=prev):
                raise LifecycleHold("HOLD: broken event sequence")
            core = {k:v for k,v in value.items() if k!="sha256"}
            if trial._digest(core)!=value["sha256"]:
                raise LifecycleHold("HOLD: altered journal record")
            result.append(value); prev=value["sha256"]
        return result

    def _append(self,kind,payload):
        if self._poisoned:
            raise LifecycleHold("HOLD: journal write outcome uncertain; reopen for review")
        i=len(self._events)+1
        if i>MAX_EVENTS:
            raise LifecycleHold("HOLD: journal event limit")
        prev=self._events[-1]["sha256"] if self._events else "0"*64
        core={"index":i,"previous":prev,"kind":kind,"payload":payload}
        record={**core,"sha256":trial._digest(core)}
        raw=trial._canonical(record)
        if not 0<len(raw)<=MAX_BYTES:
            raise LifecycleHold("HOLD: oversized event")
        try:
            fd=os.open(f"{i:08d}.json",os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600,dir_fd=self.fd)
            with os.fdopen(fd,"wb") as stream:
                stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.fsync(self.fd)
            self._events.append(json.loads(raw))
            self._replay()
        except BaseException:
            self._poisoned=True
            raise

    def _replay(self):
        """Derive state from the entire preserved history, not a mutable flag."""
        state=None; bar=None; attempt=None; response=None; exit_bar=None
        exit_claim=None; intent=None; close_action=None; close_response=None
        for e in self._events:
            k,p=e["kind"],e["payload"]
            if k=="INITIALIZED" and state is None and p=={"scope":SCOPE}:
                state="IDLE"
            elif k=="ENTRY_REVIEW_CLAIMED" and state=="IDLE":
                candidate=p["bar"]
                signal=model.DailySolObservation(**p["signal"])
                if _validate_signal(signal,now=p["now"],observed_at=p["observed_at"])!=candidate or not signal.is_new_daily_sol_buy:
                    raise LifecycleHold("HOLD: missing exact claimed model BUY")
                if bar is not None and candidate<=bar:
                    raise LifecycleHold("HOLD: replayed entry bar")
                if datetime.fromisoformat(candidate).date().isoformat()!=candidate:
                    raise LifecycleHold("HOLD: invalid entry bar")
                attempt=p["attempt"]; bundle,_=exits._prepared(attempt)
                plan=trial.TrialPlan(**attempt["plan"])
                trial._validate_plan(plan,plan.expires-trial.TTL)
                if _bar(plan.expires-trial.TTL)!=candidate or not (plan.expires-trial.TTL<=p["now"]<plan.expires):
                    raise LifecycleHold("HOLD: plan does not match claimed bar")
                bar=candidate; response=None; exit_bar=None; state="ENTRY_CLAIMED"
                exit_claim=None;intent=None;close_action=None;close_response=None
            elif k=="ENTRY_ACK_OBSERVED" and state=="ENTRY_CLAIMED":
                if p["plan_sha256"]!=attempt["approval_sha256"]:
                    raise LifecycleHold("HOLD: entry ACK bound to different claim")
                bundle,_=exits._prepared(attempt);response=p["response"]
                ack.decode_trial_ack(response,bundle)
                state="WATCHING"
            elif k=="MODEL_EXIT_REVIEW_CLAIMED" and state=="WATCHING":
                signal=model.DailySolObservation(**p["signal"])
                if (_validate_signal(signal,now=p["now"],observed_at=p["observed_at"])!=p["bar"]
                        or signal.last_signal!=0 or p["plan_sha256"]!=attempt["approval_sha256"] or p["bar"]<bar):
                    raise LifecycleHold("HOLD: exit review bound to wrong entry")
                exit_bar=p["bar"];exit_claim=p;state="EXIT_CLAIMED"
            elif k=="MODEL_CLOSE_WIRE_REVIEW_CLAIMED" and state=="EXIT_CLAIMED":
                plan=trial.TrialPlan(**attempt["plan"])
                intent=close.CloseIntent(**p["intent"]);close_action=p["action"]
                close.validate_close_wire(plan,intent,close_action)
                if (intent.entry_sha256!=attempt["approval_sha256"] or intent.bar_utc!=exit_bar
                        or not exit_claim["now"]*1000<=intent.nonce_ms
                        or not 0<=intent.nonce_ms//1000-exit_claim["observed_at"]<=MAX_SIGNAL_AGE_S):
                    raise LifecycleHold("HOLD: model wire not bound to fresh recorded exit")
                state="MODEL_WIRE_CLAIMED"
            elif k=="MODEL_CLOSE_ACK_REVIEW_OBSERVED" and state=="MODEL_WIRE_CLAIMED":
                if p["intent_sha256"]!=trial._digest(asdict(intent)):
                    raise LifecycleHold("HOLD: model ACK for different intent")
                close_response=p["response"]
                close.decode_close_ack(trial.TrialPlan(**attempt["plan"]),intent,close_response)
                state="MODEL_CLOSE_ACK_OBSERVED"
            elif (k=="PROTECTIVE_TERMINAL_CROSSCHECK_REVIEW" and state in ("WATCHING","EXIT_CLAIMED")
                  or k=="MODEL_TERMINAL_CROSSCHECK_REVIEW" and state=="MODEL_CLOSE_ACK_OBSERVED"):
                if p["plan_sha256"]!=attempt["approval_sha256"]:
                    raise LifecycleHold("HOLD: terminal cross-check for wrong claim")
                model_exit=k=="MODEL_TERMINAL_CROSSCHECK_REVIEW"
                proof=self._verify_crosschecked(attempt,response,p["evidence"],p["now_ms"],
                    intent=intent if model_exit else None,action=close_action if model_exit else None,
                    close_response=close_response if model_exit else None)
                terminal_bar=_bar(p["now_ms"]//1000)
                if (asdict(proof)!=p["proof"] or p["bar"]!=terminal_bar
                        or terminal_bar<max(bar,exit_bar or bar)):
                    raise LifecycleHold("HOLD: inconsistent terminal cross-check")
                bar=terminal_bar;attempt=None;response=None;exit_bar=None;state="IDLE"
                exit_claim=None;intent=None;close_action=None;close_response=None
            elif k=="PROTECTIVE_EXIT_VERIFIED_REVIEW" and state in ("WATCHING","EXIT_CLAIMED"):
                if p["plan_sha256"]!=attempt["approval_sha256"]:
                    raise LifecycleHold("HOLD: terminal proof belongs to different claim")
                evidence=p["evidence"]
                proof=exits.reconcile_daily_protective(attempt,response,**evidence)
                if asdict(proof)!=p["proof"]:
                    raise LifecycleHold("HOLD: saved terminal proof differs")
                self._check_terminal(proof,attempt)
                # A terminal observation cannot enable another entry in the
                # same completed candle, even if a model BUY still persists.
                terminal_bar=p["bar"]
                if (_bar(p["now"])!=terminal_bar or type(evidence["end_ms"]) is not int
                        or not 0<=p["now"]*1000-evidence["end_ms"]<=MAX_SIGNAL_AGE_S*1000):
                    raise LifecycleHold("HOLD: stale saved terminal evidence")
                if datetime.fromisoformat(terminal_bar).date().isoformat()!=terminal_bar or terminal_bar<max(bar,exit_bar or bar):
                    raise LifecycleHold("HOLD: inconsistent terminal bar")
                bar=terminal_bar;attempt=None;response=None;exit_bar=None;state="IDLE"
                exit_claim=None;intent=None;close_action=None;close_response=None
            elif k=="HALT" and state not in (None,"HALTED") and set(p)=={"reason"}:
                state="HALTED"
            else:
                raise LifecycleHold("HOLD: invalid journal transition")
        if state is None: raise LifecycleHold("HOLD: missing initialization")
        self.state=state;self.last_bar=bar;self.attempt=attempt;self.response=response
        self.exit_claim=exit_claim;self.close_intent=intent;self.close_action=close_action;self.close_response=close_response

    @staticmethod
    def _check_terminal(proof,attempt,*,model_exit=False):
        allowed={close.MODEL_RESULT} if model_exit else automatic.EXIT_RESULTS
        if (type(proof) is not exits.ExitReview or proof.result not in allowed
                or proof.exit_quantity!=attempt["plan"]["quantity"]
                or proof.positions!=0 or proof.open_orders!=0
                or proof.may_trade is not False or proof.may_close is not False
                or proof.status!="REVIEW_ONLY_HOLD"):
            raise LifecycleHold("HOLD: only exact independently verified exit can retire claim")

    def claim_entry_review(self, *, signal, observed_at, now, plan, action, flat_check):
        decision=decide(signal,observed_at=observed_at,now=now,state=self.state,
                        exposure="FLAT_VERIFIED" if flat_check() is True else "UNKNOWN")
        if decision.action!="NEW_LONG_REVIEW" or (self.last_bar is not None and decision.bar_utc<=self.last_bar):
            raise LifecycleHold("HOLD: no fresh unconsumed entry review")
        trial._validate_plan(plan,now)
        trial._validate_wire(plan,action)
        if _bar(plan.expires-trial.TTL)!=decision.bar_utc:
            raise LifecycleHold("HOLD: plan crosses completed-bar boundary")
        attempt={"plan":asdict(plan),"action":action,"scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY",
                 "approval_sha256":trial._digest(asdict(plan))}
        exits._prepared(attempt)
        self._append("ENTRY_REVIEW_CLAIMED",{"bar":decision.bar_utc,"attempt":attempt,"signal":asdict(signal),"now":now,"observed_at":observed_at})
        return decision

    def record_entry_ack_review(self,response):
        if self.state!="ENTRY_CLAIMED":
            raise LifecycleHold("HOLD: no pending entry review claim")
        bundle,_=exits._prepared(self.attempt)
        ack.decode_trial_ack(response,bundle)
        self._append("ENTRY_ACK_OBSERVED",{"plan_sha256":self.attempt["approval_sha256"],"response":response})

    def claim_model_exit_review(self, *, signal, observed_at, now, observer=observe_owned):
        if self.state!="WATCHING":
            raise LifecycleHold("HOLD: no owned protected claim")
        exposure=observer(self.attempt,self.response)
        decision=decide(signal,observed_at=observed_at,now=now,state=self.state,exposure=exposure)
        if decision.action!="MODEL_EXIT_REVIEW":
            raise LifecycleHold("HOLD: no model exit of exact protected long")
        self._append("MODEL_EXIT_REVIEW_CLAIMED",{"bar":decision.bar_utc,"plan_sha256":self.attempt["approval_sha256"],"signal":asdict(signal),"now":now,"observed_at":observed_at})
        return decision

    def prepare_model_close_review(self, *, clock=time.time, observer=observe_owned,
                                   quote=close.read_close_quote, budget=automatic._bounded):
        """One inert, quote-bound model close wire claim; no send or retry."""
        if self.state!="EXIT_CLAIMED" or self.exit_claim is None:
            raise LifecycleHold("HOLD: no fresh model exit review")
        original=self.exit_claim
        start=int(clock())
        signal=model.DailySolObservation(**original["signal"])
        _validate_signal(signal,now=start,observed_at=original["observed_at"])
        if observer(self.attempt,self.response)!="PROTECTED_BRACKET_OBSERVED":
            raise LifecycleHold("HOLD: exact long no longer independently protected")
        with budget(close.READ_BUDGET):
            mid,decimals,asset=quote()
        now_ms=int(clock()*1000)
        if now_ms<max(start,original["now"])*1000:
            raise LifecycleHold("HOLD: clock moved backwards")
        bar=_validate_signal(signal,now=now_ms//1000,observed_at=original["observed_at"])
        if signal.last_signal!=0 or bar!=original["bar"]:
            raise LifecycleHold("HOLD: model exit no longer fresh")
        plan=trial.TrialPlan(**self.attempt["plan"])
        intent=close.build_close(plan,bar_utc=bar,reference=mid,decimals=decimals,
                                 asset=asset,now_ms=now_ms)
        action=close.close_wire(plan,intent)
        self._append("MODEL_CLOSE_WIRE_REVIEW_CLAIMED",{"intent":asdict(intent),"action":action})
        return intent,action

    def record_model_close_ack_review(self,response):
        if self.state!="MODEL_WIRE_CLAIMED":
            raise LifecycleHold("HOLD: no pending model close wire claim")
        plan=trial.TrialPlan(**self.attempt["plan"])
        close.decode_close_ack(plan,self.close_intent,response)
        self._append("MODEL_CLOSE_ACK_REVIEW_OBSERVED",{
            "intent_sha256":trial._digest(asdict(self.close_intent)),"response":response})

    @staticmethod
    def _verify_crosschecked(attempt,response,evidence,now_ms,*,intent=None,action=None,close_response=None):
        required={"children","fills","before","after","end_ms","timed_history","recent_history"}
        if intent is not None:required.add("close_status")
        if type(evidence) is not dict or set(evidence)!=required:
            raise LifecycleHold("HOLD: incomplete terminal cross-check data")
        _,start=exits._prepared(attempt);end=evidence["end_ms"]
        if type(now_ms) is not int or type(end) is not int or not 0<=now_ms-end<=close.READ_BUDGET*1000:
            raise LifecycleHold("HOLD: stale terminal cross-check")
        fills=close.corroborate_history(start,end,evidence["timed_history"],evidence["recent_history"])
        if evidence["fills"]!=fills:
            raise LifecycleHold("HOLD: saved fills differ from corroborated history")
        base={k:evidence[k] for k in ("children","fills","before","after","end_ms")}
        if intent is None:
            proof=exits.reconcile_daily_protective(attempt,response,**base)
        else:
            proof=close.reconcile_model_close(attempt,response,intent=intent,action=action,
                close_response=close_response,close_status=evidence["close_status"],**base)
        ReviewJournal._check_terminal(proof,attempt,model_exit=intent is not None)
        return proof

    def reconcile_terminal_live_review(self, *, clock=time.time, collect=close.collect_terminal):
        """Default collector reads fixed Testnet /info; never signs or sends."""
        if self.state not in ("WATCHING","EXIT_CLAIMED","MODEL_CLOSE_ACK_OBSERVED"):
            raise LifecycleHold("HOLD: unknown claim/ACK, cannot retire")
        model_exit=self.state=="MODEL_CLOSE_ACK_OBSERVED"
        intent=self.close_intent if model_exit else None
        action=self.close_action if model_exit else None
        response=self.close_response if model_exit else None
        supplied,evidence=collect(self.attempt,self.response,intent=intent,action=action,close_response=response)
        now_ms=int(clock()*1000)
        proof=self._verify_crosschecked(self.attempt,self.response,evidence,now_ms,
            intent=intent,action=action,close_response=response)
        if supplied!=proof:
            raise LifecycleHold("HOLD: inconsistent collector result")
        self._append("MODEL_TERMINAL_CROSSCHECK_REVIEW" if model_exit else "PROTECTIVE_TERMINAL_CROSSCHECK_REVIEW",
            {"bar":_bar(now_ms//1000),"now_ms":now_ms,"plan_sha256":self.attempt["approval_sha256"],
             "evidence":evidence,"proof":asdict(proof)})
        return proof

    def reconcile_protective_exit_review(self, *, now, children, fills, before, after, end_ms):
        if self.state not in ("WATCHING","EXIT_CLAIMED"):
            raise LifecycleHold("HOLD: no acknowledged claim")
        if type(end_ms) is not int or not 0<=now*1000-end_ms<=MAX_SIGNAL_AGE_S*1000:
            raise LifecycleHold("HOLD: stale terminal evidence")
        # Separate bounded multi-day fixture verification, not the existing
        # short supervised proof. A production reader must prove completeness.
        evidence={"children":children,"fills":fills,"before":before,"after":after,"end_ms":end_ms}
        proof=exits.reconcile_daily_protective(self.attempt,self.response,**evidence)
        self._check_terminal(proof,self.attempt)
        self._append("PROTECTIVE_EXIT_VERIFIED_REVIEW",{"bar":_bar(now),"now":now,
            "plan_sha256":self.attempt["approval_sha256"],"proof":asdict(proof),"evidence":evidence})
        return proof

    def halt(self,reason):
        if self.state=="HALTED" or reason not in ("UNKNOWN_ACK","MISSING_PROTECTION","FOREIGN_EXPOSURE","UNCERTAIN_EXIT","READ_FAILED"):
            raise LifecycleHold("HOLD: invalid halt event")
        self._append("HALT",{"reason":reason})
