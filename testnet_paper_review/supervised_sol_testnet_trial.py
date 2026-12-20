"""One manually supervised SOL TESTNET transport trial; never a strategy signal.

Only a human at the dedicated Testnet host can approve one exact, expiring
long bracket after opening the Testnet UI and confirming all other agents
are idle. The original automated entry/emergency senders remain held; their
journals and the legacy incident are never changed. This is a separate trial
record, not a way to clear an incident or authorize a future trade.

The real request is signed with the pinned SDK's TESTNET signing domain and
sent by a single fixed HTTPS POST (no redirects, fallback or retries). Inspect
any unknown/partial result in the TESTNET UI; never re-run after claim.
"""
import argparse
from dataclasses import asdict, dataclass
from decimal import Decimal
import hashlib
import http.client
import importlib.metadata
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import ssl
import stat
import sys
import time

from testnet_paper_review import isolated_testnet_sender as old_entry
from testnet_paper_review import isolated_testnet_emergency_sender as old_rescue
from testnet_paper_review import supervised_trial_ack_review as ack_review
from testnet_paper_review.emergency_close_one_shot_journal import EmergencyCloseJournal
from testnet_paper_review.offline_client_order_bundle import OfflineClientOrderBundle
from testnet_paper_review.offline_daily_bracket_plan import _price
from testnet_paper_review.offline_order_guard import TESTNET_ACCOUNT, TESTNET_ENDPOINT
from testnet_paper_review.one_shot_protection_evidence import ROOT, PREPARED, ACK
from testnet_paper_review.single_host_live_journal import SingleHostOneShotJournal
from testnet_paper_review.testnet_daily_readonly_preflight import (
    fetch_public_info, verify_consistent_order_views,
)
from testnet_paper_review.testnet_one_shot_operator_preview import JOURNAL_PATH, preview_side
from testnet_paper_review.testnet_public_sol_market import fetch_public_market
from testnet_paper_review.testnet_sdk_server_client_preflight import AGENT_ADDRESS, load_local_agent
from testnet_paper_review.testnet_sdk_wire_adapter import SDK_VERSION_REVIEWED, _asset_id
from testnet_paper_review.testnet_server_deployment_check import inspect_server_public_testnet
from testnet_paper_review.testnet_trial_release_checkpoint import fetch_sol_leverage
from testnet_paper_review.watchdog_v2_manifest_review import _measure

HOST = "api.hyperliquid-testnet.xyz"
TRIAL_DIR = Path("/home/testadmin/crypto-yall-supervised-testnet-trial")
MAX_BYTES = 65536
TTL = 60
MAX_DRIFT = Decimal("0.0025")
EXIT_LIMIT_BUFFER = Decimal("0.03")
# Prior supervised attempt is consumed; revised acknowledgement review is held.
REVIEW_HOLD = True


class TrialHold(RuntimeError):
    pass


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


@dataclass(frozen=True)
class TrialPlan:
    account: str
    endpoint: str
    agent: str
    request_id: str
    manifest: str
    reference: str
    decimals: int
    asset: int
    expires: int
    quantity: str
    entry: str
    take: str
    stop: str
    take_limit: str
    stop_limit: str
    notional: str


