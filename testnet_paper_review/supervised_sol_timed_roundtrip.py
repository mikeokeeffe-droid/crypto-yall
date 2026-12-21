"""One separately reviewed supervised virtual SOL Testnet timed round trip.

One exact approval covers a bracket entry and ONE conditional reduce-only IOC
close at least 60 seconds after receiving the entry ACK. No automatic retries,
unrelated position management, cancel-all, other symbols, strategy, or Mainnet.
Both transport attempts are persisted before signing. Actual fills and two
flat snapshots, not ACK alone, prove completion. Manual fallback on uncertainty.
"""
import argparse
from dataclasses import asdict, replace
import hashlib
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
from testnet_paper_review import supervised_sol_near_exit_operator_trial as near_operator
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import supervised_trial_ack_review as ack

# This separate virtual round-trip fixture alone is released for interactive approval.
REVIEW_HOLD = False
TRIAL_DIR = Path("/home/testadmin/crypto-yall-supervised-timed-roundtrip-20261221")
DELAY_SECONDS = 60
CLOSE_LATEST_SECONDS = 105
COMPLETE_LATEST_SECONDS = 150
POLL_SECONDS = 10
TIMED_RESULT = "TIMED_REDUCE_ONLY_CLOSE_FILL_VERIFIED"
OTHER_RESULT = "OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT"


def _check_holds(*, consumed=False):
    if (near_operator.REVIEW_HOLD is not True or near.REVIEW_HOLD is not True
            or automatic.REVIEW_HOLD is not True or os.path.lexists(near.TRIAL_DIR)
            or (not consumed and os.path.lexists(TRIAL_DIR))):
        raise trial.TrialHold("HOLD: other candidate or timed trial already consumed")
    automatic._original_senders_held()


def _policy(plan):
    identity=trial._digest(asdict(plan))
    return {"scope":"SOL_TESTNET_VIRTUAL_ONE_TIMED_CLOSE_NO_RETRY",
            "entry_plan_sha256":identity,"delay_seconds":DELAY_SECONDS,
            "latest_close_seconds":CLOSE_LATEST_SECONDS,
            "quantity":plan.quantity,"limit_floor":plan.stop_limit,
            "close_cloid":"0x"+hashlib.sha256((identity+":timed-close").encode("ascii")).hexdigest()[:32]}


def _approval(plan, policy):
    if policy != _policy(plan):
        raise trial.TrialHold("HOLD: timed policy changed")
    return trial._digest({"entry_plan":asdict(plan),"timed_close_policy":policy})


def _validate_close_wire(plan, policy, action):
    _approval(plan,policy)
    if (type(action) is not dict or list(action)!=["type","orders","grouping"]
            or action["type"]!="order" or action["grouping"]!="na"
            or type(action["orders"]) is not list or len(action["orders"])!=1):
        raise trial.TrialHold("HOLD: malformed timed close action")
    o=action["orders"][0]
    if (type(o) is not dict or list(o)!=["a","b","p","s","r","t","c"]
            or type(o["a"]) is not int or o["a"]!=plan.asset
            or o["b"] is not False or o["r"] is not True
            or o["t"]!={"limit":{"tif":"Ioc"}} or o["c"]!=policy["close_cloid"]
            or ack._decimal(o["s"])!=ack._decimal(policy["quantity"])
            or ack._decimal(o["p"])!=ack._decimal(policy["limit_floor"])
            or not 0<ack._decimal(o["p"])*ack._decimal(o["s"])<=20):
        raise trial.TrialHold("HOLD: close differs from exact approved reduce-only IOC")


def _close_wire(plan, policy):
    from hyperliquid.utils.signing import order_request_to_order_wire, order_wires_to_order_action
    from hyperliquid.utils.types import Cloid
    row={"coin":"SOL","is_buy":False,"sz":float(policy["quantity"]),
         "limit_px":float(policy["limit_floor"]),"reduce_only":True,
         "order_type":{"limit":{"tif":"Ioc"}},"cloid":Cloid.from_str(policy["close_cloid"])}
    wire=order_request_to_order_wire(row,plan.asset)
    action=order_wires_to_order_action([wire],grouping="na")
    _validate_close_wire(plan,policy,action)
    return action


def _wallet_ok(plan, wallet):
    if (REVIEW_HOLD is not False or plan.endpoint!=trial.TESTNET_ENDPOINT
            or wallet.address.lower()!=trial.AGENT_ADDRESS.lower()):
        raise trial.TrialHold("HOLD: timed sender held or wrong Testnet signer")


