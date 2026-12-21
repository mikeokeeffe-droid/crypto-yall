"""One distinct, manually supervised VIRTUAL SOL Testnet exit trial.

Separate operator-approved one-shot: never an automated strategy or watchdog release.
The first consumed trial and original senders/journals remain untouched.
One fresh, expiring, explicitly approved bracket; no retry or automatic
close/cancel. Observe only, with bounded reads, then independently reconcile
the closing fill. Missing protection or a time limit requires manual action.
"""
import argparse
from contextlib import contextmanager
from dataclasses import asdict, dataclass
import importlib.metadata
import json
import os
from pathlib import Path
import pwd
import secrets
import signal
import stat
import sys
import time

from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_ack_review as ack_review
from testnet_paper_review import supervised_trial_exit_review as exit_review
from testnet_paper_review.testnet_daily_readonly_preflight import (
    fetch_public_info, verify_consistent_order_views,
)
from testnet_paper_review import watchdog_v2_service_launcher_review as v2_launcher

# Distinct one-shot claim. Never delete or recreate either consumed directory.
TRIAL_DIR = Path("/home/testadmin/crypto-yall-supervised-autoexit-trial-20261221")
# Second attempt consumed; restore the review hold in this new candidate.
REVIEW_HOLD = True
POLL_SECONDS = 10
READ_BUDGET = 18
TERMINAL_BUDGET = 30
SUBMIT_BUDGET = 12
PRIOR_RESULT = "OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT"
EXIT_RESULTS = frozenset(("TAKE_PROFIT_FILL_VERIFIED","STOP_LOSS_FILL_VERIFIED"))


class AutoExitHold(RuntimeError):
    pass


@contextmanager
def _bounded(seconds):
    """Linux foreground main-thread alarm; no silent read/send retries."""
    if not 0 < seconds <= TERMINAL_BUDGET or signal.getitimer(signal.ITIMER_REAL)[0]:
        raise AutoExitHold("HOLD: unavailable exclusive timeout")
    def expired(signum, frame):
        raise AutoExitHold("HOLD: operation deadline exceeded")
    prior = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, seconds)
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, prior)


def _original_senders_held():
    if (trial.REVIEW_HOLD is not True or v2_launcher.REVIEW_HOLD is not True
            or trial.old_entry.ACTIVATION_HOLD is not True
            or trial.old_rescue.ACTIVATION_HOLD is not True):
        raise AutoExitHold("HOLD: prior sender or V2 review not held")
    with trial.SingleHostOneShotJournal(trial.JOURNAL_PATH, read_only=True) as entry:
        if entry.view() != {"frozen":False,"claim":None}:
            raise AutoExitHold("HOLD: original entry journal not empty")
    with trial.EmergencyCloseJournal(read_only=True) as rescue:
        if rescue.view() is not None:
            raise AutoExitHold("HOLD: original emergency journal not empty")
    if any(os.path.lexists(Path(trial.ROOT)/name) for name in (trial.PREPARED,trial.ACK)):
        raise AutoExitHold("HOLD: original Daily order evidence exists")


def _other_senders_held():
    _original_senders_held()
    if os.path.lexists(TRIAL_DIR):
        raise AutoExitHold("HOLD: separate automatic-exit attempt already consumed")


def _prior_verified(*, now_ms):
    old = exit_review.read_prior_trial()
    with _bounded(TERMINAL_BUDGET):
        result = exit_review.review_once(*old, now_ms=now_ms)
    if (type(result) is not exit_review.ExitReview or result.result != PRIOR_RESULT
            or result.status != "REVIEW_ONLY_HOLD"
            or result.positions != 0 or result.open_orders != 0
            or result.may_trade is not False or result.may_close is not False):
        raise AutoExitHold("HOLD: first trial closure not independently established")
    return trial._digest(old)