def build_plan(*, mid, decimals, asset, manifest, now, request_id):
    if (type(asset) is not int or not 0 <= asset < 10000
            or type(now) is not int or now <= 0
            or type(manifest) is not str or not re.fullmatch(r"[a-f0-9]{64}", manifest)
            or type(request_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", request_id)):
        raise TrialHold("HOLD: invalid trial identity")
    ref = Decimal(mid)
    preview = preview_side(direction="long", mid=ref, decimals=decimals)
    tp, sl = Decimal(preview.indicative_take_profit_trigger), Decimal(preview.indicative_stop_loss_trigger)
    # Trigger-market children have an explicit downside limit buffer. The
    # limit can still fail to fill in a gap; human must supervise and close.
    take_limit = _price(tp*(1-EXIT_LIMIT_BUFFER), decimals=6-decimals, round_up=False)
    stop_limit = _price(sl*(1-EXIT_LIMIT_BUFFER), decimals=6-decimals, round_up=False)
    if not Decimal(stop_limit) < sl < ref < tp or not Decimal(take_limit) < tp:
        raise TrialHold("HOLD: invalid protection orientation")
    return TrialPlan(TESTNET_ACCOUNT, TESTNET_ENDPOINT, AGENT_ADDRESS, request_id, manifest,
        str(ref), decimals, asset, now+TTL, preview.size_sol, preview.indicative_entry_limit,
        str(tp), str(sl), take_limit, stop_limit, preview.worst_case_entry_notional_usdc)


def _validate_plan(plan, now):
    if type(plan) is not TrialPlan or type(now) is not int or not 0 < plan.expires-now <= TTL:
        raise TrialHold("HOLD: trial approval expired")
    reconstructed = build_plan(mid=plan.reference, decimals=plan.decimals, asset=plan.asset,
        manifest=plan.manifest, now=plan.expires-TTL, request_id=plan.request_id)
    if reconstructed != plan:
        raise TrialHold("HOLD: trial plan altered")


def _bundle(plan):
    identity = _digest(asdict(plan))
    def row(role, buy, price, order_type, reduce):
        return {"coin":"SOL", "is_buy":buy, "sz":plan.quantity, "limit_px":price,
            "order_type":order_type, "reduce_only":reduce,
            "cloid":"0x"+hashlib.sha256((identity+":"+role).encode("ascii")).hexdigest()[:32]}
    orders = (row("entry",True,plan.entry,{"limit":{"tif":"Ioc"}},False),
        row("tp",False,plan.take_limit,{"trigger":{"triggerPx":plan.take,"isMarket":True,"tpsl":"tp"}},True),
        row("sl",False,plan.stop_limit,{"trigger":{"triggerPx":plan.stop,"isMarket":True,"tpsl":"sl"}},True))
    # Used as inert SDK-shaped data only. No original Daily signal or sender.
    return OfflineClientOrderBundle(identity, plan.account, plan.endpoint, plan.request_id,
        plan.manifest[:40], "normalTpsl", orders)


def _wire(plan):
    from hyperliquid.utils.signing import order_request_to_order_wire, order_wires_to_order_action
    bundle = _bundle(plan)
    encoded = [order_request_to_order_wire(row,plan.asset) for row in old_entry._sdk_order_list(bundle)]
    action = order_wires_to_order_action(encoded,grouping="normalTpsl")
    _validate_wire(plan,action)
    return action


def _validate_wire(plan,action):
    if (type(action) is not dict or list(action)!=["type","orders","grouping"]
            or action["type"]!="order" or action["grouping"]!="normalTpsl"
            or type(action["orders"]) is not list or len(action["orders"])!=3):
        raise TrialHold("HOLD: unexpected group action")
    bundle=_bundle(plan)
    encoded=action["orders"]
    for i, (src, wire) in enumerate(zip(bundle.orders,encoded,strict=True)):
        if (type(wire) is not dict or list(wire)!=["a","b","p","s","r","t","c"]
                or type(wire["a"]) is not int or wire["a"]!=plan.asset
                or wire["b"] is not src["is_buy"] or wire["r"] is not src["reduce_only"]
                or wire["c"]!=src["cloid"]
                or any(type(wire[k]) is not str or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,8})?",wire[k]) for k in ("p","s"))
                or Decimal(wire["p"])!=Decimal(src["limit_px"])
                or Decimal(wire["s"])!=Decimal(src["sz"])):
            raise TrialHold("HOLD: SDK changed approved wire order")
        if i==0 and wire["t"]!={"limit":{"tif":"Ioc"}}:
            raise TrialHold("HOLD: entry is not IOC")
        if i:
            if type(wire["t"]) is not dict or list(wire["t"])!=["trigger"]:
                raise TrialHold("HOLD: unexpected child order type")
            t = wire["t"]["trigger"]
            if (type(t) is not dict or set(t)!={"isMarket","triggerPx","tpsl"}
                    or type(t["triggerPx"]) is not str
                    or not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,8})?",t["triggerPx"])
                    or t["isMarket"] is not True or t["tpsl"]!=src["order_type"]["trigger"]["tpsl"]
                    or Decimal(t["triggerPx"])!=Decimal(src["order_type"]["trigger"]["triggerPx"])):
                raise TrialHold("HOLD: SDK changed protective trigger")