def _send(wallet, action, sign, post, nonce, expiry):
    sig=sign(wallet,action,None,nonce,expiry,False)
    return post({"action":action,"nonce":nonce,"signature":sig,
                 "vaultAddress":None,"expiresAfter":expiry})


def _entry_submit(*,plan,policy,identity,action,close_action,wallet,sign,post,clock):
    _wallet_ok(plan,wallet)
    trial._validate_plan(plan,int(clock()))
    if _approval(plan,policy)!=identity:
        raise trial.TrialHold("HOLD: wrong approval hash")
    trial._validate_wire(plan,action)
    _validate_close_wire(plan,policy,close_action)
    trial._claim(TRIAL_DIR,plan,action)
    trial._write_once(TRIAL_DIR,"timed-policy.json",{"policy":policy,"approval_sha256":identity})
    nonce=int(clock()*1000)
    expiry=min(nonce+10000,plan.expires*1000)
    if expiry<=nonce:
        raise trial.TrialHold("HOLD: expired entry; no retry")
    trial._write_once(TRIAL_DIR,"entry-send.json",{"nonce_ms":nonce,"expires_ms":expiry})
    response=_send(wallet,action,sign,post,nonce,expiry)
    received=int(clock()*1000)
    trial._write_once(TRIAL_DIR,"response.json",response)
    trial._write_once(TRIAL_DIR,"entry-ack-time.json",{"received_ms":received})
    return response,received