def _read_this_attempt():
    fd = os.open(TRIAL_DIR, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise AutoExitHold("HOLD: unsafe new trial directory")
        return (exit_review._read_record(fd, "attempt.json"),
                exit_review._read_record(fd, "response.json"))
    finally:
        os.close(fd)


def _snapshot():
    state, basic, detailed = (fetch_public_info(kind) for kind in
                             ("clearinghouseState","openOrders","frontendOpenOrders"))
    verify_consistent_order_views(basic,detailed)
    positions = state["assetPositions"]
    if type(positions) is not list:
        raise AutoExitHold("HOLD: invalid account position view")
    return positions,detailed


def _position(bundle, response, positions):
    if len(positions) != 1:
        raise AutoExitHold("HOLD: unexpected account exposure")
    p = positions[0]["position"]
    ack_px = response["response"]["data"]["statuses"][0]["filled"]["avgPx"]
    leverage = p["leverage"]
    if (p["coin"] != "SOL" or ack_review._decimal(p["szi"]) != ack_review._decimal(bundle.orders[0]["sz"])
            or ack_review._decimal(p["entryPx"]) != ack_review._decimal(ack_px)
            or leverage["type"] != "isolated" or type(leverage["value"]) is not int
            or leverage["value"] != 1):
        raise AutoExitHold("HOLD: exposure does not match approved entry")


def _orders(bundle, rows, oids):
    if len(rows) != 2 or {r["oid"] for r in rows} != set(oids):
        raise AutoExitHold("HOLD: missing/extraneous protective order")
    sources = dict(zip(oids,bundle.orders[1:],strict=True))
    for r in rows:
        s = sources[r["oid"]]; t = s["order_type"]["trigger"]
        if (r["coin"]!="SOL" or r["side"]!="A" or r["reduceOnly"] is not True
                or r["isTrigger"] is not True
                or r["orderType"] != ("Take Profit Market" if t["tpsl"]=="tp" else "Stop Market")
                or ack_review._decimal(r["sz"])!=ack_review._decimal(s["sz"])
                or ack_review._decimal(r["triggerPx"])!=ack_review._decimal(t["triggerPx"])
                or ack_review._decimal(r["limitPx"])!=ack_review._decimal(s["limit_px"])
                or ("cloid" in r and r["cloid"] is not None and r["cloid"]!=s["cloid"])):
            raise AutoExitHold("HOLD: protective order mismatch")


def observe_once(bundle, response):
    """Fresh exact bracket or flat snapshot. Neither grants authority."""
    ack = ack_review.decode_trial_ack(response,bundle)
    first, rows = _snapshot()
    if not first and not rows:
        return "FLAT_RECONCILE"
    _position(bundle,response,first)
    if len(rows)!=2:
        raise AutoExitHold("HOLD: missing bracket")
    oids = tuple(ack_review.resolve_live_child(s,oid,ack_review.fetch_order_status(s["cloid"]))
                 for s,oid in zip(bundle.orders[1:],ack.child_ack_oids,strict=True))
    if len({ack.entry_oid,*oids})!=3:
        raise AutoExitHold("HOLD: ambiguous order identity")
    _orders(bundle,rows,oids)
    last,next_rows = _snapshot()
    if not last and not next_rows:
        return "FLAT_RECONCILE"
    _position(bundle,response,last)
    _orders(bundle,next_rows,oids)
    return "PROTECTED_BRACKET_OBSERVED"


@dataclass(frozen=True)
class MonitorResult:
    result: str
    protected_cycles: int
    status: str = "REVIEW_ONLY_HOLD"
    may_trade: bool = False
    may_close: bool = False


def monitor(attempt,response,*,now=time.time,mono=time.monotonic,sleep=time.sleep,
            observe=observe_once, terminal=exit_review.review_once, budget=_bounded,
            report=lambda value:print(value,flush=True)):
    """Foreground, supervised, read-only loop; never schedules or trades."""
    bundle,start = exit_review._prepared(attempt)
    ack_review.decode_trial_ack(response,bundle)
    window_end = start + exit_review.WINDOW_MS
    began_ms = int(now()*1000)
    if not start <= began_ms < window_end:
        raise AutoExitHold("HOLD: new trial supervision window unavailable")
    mono_end = mono()+(window_end-began_ms)/1000
    cycles = 0
    def remaining():
        current=int(now()*1000)
        if current<began_ms:
            raise AutoExitHold("HOLD: supervision clock moved backwards")
        return min((window_end-current)/1000,mono_end-mono())
    while remaining()>0:
        # Do not start a deadline-truncated read which cannot complete.
        # The operator must inspect even if the last read showed protection.
        left=remaining()
        if left<READ_BUDGET:
            break
        with budget(READ_BUDGET):
            state = observe(bundle,response)
        if remaining()<=0:
            break
        if state=="FLAT_RECONCILE":
            report("FLAT OBSERVED: checking actual exit fills; no retry.")
            with budget(min(TERMINAL_BUDGET,remaining())):
                checked=terminal(attempt,response,now_ms=int(now()*1000))
            if (remaining()<=0 or type(checked) is not exit_review.ExitReview
                    or checked.status != "REVIEW_ONLY_HOLD"
                    or ack_review._decimal(checked.exit_quantity) != ack_review._decimal(bundle.orders[0]["sz"])
                    or checked.may_trade is not False or checked.may_close is not False
                    or checked.positions!=0 or checked.open_orders!=0
                    or checked.result not in EXIT_RESULTS | {PRIOR_RESULT}):
                raise AutoExitHold("HOLD: terminal exit evidence not verified")
            return MonitorResult(checked.result,cycles)
        if state!="PROTECTED_BRACKET_OBSERVED":
            raise AutoExitHold("HOLD: unexpected observation")
        cycles+=1
        report("PROTECTED BRACKET OBSERVED; continue supervising in Testnet UI.")
        left=remaining()
        if left<=0:
            break
        sleep(min(POLL_SECONDS,left))
    report("HOLD: supervision deadline. Inspect Testnet now; manually close/cancel as needed. NEVER RETRY.")
    return MonitorResult("SUPERVISION_DEADLINE_MANUAL_TESTNET_INSPECTION_REQUIRED",cycles)


def _review_this():
    with _bounded(TERMINAL_BUDGET):
        result=exit_review.review_once(*_read_this_attempt(),now_ms=int(time.time()*1000))
    print(json.dumps(asdict(result),sort_keys=True),flush=True)
    return 0


def main(argv=None):
    parser=argparse.ArgumentParser(description="Supervised one-shot virtual SOL Testnet automatic-exit trial")
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preview",action="store_true")
    modes.add_argument("--supervised-execute",action="store_true")
    modes.add_argument("--review-consumed-trial",action="store_true")
    args=parser.parse_args(argv)
    try:
        if os.getuid()==0 or os.getuid()!=pwd.getpwnam("testadmin").pw_uid:
            raise AutoExitHold("HOLD: dedicated unprivileged user required")
        if args.review_consumed_trial:
            return _review_this()
        if args.supervised_execute and (REVIEW_HOLD is not False
                or not (sys.stdin.isatty() and sys.stdout.isatty())):
            raise AutoExitHold("HOLD: new trial not released or not interactive")
        if importlib.metadata.version("hyperliquid-python-sdk")!=trial.SDK_VERSION_REVIEWED:
            raise AutoExitHold("HOLD: wrong pinned SDK")
        root=Path(__file__).resolve().parents[1]
        manifest=trial._measure(root,owner=0)
        _other_senders_held()
        prior=_prior_verified(now_ms=int(time.time()*1000))
        with _bounded(TERMINAL_BUDGET):
            mid,decimals,asset=trial._snapshot()
        plan=trial.build_plan(mid=mid,decimals=decimals,asset=asset,manifest=manifest,
                              now=int(time.time()),request_id=secrets.token_hex(16))
        action=trial._wire(plan)
        identity=trial._digest(asdict(plan))
        print(json.dumps({"plan":asdict(plan),"sha256":identity,
            "scope":"DISTINCT_SUPERVISED_TESTNET_AUTOEXIT_VIRTUAL_ONLY",
            "supervision_deadline_ms":(plan.expires-trial.TTL)*1000+exit_review.WINDOW_MS},
            indent=2,sort_keys=True),flush=True)
        if args.preview:
            print("HOLD: read-only preview; no trade.",flush=True)
            return 0
        phrase="TESTNET AUTO EXIT SOL "+identity[:12]
        print("Virtual funds only; supervise the Testnet UI throughout (at most 30 minutes from plan creation).")
        print("Confirm all other senders/agents are idle and you can manually close/cancel if needed.")
        print("No guaranteed fill, no automatic rescue, no retry. Original watchdog still unresolved.")
        if input("Approve this exact separate virtual-funds plan: type "+phrase+"\n")!=phrase:
            raise AutoExitHold("HOLD: approval not provided")
        _other_senders_held()
        if trial._digest(exit_review.read_prior_trial())!=prior:
            raise AutoExitHold("HOLD: previous trial evidence changed")
        with _bounded(TERMINAL_BUDGET):
            trial._fresh(plan,trial._snapshot(),int(time.time()))
        if trial._measure(root,owner=0)!=plan.manifest:
            raise AutoExitHold("HOLD: reviewed package changed")
        wallet=trial.load_local_agent()
        from hyperliquid.utils.signing import sign_l1_action
        with _bounded(SUBMIT_BUDGET):
            response=trial._submit(plan=plan,action=action,wallet=wallet,directory=TRIAL_DIR,
                                   sign=sign_l1_action,post=trial._post,clock=time.time)
        del wallet
        attempt,saved_response=_read_this_attempt()
        if (attempt.get("approval_sha256")!=identity or trial._digest(saved_response)!=trial._digest(response)):
            raise AutoExitHold("HOLD: saved attempt/ACK differs")
        result=monitor(attempt,saved_response)
        trial._write_once(TRIAL_DIR,"observation.json",asdict(result))
        print(json.dumps(asdict(result),sort_keys=True),flush=True)
        return 0 if result.result in EXIT_RESULTS else 3
    except (Exception,KeyboardInterrupt):
        if os.path.lexists(TRIAL_DIR):
            print("HOLD: new attempt consumed or outcome uncertain. Inspect Testnet UI immediately; manually close/cancel as needed. NEVER RETRY.",flush=True)
        else:
            print("HOLD: preconditions or approval not met; no new attempt recorded.",flush=True)
        return 2


if __name__=="__main__":
    raise SystemExit(main())