def _old_state_held():
    if old_entry.ACTIVATION_HOLD is not True or old_rescue.ACTIVATION_HOLD is not True:
        raise TrialHold("HOLD: original senders not held")
    with SingleHostOneShotJournal(JOURNAL_PATH,read_only=True) as entry:
        if entry.view()!={"frozen":False,"claim":None}:
            raise TrialHold("HOLD: original entry journal not empty")
    with EmergencyCloseJournal(read_only=True) as rescue:
        if rescue.view() is not None:
            raise TrialHold("HOLD: original rescue journal not empty")
    if any(os.path.lexists(Path(ROOT)/name) for name in (PREPARED,ACK)):
        raise TrialHold("HOLD: original Daily order evidence exists")
    if os.path.lexists(TRIAL_DIR):
        raise TrialHold("HOLD: trial directory already exists; never retry")


def _snapshot():
    public = inspect_server_public_testnet()
    leverage = fetch_sol_leverage().get("leverage")
    if (public.owner.lower()!=TESTNET_ACCOUNT.lower() or public.mode!="unifiedAccount"
            or public.positions!=0 or public.open_orders!=0
            or Decimal(public.spot_usdc_available)<Decimal("20")
            or type(leverage) is not dict or leverage.get("type")!="isolated"
            or type(leverage.get("value")) is not int or leverage["value"]!=1):
        raise TrialHold("HOLD: account not flat/funded/1x isolated")
    asset, decimals = _asset_id(fetch_public_market("meta"))
    if decimals!=public.sol_size_decimals:
        raise TrialHold("HOLD: SOL metadata changed")
    return public.sol_mid, decimals, asset


def _fresh(plan, snapshot, now):
    _validate_plan(plan, now)
    mid, decimals, asset = snapshot
    value = Decimal(mid)
    if (type(decimals) is not int or type(asset) is not int or decimals!=plan.decimals
            or asset!=plan.asset or not value.is_finite() or value<=0
            or abs(value/Decimal(plan.reference)-1)>MAX_DRIFT
            or not Decimal(plan.stop)<value<Decimal(plan.take)):
        raise TrialHold("HOLD: current quote or SOL market changed; no submission")


