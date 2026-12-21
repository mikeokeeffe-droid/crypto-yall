"""Third distinct virtual SOL fixture: read-only preview and prior cleanup.

No execution mode, approval prompt, signer, exchange POST, or journal writes.
The first two consumed attempts remain preserved. A future release needs
separate review and operator approval; this module cannot authorize a trade.
"""
import argparse
from dataclasses import asdict, replace
from decimal import Decimal
import importlib.metadata
import json
import os
from pathlib import Path
import pwd
import secrets
import time

from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review import supervised_trial_exit_review as exits

REVIEW_HOLD = True
TRIAL_DIR = Path("/home/testadmin/crypto-yall-supervised-near-exit-trial-20261221")
TAKE_DISTANCE = Decimal("0.006")
STOP_DISTANCE = Decimal("0.004")


def build_plan(**kwargs):
    """Closer triggers for a transport fixture, not a trading signal."""
    plan = trial.build_plan(**kwargs)
    ref = Decimal(plan.reference)
    take = trial._price(ref*(1+TAKE_DISTANCE), decimals=6-plan.decimals, round_up=True)
    stop = trial._price(ref*(1-STOP_DISTANCE), decimals=6-plan.decimals, round_up=False)
    take_limit = trial._price(Decimal(take)*(1-trial.EXIT_LIMIT_BUFFER),
                              decimals=6-plan.decimals, round_up=False)
    stop_limit = trial._price(Decimal(stop)*(1-trial.EXIT_LIMIT_BUFFER),
                              decimals=6-plan.decimals, round_up=False)
    if not (0 < Decimal(stop_limit) < Decimal(stop) < ref <= Decimal(plan.entry)
            < Decimal(take) and 0 < Decimal(take_limit) < Decimal(take)):
        raise trial.TrialHold("HOLD: closer trigger orientation invalid after rounding")
    return replace(plan, take=take, stop=stop, take_limit=take_limit, stop_limit=stop_limit)


def review_prior_cleanup(*, now_ms):
    saved = automatic._read_this_attempt()
    bundle, _ = exits._prepared(saved[0])
    with automatic._bounded(automatic.TERMINAL_BUDGET):
        result = exits.review_once(*saved, now_ms=now_ms, cleanup_only=True)
    if (type(result) is not exits.ExitReview or result.result != exits.CLEANUP_RESULT
            or result.status != "REVIEW_ONLY_HOLD"
            or result.positions != 0 or result.open_orders != 0
            or result.may_trade is not False or result.may_close is not False
            or exits._decimal(result.exit_quantity) != exits._decimal(bundle.orders[0]["sz"])):
        raise automatic.AutoExitHold("HOLD: second trial manual cleanup not proven")
    return result


def preview():
    if automatic.REVIEW_HOLD is not True or os.path.lexists(TRIAL_DIR):
        raise automatic.AutoExitHold("HOLD: prior sender or third trial state")
    automatic._original_senders_held()
    automatic._prior_verified(now_ms=int(time.time()*1000))
    cleanup = review_prior_cleanup(now_ms=int(time.time()*1000))
    if importlib.metadata.version("hyperliquid-python-sdk") != trial.SDK_VERSION_REVIEWED:
        raise automatic.AutoExitHold("HOLD: pinned SDK required")
    root = Path(__file__).resolve().parents[1]
    manifest = trial._measure(root,owner=0)
    with automatic._bounded(automatic.TERMINAL_BUDGET):
        mid, decimals, asset = trial._snapshot()
    plan = build_plan(mid=mid,decimals=decimals,asset=asset,manifest=manifest,
                      now=int(time.time()),request_id=secrets.token_hex(16))
    action = trial._wire(plan)
    trial._validate_wire(plan,action)
    return {"prior_cleanup":asdict(cleanup),"plan":asdict(plan),
            "sha256":trial._digest(asdict(plan)),
            "scope":"THIRD_DISTINCT_TESTNET_NEAR_EXIT_PREVIEW_ONLY",
            "may_trade":False,"may_close":False,"status":"REVIEW_ONLY_HOLD"}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only second-trial cleanup or third closer-trigger preview")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--review-prior-cleanup",action="store_true")
    modes.add_argument("--preview",action="store_true")
    args = parser.parse_args(argv)
    try:
        if os.getuid()==0 or os.getuid()!=pwd.getpwnam("testadmin").pw_uid:
            raise automatic.AutoExitHold("HOLD: dedicated unprivileged user required")
        result = asdict(review_prior_cleanup(now_ms=int(time.time()*1000))) if args.review_prior_cleanup else preview()
        print(json.dumps(result,sort_keys=True,indent=2),flush=True)
        print("HOLD: read-only review; no trade.",flush=True)
        return 0
    except Exception:
        print("HOLD: incomplete cleanup or preview; no trade authority.",flush=True)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
