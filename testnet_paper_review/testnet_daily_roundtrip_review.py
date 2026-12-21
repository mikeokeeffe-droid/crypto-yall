"""Signal-to-transport review, scheduled READ ONLY, never an order sender.

Use the real pinned original Daily SOL model on a completed UTC bar.
Only a genuine new BUY can generate the same *indicative* size and bracket
shape as the verified virtual transport fixture. No timed exit is used as
a Daily strategy rule. No keys, signer, exchange POST, activation, or
existing journal writes. A separate immutable per-bar review receipt is
the only optional state change. Original incident/automation remain held.
"""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import stat
import time

from signal_utils import classify_signal
from testnet_paper_review import read_only_original_daily_sol_signal as model
from testnet_paper_review import supervised_sol_timed_roundtrip as timed
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review.testnet_one_shot_operator_preview import preview_side
from testnet_paper_review.daily_testnet_signal_adapter import review_daily_signal

STATE_DIR = Path("/var/lib/crypto-yall-daily-roundtrip-review")
SCOPE = "DAILY_SOL_SIGNAL_TO_TESTNET_BRACKET_REVIEW_ONLY"
MAX_MODEL_SECONDS = 600


class ReviewHold(RuntimeError):
    pass


def _utc_day(now):
    if type(now) not in (int,float) or not math.isfinite(now):
        raise ReviewHold("HOLD: invalid UTC time")
    return datetime.fromtimestamp(now,timezone.utc).date()


def _previous_bar(now):
    return (_utc_day(now)-timedelta(days=1)).isoformat()


def _prior_timed_proof(now_ms):
    if timed.REVIEW_HOLD is not True:
        raise ReviewHold("HOLD: previously consumed timed sender not held")
    return timed._terminal_review(sent_close=True,now_ms=now_ms)


def _check_proof(proof):
    if (type(proof) is not exits.ExitReview or proof.result!=timed.TIMED_RESULT
            or proof.positions!=0 or proof.open_orders!=0
            or proof.may_trade is not False or proof.may_close is not False
            or proof.status!="REVIEW_ONLY_HOLD"
            or not Decimal(0)<Decimal(proof.exit_quantity)):
        raise ReviewHold("HOLD: prior exact timed exit or current account flatness not proven")


def _make_preview(mid,decimals,asset):
    if type(asset) is not int or not 0<=asset<10000:
        raise ReviewHold("HOLD: invalid SOL metadata")
    v=preview_side(direction="long",mid=Decimal(mid),decimals=decimals)
    tp=Decimal(v.indicative_take_profit_trigger);sl=Decimal(v.indicative_stop_loss_trigger)
    entry=Decimal(v.indicative_entry_limit)
    take_limit=trial._price(tp*(1-trial.EXIT_LIMIT_BUFFER),decimals=6-decimals,round_up=False)
    stop_limit=trial._price(sl*(1-trial.EXIT_LIMIT_BUFFER),decimals=6-decimals,round_up=False)
    if not (0<Decimal(stop_limit)<sl<Decimal(mid)<=entry<tp
            and 0<Decimal(take_limit)<tp
            and 12<=Decimal(v.worst_case_entry_notional_usdc)<=20):
        raise ReviewHold("HOLD: indicative bracket outside virtual bounds")
    return {"symbol":"SOL","direction":"long","leverage":1,
            "quantity":v.size_sol,"entry_limit":v.indicative_entry_limit,
            "planned_notional_usdc":v.worst_case_entry_notional_usdc,
            "reference":str(mid),"take_trigger":str(tp),"stop_trigger":str(sl),
            "take_limit":take_limit,"stop_limit":stop_limit,
            "endpoint":trial.TESTNET_ENDPOINT,"size_decimals":decimals,"asset":asset,
            "note":"Indicative only; no timed-close policy is part of the Daily strategy."}


@dataclass(frozen=True)
class ReviewReceipt:
    bar_utc: str
    observed_at_s: int
    prior_transport: dict
    signal: dict
    decision: str
    preview: dict|None
    status: str = "REVIEW_ONLY_HOLD"
    scope: str = SCOPE
    may_trade: bool = False
    may_close: bool = False