def _write_once(directory, name, value):
    raw=_canonical(value)
    if len(raw)>MAX_BYTES:
        raise TrialHold("HOLD: oversized trial evidence")
    fd=os.open(directory/name,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    fd=os.open(directory,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)


def _claim(directory,plan,action):
    # Exclusive directory = persistent single-host attempt claim, including
    # interrupted writes. Never delete or recreate it in this program.
    parent=directory.parent
    info=parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o022:
        raise TrialHold("HOLD: unsafe trial parent")
    directory.mkdir(mode=0o700,exist_ok=False)
    fd=os.open(parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try: os.fsync(fd)
    finally: os.close(fd)
    _write_once(directory,"attempt.json",{"plan":asdict(plan),"action":action,
        "scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY","approval_sha256":_digest(asdict(plan))})


def _post(payload):
    conn=http.client.HTTPSConnection(HOST,443,timeout=8,context=ssl.create_default_context())
    try:
        # No proxy, redirects, rebinding to a different hostname or retries.
        # SDK signing hashes a MessagePack representation whose map field order
        # matters. Preserve the exact insertion order of the signed action.
        body=json.dumps(payload,ensure_ascii=True,separators=(",",":"),allow_nan=False).encode("ascii")
        conn.request("POST","/exchange",body=body,headers={
            "Content-Type":"application/json","Accept":"application/json","Connection":"close"})
        response=conn.getresponse()
        if response.status!=200:
            raise TrialHold("HOLD: unverified exchange response; no retry")
        raw=response.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:
            raise TrialHold("HOLD: oversized exchange response; no retry")
        value=json.loads(raw.decode("utf-8"))
        if type(value) is not dict:
            raise TrialHold("HOLD: invalid exchange response; no retry")
        return value
    finally: conn.close()


def _submit(*,plan,action,wallet,directory,sign,post,clock):
    # Testable once-only transport. No retries on rejected/unknown response.
    _validate_plan(plan,int(clock()))
    _validate_wire(plan,action)
    if wallet.address.lower()!=AGENT_ADDRESS.lower() or plan.endpoint!=TESTNET_ENDPOINT:
        raise TrialHold("HOLD: wrong Testnet signer or endpoint")
    _claim(directory,plan,action)
    nonce=int(clock()*1000)
    expires=min(nonce+10000,plan.expires*1000)
    if expires<=nonce:
        raise TrialHold("HOLD: expired after claim; no retry")
    signature=sign(wallet,action,None,nonce,expires,False)
    response=post({"action":action,"nonce":nonce,"signature":signature,
                   "vaultAddress":None,"expiresAfter":expires})
    _write_once(directory,"response.json",response)
    return response


def _matching_position(plan,positions):
    if len(positions)!=1:return False
    pos=positions[0]["position"]
    leverage=pos.get("leverage",{})
    return (pos.get("coin")=="SOL" and Decimal(pos["szi"])==Decimal(plan.quantity)
            and leverage.get("type")=="isolated"
            and type(leverage.get("value")) is int and leverage["value"]==1)


def _matching_bracket(plan,detailed,children):
    expected={children[0]:("Take Profit Market",Decimal(plan.take),Decimal(plan.take_limit)),
              children[1]:("Stop Market",Decimal(plan.stop),Decimal(plan.stop_limit))}
    return (len(detailed)==2 and {o["oid"] for o in detailed}==set(expected)
            and all(o.get("coin")=="SOL" and o.get("side")=="A"
                    and o.get("reduceOnly") is True and o.get("isTrigger") is True
                    and Decimal(o["sz"])==Decimal(plan.quantity)
                    and expected[o["oid"]]==(o.get("orderType"),Decimal(o["triggerPx"]),Decimal(o["limitPx"]))
                    for o in detailed))


def _observe(plan,response):
    started=time.monotonic()
    state=fetch_public_info("clearinghouseState")
    basic=fetch_public_info("openOrders")
    detailed=fetch_public_info("frontendOpenOrders")
    verify_consistent_order_views(basic,detailed)
    positions=state["assetPositions"]
    if not positions and not detailed:
        return "FLAT_OBSERVED_CHECK_FILL_HISTORY_NO_RETRY"
    bundle=_bundle(plan)
    try:
        ack=ack_review.decode_trial_ack(response,bundle)
    except ack_review.AckHold:
        return "UNKNOWN_ACK_MANUAL_TESTNET_INSPECTION_REQUIRED"
    if not _matching_position(plan,positions) or len(detailed)!=2:
        return "EXPOSURE_UNVERIFIED_MANUAL_TESTNET_CLOSE_REQUIRED"
    try:
        # waitingForTrigger has NO oid; resolve both independent client IDs.
        children=[ack_review.resolve_live_child(o,oid,ack_review.fetch_order_status(o["cloid"]))
                  for o,oid in zip(bundle.orders[1:],ack.child_ack_oids,strict=True)]
        if len({ack.entry_oid,*children})!=3:
            raise ack_review.AckHold("HOLD: duplicate resolved order IDs")
    except ack_review.AckHold:
        return "EXPOSURE_UNVERIFIED_MANUAL_TESTNET_CLOSE_REQUIRED"
    if not _matching_bracket(plan,detailed,children):
        return "EXPOSURE_UNVERIFIED_MANUAL_TESTNET_CLOSE_REQUIRED"
    # Cross-check a second account-wide view after resolving the individual
    # children. A change during these reads is not observed protection.
    state=fetch_public_info("clearinghouseState")
    basic=fetch_public_info("openOrders")
    detailed=fetch_public_info("frontendOpenOrders")
    verify_consistent_order_views(basic,detailed)
    if (time.monotonic()-started>15 or not _matching_position(plan,state["assetPositions"])
            or not _matching_bracket(plan,detailed,children)):
        return "EXPOSURE_UNVERIFIED_MANUAL_TESTNET_CLOSE_REQUIRED"
    return "BRACKET_OBSERVED_MANUALLY_CLOSE_AT_END_OF_TRIAL"


def main(argv=None):
    parser=argparse.ArgumentParser(description="One human-supervised $20 SOL TESTNET long bracket; no strategy authority")
    modes=parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--preview",action="store_true")
    modes.add_argument("--supervised-execute",action="store_true")
    args=parser.parse_args(argv)
    try:
        account=pwd.getpwnam("testadmin")
        if os.getuid()!=account.pw_uid or os.getuid()==0:
            raise TrialHold("HOLD: run as dedicated non-root testadmin")
        if args.supervised_execute and REVIEW_HOLD:
            raise TrialHold("HOLD: supervised trial transport not released")
        if args.supervised_execute and not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise TrialHold("HOLD: interactive operator required")
        if importlib.metadata.version("hyperliquid-python-sdk")!=SDK_VERSION_REVIEWED:
            raise TrialHold("HOLD: pinned SDK version not installed")
        manifest=_measure(Path(__file__).resolve().parents[1],owner=0)
        _old_state_held()
        mid,decimals,asset=_snapshot()
        plan=build_plan(mid=mid,decimals=decimals,asset=asset,manifest=manifest,
            now=int(time.time()),request_id=secrets.token_hex(16))
        action=_wire(plan)
        print(json.dumps({"plan":asdict(plan),"scope":"TESTNET_VIRTUAL_ONLY_LONG_TRANSPORT_FIXTURE",
            "sha256":_digest(asdict(plan))},indent=2,sort_keys=True),flush=True)
        if args.preview:
            print("HOLD: read-only preview; no trade")
            return 0
        phrase="TESTNET SOL LONG "+_digest(asdict(plan))[:12]
        print("By approving, confirm your Testnet UI is open, you can manually close/cancel, and all other agents/senders are idle.")
        print("Original watchdog incident remains unresolved. Missing protection => inspect/close manually; no retry.")
        if input("Approve only this exact virtual-funds plan: type "+phrase+"\n")!=phrase:
            raise TrialHold("HOLD: operator did not approve")
        _old_state_held()
        _fresh(plan,_snapshot(),int(time.time()))
        if _measure(Path(__file__).resolve().parents[1],owner=0)!=plan.manifest:
            raise TrialHold("HOLD: reviewed package changed")
        wallet=load_local_agent()
        from hyperliquid.utils.signing import sign_l1_action
        response=_submit(plan=plan,action=action,wallet=wallet,directory=TRIAL_DIR,
            sign=sign_l1_action,post=_post,clock=time.time)
        result=_observe(plan,response)
        _write_once(TRIAL_DIR,"observation.json",{"status":result})
        print(result)
        return 0 if result.startswith(("FLAT_OBSERVED","BRACKET_OBSERVED")) else 3
    except (Exception, KeyboardInterrupt):
        # Never output exception details: signer, HTTP or wallet errors can
        # contain sensitive values. Determine whether an attempt was consumed.
        if os.path.lexists(TRIAL_DIR):
            print("HOLD: trial attempt consumed or outcome unknown. Inspect Testnet UI, manually manage exposure; NEVER RETRY.")
        else:
            print("HOLD: trial preconditions not met or approval not provided; no attempt recorded.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