def _read_records(*names):
    fd=os.open(TRIAL_DIR,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
            raise trial.TrialHold("HOLD: unsafe timed trial directory")
        return tuple(exits._read_record(fd,name) for name in names)
    finally:
        os.close(fd)


def _entry_evidence():
    attempt,response,approval,sent,received=_read_records(
        "attempt.json","response.json","timed-policy.json","entry-send.json","entry-ack-time.json")
    bundle,start=exits._prepared(attempt)
    plan=trial.TrialPlan(**attempt["plan"])
    trial._validate_plan(plan,plan.expires-trial.TTL)
    policy=_policy(plan)
    if approval!={"policy":policy,"approval_sha256":_approval(plan,policy)}:
        raise trial.TrialHold("HOLD: persisted timed policy differs")
    stamp=received["received_ms"]
    nonce=sent["nonce_ms"]
    expiry=sent["expires_ms"]
    if (set(received)!={"received_ms"} or set(sent)!={"nonce_ms","expires_ms"}
            or any(type(x) is not int for x in (stamp,nonce,expiry))
            or not start<=nonce<expiry<=min(plan.expires*1000,nonce+10000)
            or not nonce<=stamp<=nonce+automatic.SUBMIT_BUDGET*1000):
        raise trial.TrialHold("HOLD: invalid entry timing evidence")
    ack.decode_trial_ack(response,bundle)
    return plan,policy,attempt,response,stamp


def _close_submit(*,plan,policy,action,wallet,sign,post,clock):
    _wallet_ok(plan,wallet)
    _validate_close_wire(plan,policy,action)
    saved_plan,saved_policy,attempt,response,received=_entry_evidence()
    if (plan,policy)!=(saved_plan,saved_policy):
        raise trial.TrialHold("HOLD: entry evidence changed")
    # Last scope/ownership observation occurs immediately before the exclusive
    # close claim. A race with protective execution cannot reverse the position.
    _check_holds(consumed=True)
    with automatic._bounded(automatic.READ_BUDGET):
        state=automatic.observe_once(trial._bundle(plan),response)
    if state=="FLAT_RECONCILE":
        return False
    if state!="PROTECTED_BRACKET_OBSERVED":
        raise trial.TrialHold("HOLD: exact full protected position not verified")
    nonce=int(clock()*1000)
    deadline=received+CLOSE_LATEST_SECONDS*1000
    if not received+DELAY_SECONDS*1000<=nonce<deadline:
        raise trial.TrialHold("HOLD: outside approved timed close window")
    expiry=min(nonce+10000,deadline)
    trial._write_once(TRIAL_DIR,"close-attempt.json",{
        "approval_sha256":_approval(plan,policy),"action":action,
        "nonce_ms":nonce,"expires_ms":expiry})
    with automatic._bounded(automatic.SUBMIT_BUDGET):
        result=_send(wallet,action,sign,post,nonce,expiry)
        trial._write_once(TRIAL_DIR,"close-response.json",result)
    return True


def _close_ack(plan,policy,response):
    if response.get("status")!="ok":
        raise trial.TrialHold("HOLD: close rejected or uncertain")
    statuses=response["response"]["data"]["statuses"]
    if type(statuses) is not list or len(statuses)!=1 or set(statuses[0])!={"filled"}:
        raise trial.TrialHold("HOLD: full close ACK absent")
    fill=statuses[0]["filled"]
    if (ack._decimal(fill["totalSz"])!=ack._decimal(plan.quantity)
            or ack._decimal(fill["avgPx"])<ack._decimal(policy["limit_floor"])
            or ("cloid" in fill and fill["cloid"]!=policy["close_cloid"])):
        raise trial.TrialHold("HOLD: close ACK size, price or ID mismatch")
    return ack._oid(fill["oid"]),ack._decimal(fill["avgPx"])


def reconcile_timed(plan,policy,attempt,response,close_attempt,close_response,
                    close_status,children,fills,before,after,*,received_ms,end_ms):
    """Prove the exact timed close (not a manual close or protective fill)."""
    if attempt["plan"]!=asdict(plan) or type(close_attempt) is not dict or set(close_attempt)!={
            "approval_sha256","action","nonce_ms","expires_ms"}:
        raise trial.TrialHold("HOLD: wrong saved close attempt")
    if close_attempt["approval_sha256"]!=_approval(plan,policy):
        raise trial.TrialHold("HOLD: close approval mismatch")
    # Disk records use canonical sorted keys; rebuild intended wire order to
    # validate exact shape without changing the saved values.
    saved=close_attempt["action"]
    if set(saved)!={"type","orders","grouping"} or type(saved["orders"]) is not list or len(saved["orders"])!=1:
        raise trial.TrialHold("HOLD: wrong saved close action")
    o=saved["orders"][0]
    keys=("a","b","p","s","r","t","c")
    if set(o)!=set(keys):raise trial.TrialHold("HOLD: wrong saved close wire")
    _validate_close_wire(plan,policy,{"type":saved["type"],"orders":[{k:o[k] for k in keys}],
                                      "grouping":saved["grouping"]})
    nonce,expiry=close_attempt["nonce_ms"],close_attempt["expires_ms"]
    if (any(type(x) is not int for x in (received_ms,nonce,expiry,end_ms))
            or not received_ms+DELAY_SECONDS*1000<=nonce<expiry<=min(
                received_ms+CLOSE_LATEST_SECONDS*1000,nonce+10000)
            or not nonce<=end_ms<=received_ms+COMPLETE_LATEST_SECONDS*1000):
        raise trial.TrialHold("HOLD: timed close outside approved window")
    oid,avg=_close_ack(plan,policy,close_response)
    if close_status["status"]!="order":raise trial.TrialHold("HOLD: closing order not found")
    record=close_status["order"];order=record["order"]
    if (record["status"]!="filled" or ack._oid(order["oid"])!=oid
            or order["cloid"]!=policy["close_cloid"] or order["coin"]!="SOL"
            or order["side"]!="A" or order["reduceOnly"] is not True or order["isTrigger"] is not False
            or ack._decimal(order["origSz"])!=ack._decimal(plan.quantity)
            or ack._decimal(order["limitPx"])!=ack._decimal(policy["limit_floor"])):
        raise trial.TrialHold("HOLD: historical close identity differs")
    exits._time(order["timestamp"],nonce,expiry)
    exits._time(record["statusTimestamp"],order["timestamp"],end_ms)
    base=exits.reconcile(attempt,response,children,fills,before,after,end_ms=end_ms)
    if base.result!=OTHER_RESULT:
        raise trial.TrialHold("HOLD: closing fill was not the approved timed close")
    closed=[f for f in fills if f["dir"]=="Close Long"]
    if (not closed or any(f["oid"]!=oid or not nonce<=f["time"]<=expiry
                          or ack._decimal(f["px"])<ack._decimal(policy["limit_floor"]) for f in closed)
            or sum(ack._decimal(f["sz"])*ack._decimal(f["px"]) for f in closed)
               != ack._decimal(plan.quantity)*avg):
        raise trial.TrialHold("HOLD: actual closing fills differ from timed ACK")
    return replace(base,result=TIMED_RESULT)


def _terminal_review(*,sent_close,now_ms):
    plan,policy,attempt,response,received=_entry_evidence()
    if not sent_close:
        with automatic._bounded(automatic.TERMINAL_BUDGET):
            return exits.review_once(attempt,response,now_ms=now_ms)
    close_attempt,close_response=_read_records("close-attempt.json","close-response.json")
    bundle,start=exits._prepared(attempt)
    end=min(now_ms,received+COMPLETE_LATEST_SECONDS*1000)
    def snapshot():
        return tuple(exits.fetch_public_info(k) for k in
            ("clearinghouseState","openOrders","frontendOpenOrders"))
    with automatic._bounded(automatic.TERMINAL_BUDGET):
        before=snapshot()
        exits._flat(before)
        children=tuple(exits.fetch_order_status(o["cloid"]) for o in bundle.orders[1:])
        close_status=exits.fetch_order_status(policy["close_cloid"])
        fills=exits.fetch_fills(start,end)
        after=snapshot()
    return reconcile_timed(plan,policy,attempt,response,close_attempt,close_response,
        close_status,children,fills,before,after,received_ms=received,end_ms=end)


def monitor(*,bundle,response,received_ms,ack_mono,close,observe=automatic.observe_once,
            mono=time.monotonic,clock=time.time,sleep=time.sleep,budget=automatic._bounded,
            report=lambda s:print(s,flush=True)):
    """Read-only observation and exactly one conditional close callback."""
    ack.decode_trial_ack(response,bundle)
    def elapsed():
        wall=int(clock()*1000)-received_ms
        monotonic=(mono()-ack_mono)*1000
        if wall<0 or monotonic<0 or abs(wall-monotonic)>5000:
            raise trial.TrialHold("HOLD: clock moved during timed trial")
        return min(wall,monotonic)/1000
    while elapsed()<CLOSE_LATEST_SECONDS:
        remaining=CLOSE_LATEST_SECONDS-elapsed()
        if remaining<automatic.READ_BUDGET:
            break
        with budget(automatic.READ_BUDGET):
            state=observe(bundle,response)
        if state=="FLAT_RECONCILE":
            report("FLAT OBSERVED: verifying actual protective or other exit.")
            return False
        if state!="PROTECTED_BRACKET_OBSERVED":
            raise trial.TrialHold("HOLD: protection not verified")
        if elapsed()>=DELAY_SECONDS:
            report("60-second timer reached; checking exact position for one reduce-only IOC close.")
            return close()
        report("PROTECTED BRACKET OBSERVED; timed close pending.")
        sleep(min(POLL_SECONDS,max(0.1,DELAY_SECONDS-elapsed())))
    raise trial.TrialHold("HOLD: timed close window missed; no retry")


def _verify_terminal(*,sent_close,received_ms,ack_mono,review=_terminal_review,
                     clock=time.time,mono=time.monotonic,sleep=time.sleep):
    """Bounded read-only rechecks for exchange propagation; never resubmit."""
    for attempt in range(3):
        now_ms=int(clock()*1000)
        left=min((received_ms+COMPLETE_LATEST_SECONDS*1000-now_ms)/1000,
                 ack_mono+COMPLETE_LATEST_SECONDS-mono())
        if left<automatic.TERMINAL_BUDGET:
            break
        try:
            result=review(sent_close=sent_close,now_ms=now_ms)
            if int(clock()*1000)>received_ms+COMPLETE_LATEST_SECONDS*1000 or mono()>ack_mono+COMPLETE_LATEST_SECONDS:
                break
            if type(result) is not exits.ExitReview or result.positions!=0 or result.open_orders!=0 \
                    or result.may_trade is not False or result.may_close is not False \
                    or result.status!="REVIEW_ONLY_HOLD":
                raise trial.TrialHold("HOLD: invalid terminal result")
            return result
        except Exception:
            if attempt==2:
                break
            sleep(3)
    raise trial.TrialHold("HOLD: terminal flatness or fill identity not proven")


def main(argv=None):
    parser=argparse.ArgumentParser(description="Held timed virtual SOL Testnet round trip")
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preview",action="store_true")
    modes.add_argument("--supervised-execute",action="store_true")
    modes.add_argument("--review-consumed-trial",action="store_true")
    args=parser.parse_args(argv)
    try:
        if os.getuid()==0 or os.getuid()!=pwd.getpwnam("testadmin").pw_uid:
            raise trial.TrialHold("HOLD: dedicated unprivileged user required")
        if args.review_consumed_trial:
            result=_terminal_review(sent_close=os.path.lexists(TRIAL_DIR/"close-attempt.json"),
                                    now_ms=int(time.time()*1000))
            print(json.dumps(asdict(result),sort_keys=True),flush=True)
            return 0
        if args.supervised_execute and (REVIEW_HOLD is not False
                or not(sys.stdin.isatty() and sys.stdout.isatty())):
            raise trial.TrialHold("HOLD: timed trial not released or not interactive")
        _check_holds()
        if importlib.metadata.version("hyperliquid-python-sdk")!=trial.SDK_VERSION_REVIEWED:
            raise trial.TrialHold("HOLD: pinned SDK required")
        root=Path(__file__).resolve().parents[1]
        manifest=trial._measure(root,owner=0)
        proofs,cleanup=near_operator._prior_proofs()
        with automatic._bounded(automatic.TERMINAL_BUDGET):
            mid,decimals,asset=trial._snapshot()
        plan=trial.build_plan(mid=mid,decimals=decimals,asset=asset,manifest=manifest,
                              now=int(time.time()),request_id=secrets.token_hex(16))
        policy=_policy(plan)
        identity=_approval(plan,policy)
        action=trial._wire(plan);close_action=_close_wire(plan,policy)
        print(json.dumps({"entry_plan":asdict(plan),"timed_close_policy":policy,
            "sha256":identity,"prior_cleanup":asdict(cleanup),
            "scope":"DISTINCT_TESTNET_VIRTUAL_ROUNDTRIP","may_trade":False},
            sort_keys=True,indent=2),flush=True)
        if args.preview:
            print("HOLD: read-only preview; no trade.",flush=True)
            return 0
        phrase="TESTNET TIMED ROUNDTRIP SOL "+identity[:12]
        print("Virtual funds only. Supervise Testnet UI for up to 3 minutes after approval.")
        print("Other senders idle, manual close/cancel available. One entry, one conditional reduce-only close; no retries.")
        print("A protective fill may close first; missing protection or uncertain outcome requires manual inspection.")
        if input("Approve this exact entry AND timed close policy: type "+phrase+"\n")!=phrase:
            raise trial.TrialHold("HOLD: exact approval not provided")
        _check_holds()
        near_operator._check_prior_digests(proofs)
        with automatic._bounded(automatic.TERMINAL_BUDGET):
            trial._fresh(plan,trial._snapshot(),int(time.time()))
        if trial._measure(root,owner=0)!=plan.manifest:
            raise trial.TrialHold("HOLD: reviewed package changed")
        wallet=trial.load_local_agent()
        from hyperliquid.utils.signing import sign_l1_action
        with automatic._bounded(automatic.SUBMIT_BUDGET):
            response,received=_entry_submit(plan=plan,policy=policy,identity=identity,
                action=action,close_action=close_action,wallet=wallet,sign=sign_l1_action,post=trial._post,clock=time.time)
        ack_mono=time.monotonic()-(int(time.time()*1000)-received)/1000
        persisted_plan,persisted_policy,attempt,saved,stamp=_entry_evidence()
        if (plan,policy,received)!=(persisted_plan,persisted_policy,stamp) or trial._digest(saved)!=trial._digest(response):
            raise trial.TrialHold("HOLD: saved entry evidence changed")
        def close():
            near_operator._check_prior_digests(proofs)
            if trial._measure(root,owner=0)!=plan.manifest:
                raise trial.TrialHold("HOLD: package changed before timed close")
            return _close_submit(plan=plan,policy=policy,action=close_action,wallet=wallet,
                                  sign=sign_l1_action,post=trial._post,clock=time.time)
        sent=monitor(bundle=trial._bundle(plan),response=saved,received_ms=received,
                     ack_mono=ack_mono,close=close)
        del wallet
        result=_verify_terminal(sent_close=sent,received_ms=received,ack_mono=ack_mono)
        trial._write_once(TRIAL_DIR,"observation.json",asdict(result))
        print(json.dumps(asdict(result),sort_keys=True),flush=True)
        return 0 if result.result in automatic.EXIT_RESULTS|{TIMED_RESULT} else 3
    except (Exception,KeyboardInterrupt):
        if os.path.lexists(TRIAL_DIR):
            print("HOLD: timed trial consumed or outcome uncertain. Inspect Testnet UI immediately; manually close/cancel as needed. NEVER RETRY.",flush=True)
        else:
            print("HOLD: timed trial preconditions or approval not met; no new entry recorded.",flush=True)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