def review_once(*,reader=model.run_readonly_model,proof_reader=_prior_timed_proof,
                snapshot=trial._snapshot,source_check=model.verify_readonly_daily_model_sources,
                clock=time.time,budget=automatic._bounded):
    began=clock();bar=_previous_bar(began)
    if source_check() is not True:
        raise ReviewHold("HOLD: pinned model source unverified")
    observation=reader()
    finish=clock()
    if not 0<=finish-began<=MAX_MODEL_SECONDS or _previous_bar(finish)!=bar:
        raise ReviewHold("HOLD: stale or crossed UTC model computation")
    if source_check() is not True:
        raise ReviewHold("HOLD: model sources changed")
    if (type(observation) is not model.DailySolObservation
            or observation.ticker!="SOL-USD" or observation.daily_bar_utc!=bar
            or observation.may_send is not False or observation.original_daily_source_verified is not True
            or type(observation.trial_leverage) is not int or observation.trial_leverage!=1
            or type(observation.last_signal) is not int or observation.last_signal not in (0,1)
            or type(observation.prior_signal) is not int or observation.prior_signal not in (0,1)
            or observation.regime not in ("Bull","Bear","Chop")
            or observation.action!=classify_signal(observation.last_signal,observation.prior_signal,observation.regime)):
        raise ReviewHold("HOLD: wrong or unverified Daily observation")
    is_buy=(observation.action=="buy" and observation.last_signal==1
            and observation.prior_signal==0 and observation.regime!="Bear")
    if (observation.is_new_daily_sol_buy is not is_buy
            or observation.status!=("NEW_SOL_BUY_REVIEW_ONLY_HOLD" if is_buy else "NO_NEW_SOL_DAILY_ENTRY_HOLD")
            or (observation.action=="buy" and not is_buy)):
        raise ReviewHold("HOLD: inconsistent new BUY decision")
    proof=proof_reader(int(clock()*1000))
    _check_proof(proof)
    preview=None
    if is_buy:
        observed=int(clock())
        if _previous_bar(observed)!=bar:
            raise ReviewHold("HOLD: completed Daily candle changed")
        bar_started=int(datetime.fromisoformat(bar).replace(tzinfo=timezone.utc).timestamp())
        legacy=float(observation.legacy_leverage)
        if not math.isfinite(legacy) or legacy<0:
            raise ReviewHold("HOLD: invalid Daily model leverage")
        candidate=review_daily_signal(ticker=observation.ticker,last_signal=observation.last_signal,
            prior_signal=observation.prior_signal,regime=observation.regime,action=observation.action,
            bar_started_at_s=bar_started,observed_at_s=observed,now_s=observed,
            legacy_leverage=max(legacy,1.0))
        if candidate.may_submit or candidate.trial_leverage!=1 or candidate.bar_id!=bar:
            raise ReviewHold("HOLD: invalid Daily review candidate")
        with budget(automatic.TERMINAL_BUDGET):
            mid,decimals,asset=snapshot()
        preview=_make_preview(mid,decimals,asset)
    ended=int(clock())
    if _previous_bar(ended)!=bar:
        raise ReviewHold("HOLD: completed Daily candle changed")
    return ReviewReceipt(bar,ended,asdict(proof),asdict(observation),
        "FRESH_DAILY_SOL_BUY_PREVIEW_ONLY" if is_buy else "NO_NEW_DAILY_SOL_BUY",
        preview)


def _receipt_path(bar):
    # Filename is restricted to a completed ISO calendar day.
    if datetime.fromisoformat(bar).date().isoformat()!=bar:
        raise ReviewHold("HOLD: invalid review receipt day")
    st=STATE_DIR.lstat()
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid()
            or stat.S_IMODE(st.st_mode)!=0o700):
        raise ReviewHold("HOLD: review state directory not private")
    return STATE_DIR/(bar+".json")


def _record_once(receipt):
    if (type(receipt) is not ReviewReceipt or receipt.may_trade is not False
            or receipt.may_close is not False or receipt.status!="REVIEW_ONLY_HOLD"
            or receipt.scope!=SCOPE):
        raise ReviewHold("HOLD: not a read-only receipt")
    path=_receipt_path(receipt.bar_utc)
    raw=json.dumps(asdict(receipt),sort_keys=True,allow_nan=False).encode("ascii")
    fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(raw);stream.flush();os.fsync(stream.fileno())
    fd=os.open(STATE_DIR,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held Daily SOL automatic review; NO trading authority")
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--read-only-review",action="store_true")
    modes.add_argument("--scheduled-review",action="store_true")
    args=parser.parse_args(argv)
    try:
        if os.getuid()==0:
            raise ReviewHold("HOLD: unprivileged user required")
        if args.scheduled_review:
            bar=_previous_bar(time.time())
            if os.path.lexists(_receipt_path(bar)):
                print(json.dumps({"bar_utc":bar,"status":"ALREADY_REVIEWED_HOLD",
                                  "may_trade":False,"may_close":False}),flush=True)
                return 0
        result=review_once()
        if args.scheduled_review:
            _record_once(result)
        print(json.dumps(asdict(result),sort_keys=True,indent=2),flush=True)
        return 0
    except Exception as exc:
        # Never dump raw transport or strategy exception text.
        print("HOLD: Daily SOL review incomplete ("+type(exc).__name__+"); no trade.",flush=True)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
