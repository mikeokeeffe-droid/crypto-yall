"""Held operator candidate for a third, distinct virtual SOL Testnet trial.

The preview-only module and both earlier consumed attempts remain unchanged.
One exact interactive approval, one exclusive durable claim, at most one
Testnet exchange request. The foreground monitor cannot close or cancel.
No strategy, scheduler, mainnet, or original watchdog release.
"""
import argparse
from dataclasses import asdict
from decimal import Decimal
import importlib.metadata
import json
import os
from pathlib import Path
import pwd
import secrets
import stat
import sys
import time

from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review import supervised_sol_near_exit_trial as near
from testnet_paper_review import supervised_trial_exit_review as exits

# Must remain held until a separate reviewed interactive operator release.
REVIEW_HOLD = True
TRIAL_DIR = near.TRIAL_DIR


def _check_holds():
    if (near.REVIEW_HOLD is not True or automatic.REVIEW_HOLD is not True
            or os.path.lexists(TRIAL_DIR)):
        raise trial.TrialHold("HOLD: other sender or third trial already consumed")
    automatic._original_senders_held()


def _validate(plan, now):
    if (type(plan) is not trial.TrialPlan or type(now) is not int
            or type(plan.expires) is not int or not 0 < plan.expires-now <= trial.TTL):
        raise trial.TrialHold("HOLD: closer plan approval expired")
    expected = near.build_plan(mid=plan.reference, decimals=plan.decimals,
        asset=plan.asset, manifest=plan.manifest, now=plan.expires-trial.TTL,
        request_id=plan.request_id)
    if expected != plan:
        raise trial.TrialHold("HOLD: closer plan altered")


def _fresh(plan, snapshot, now):
    _validate(plan, now)
    mid, decimals, asset = snapshot
    value = Decimal(mid)
    if (type(decimals) is not int or decimals != plan.decimals
            or type(asset) is not int or asset != plan.asset
            or not value.is_finite() or value <= 0
            or abs(value/Decimal(plan.reference)-1) > trial.MAX_DRIFT
            or not Decimal(plan.stop) < value < Decimal(plan.take)
            or value > Decimal(plan.entry)):
        raise trial.TrialHold("HOLD: closer fixture moved; no submission")


def _second_digest():
    return trial._digest(automatic._read_this_attempt())


def _prior_proofs():
    first = automatic._prior_verified(now_ms=int(time.time()*1000))
    second = _second_digest()
    cleanup = near.review_prior_cleanup(now_ms=int(time.time()*1000))
    if _second_digest() != second:
        raise trial.TrialHold("HOLD: second trial evidence changed")
    return (first,second),cleanup


def _check_prior_digests(proofs):
    if (trial._digest(exits.read_prior_trial()), _second_digest()) != proofs:
        raise trial.TrialHold("HOLD: prior evidence changed")


def _submit(*,plan,action,wallet,sign,post,clock):
    """Separate, exact closer-policy submission; original validator untouched."""
    if REVIEW_HOLD is not False:
        raise trial.TrialHold("HOLD: third trial not released")
    _validate(plan,int(clock()))
    trial._validate_wire(plan,action)
    if wallet.address.lower()!=trial.AGENT_ADDRESS.lower() or plan.endpoint!=trial.TESTNET_ENDPOINT:
        raise trial.TrialHold("HOLD: wrong Testnet signer or endpoint")
    # Exclusive durable claim precedes signing; even an interrupted send is consumed.
    trial._claim(TRIAL_DIR,plan,action)
    nonce=int(clock()*1000)
    expiry=min(nonce+10000,plan.expires*1000)
    if expiry<=nonce:
        raise trial.TrialHold("HOLD: expired after claim; no retry")
    signature=sign(wallet,action,None,nonce,expiry,False)
    response=post({"action":action,"nonce":nonce,"signature":signature,
                   "vaultAddress":None,"expiresAfter":expiry})
    trial._write_once(TRIAL_DIR,"response.json",response)
    return response


def _read_this_attempt():
    fd=os.open(TRIAL_DIR, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
            raise trial.TrialHold("HOLD: unsafe third trial directory")
        return (exits._read_record(fd,"attempt.json"),exits._read_record(fd,"response.json"))
    finally:
        os.close(fd)


def _review_this(*,cleanup_only):
    with automatic._bounded(automatic.TERMINAL_BUDGET):
        result=exits.review_once(*_read_this_attempt(),now_ms=int(time.time()*1000),
                                 cleanup_only=cleanup_only)
    print(json.dumps(asdict(result),sort_keys=True),flush=True)
    return 0


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held third distinct one-shot virtual Testnet closer-trigger trial")
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--supervised-execute",action="store_true")
    modes.add_argument("--review-consumed-trial",action="store_true")
    modes.add_argument("--review-manual-cleanup",action="store_true")
    args=parser.parse_args(argv)
    try:
        if os.getuid()==0 or os.getuid()!=pwd.getpwnam("testadmin").pw_uid:
            raise trial.TrialHold("HOLD: dedicated unprivileged user required")
        if not args.supervised_execute:
            return _review_this(cleanup_only=args.review_manual_cleanup)
        if (REVIEW_HOLD is not False or not (sys.stdin.isatty() and sys.stdout.isatty())):
            raise trial.TrialHold("HOLD: third trial unreleased or not interactive")
        _check_holds()
        if importlib.metadata.version("hyperliquid-python-sdk")!=trial.SDK_VERSION_REVIEWED:
            raise trial.TrialHold("HOLD: pinned SDK required")
        root=Path(__file__).resolve().parents[1]
        manifest=trial._measure(root,owner=0)
        proofs,cleanup=_prior_proofs()
        with automatic._bounded(automatic.TERMINAL_BUDGET):
            mid,decimals,asset=trial._snapshot()
        plan=near.build_plan(mid=mid,decimals=decimals,asset=asset,manifest=manifest,
                            now=int(time.time()),request_id=secrets.token_hex(16))
        action=trial._wire(plan)
        identity=trial._digest(asdict(plan))
        print(json.dumps({"plan":asdict(plan),"sha256":identity,
            "prior_cleanup":asdict(cleanup),
            "scope":"THIRD_DISTINCT_SUPERVISED_TESTNET_NEAR_EXIT_VIRTUAL_ONLY",
            "supervision_deadline_ms":(plan.expires-trial.TTL)*1000+exits.WINDOW_MS},
            sort_keys=True,indent=2),flush=True)
        phrase="TESTNET NEAR EXIT SOL "+identity[:12]
        print("Virtual funds only. Keep the Testnet UI open and supervised for at most 30 minutes from plan creation.")
        print("Confirm all other senders/agents are idle and manual close/cancel is available.")
        print("No guaranteed fill, no automatic rescue, no retry; original watchdog unresolved.")
        if input("Approve this exact fresh separate plan: type "+phrase+"\n")!=phrase:
            raise trial.TrialHold("HOLD: exact approval not provided")
        _check_holds()
        _check_prior_digests(proofs)
        with automatic._bounded(automatic.TERMINAL_BUDGET):
            _fresh(plan,trial._snapshot(),int(time.time()))
        if trial._measure(root,owner=0)!=plan.manifest:
            raise trial.TrialHold("HOLD: reviewed package changed")
        wallet=trial.load_local_agent()
        from hyperliquid.utils.signing import sign_l1_action
        with automatic._bounded(automatic.SUBMIT_BUDGET):
            response=_submit(plan=plan,action=action,wallet=wallet,sign=sign_l1_action,
                             post=trial._post,clock=time.time)
        del wallet
        attempt,saved=_read_this_attempt()
        if attempt.get("approval_sha256")!=identity or trial._digest(response)!=trial._digest(saved):
            raise trial.TrialHold("HOLD: saved third evidence differs")
        result=automatic.monitor(attempt,saved)
        trial._write_once(TRIAL_DIR,"observation.json",asdict(result))
        print(json.dumps(asdict(result),sort_keys=True),flush=True)
        return 0 if result.result in automatic.EXIT_RESULTS else 3
    except (Exception,KeyboardInterrupt):
        if os.path.lexists(TRIAL_DIR):
            print("HOLD: third attempt consumed or outcome uncertain. Inspect Testnet UI; manually close/cancel as needed. NEVER RETRY.",flush=True)
        else:
            print("HOLD: third trial preconditions or approval not met; no new attempt recorded.",flush=True)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
