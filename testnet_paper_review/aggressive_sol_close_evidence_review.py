"""Held model-close wire and public Testnet terminal evidence review.

No signing or /exchange endpoint. One exact reduce-only IOC review claim
can be associated with an already owned long. A full ACK is not sufficient:
the fixed public Testnet reader requires both flat views, exact order
status and cross-checked unaggregated fills. No close authority or retries.
"""
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
import hashlib
import http.client
import json
import ssl
import time

from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_ack_review as ack
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import supervised_sol_autoexit_trial as automatic
from testnet_paper_review.offline_daily_bracket_plan import _price
from testnet_paper_review.offline_order_guard import TESTNET_ACCOUNT, TESTNET_ENDPOINT
from testnet_paper_review.testnet_daily_readonly_preflight import fetch_public_info
from testnet_paper_review.testnet_public_sol_market import fetch_public_market
from testnet_paper_review.testnet_sdk_wire_adapter import _asset_id

HOST = "api.hyperliquid-testnet.xyz"
MAX_WINDOW_MS = 7*24*60*60*1000
CLOSE_TTL_MS = 10000
READ_BUDGET = 15
MODEL_RESULT = "AGGRESSIVE_MODEL_REDUCE_ONLY_CLOSE_FILL_VERIFIED"
OTHER_RESULT = "OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT"
SCOPE = "AGGRESSIVE_SOL_VIRTUAL_MODEL_CLOSE_REVIEW_ONLY"
REVIEW_HOLD = True


class CloseHold(RuntimeError):
    pass


@dataclass(frozen=True)
class CloseIntent:
    entry_sha256: str
    bar_close_ms: int
    endpoint: str
    account: str
    asset: int
    quantity: str
    reference: str
    limit_floor: str
    nonce_ms: int
    expires_ms: int
    cloid: str
    scope: str = SCOPE


def build_close(plan, *, bar_close_ms, reference, decimals, asset, now_ms):
    """Pure quote-bound shape; no executable authorization or signer."""
    trial._validate_plan(plan,plan.expires-trial.TTL)
    if (type(now_ms) is not int or now_ms < (plan.expires-trial.TTL)*1000
            or now_ms+ CLOSE_TTL_MS > (plan.expires-trial.TTL)*1000+MAX_WINDOW_MS
            or type(asset) is not int or asset!=plan.asset
            or type(decimals) is not int or decimals!=plan.decimals):
        raise CloseHold("HOLD: model close identity, metadata or evidence window differs")
    # Require the latest completed 30-minute UTC candle at the time of this intent.
    from testnet_paper_review.aggressive_sol_signal_review import completed_bar_ms
    bar=completed_bar_ms(now_ms//1000)
    if type(bar_close_ms) is not int or bar_close_ms!=bar:
        raise CloseHold("HOLD: wrong completed model exit candle")
    mid=ack._decimal(reference)
    if not Decimal(1)<=mid<=Decimal(10000):
        raise CloseHold("HOLD: reference outside reviewed fixture bounds")
    # Same explicit buffered downside limit as the tested transport, relative
    # to the FRESH exit quote, not the original entry or protective floor.
    floor=_price(mid*(1-trial.EXIT_LIMIT_BUFFER),decimals=6-decimals,round_up=False)
    identity=trial._digest(asdict(plan))
    seed=trial._digest({"entry":identity,"bar":bar,"reference":reference,
                       "floor":floor,"nonce_ms":now_ms,"scope":SCOPE})
    cloid="0x"+hashlib.sha256((seed+":model-close").encode("ascii")).hexdigest()[:32]
    return CloseIntent(identity,bar,TESTNET_ENDPOINT,TESTNET_ACCOUNT,asset,
                       plan.quantity,reference,floor,now_ms,now_ms+CLOSE_TTL_MS,cloid)


def _wire_decimal(value):
    text=format(ack._decimal(value),"f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def close_wire(plan,intent):
    if type(intent) is not CloseIntent or intent!=build_close(plan,bar_close_ms=intent.bar_close_ms,
            reference=intent.reference,decimals=plan.decimals,asset=intent.asset,now_ms=intent.nonce_ms):
        raise CloseHold("HOLD: changed model close intent")
    if intent.cloid in {row["cloid"] for row in trial._bundle(plan).orders}:
        raise CloseHold("HOLD: close cloid collides with protected bracket")
    return {"type":"order","orders":[{"a":intent.asset,"b":False,
        "p":_wire_decimal(intent.limit_floor),"s":_wire_decimal(intent.quantity),"r":True,"t":{"limit":{"tif":"Ioc"}},
        "c":intent.cloid}],"grouping":"na"}


def validate_close_wire(plan,intent,action):
    expected=close_wire(plan,intent)
    if type(action) is not dict or set(action)!=set(expected) or type(action["orders"]) is not list or len(action["orders"])!=1:
        raise CloseHold("HOLD: unexpected model close wire")
    order=action["orders"][0]
    if (type(order) is not dict or set(order)!=set(expected["orders"][0])
            or type(order["a"]) is not int or order["b"] is not False or order["r"] is not True
            or action!=expected):
        raise CloseHold("HOLD: exact reduce-only IOC wire differs")


def read_close_quote():
    """Fresh public SOL metadata/reference; no order endpoint or account change."""
    asset,decimals=_asset_id(fetch_public_market("meta"))
    mid=fetch_public_market("allMids").get("SOL")
    if not Decimal(1)<=ack._decimal(mid)<=Decimal(10000):
        raise CloseHold("HOLD: invalid SOL midpoint")
    return mid,decimals,asset


def decode_close_ack(plan,intent,response):
    close_wire(plan,intent)
    try:
        statuses=response["response"]["data"]["statuses"]
        if (type(response) is not dict or response.get("status")!="ok"
                or type(statuses) is not list or len(statuses)!=1
                or type(statuses[0]) is not dict or set(statuses[0])!={"filled"}):
            raise CloseHold("HOLD: full model close ACK absent")
        fill=statuses[0]["filled"]
        px=ack._decimal(fill["avgPx"])
        if (ack._decimal(fill["totalSz"])!=ack._decimal(intent.quantity)
                or px<ack._decimal(intent.limit_floor)
                or ("cloid" in fill and fill["cloid"]!=intent.cloid)):
            raise CloseHold("HOLD: model close ACK quantity, price or ID mismatch")
        return ack._oid(fill["oid"]),px
    except (KeyError,TypeError,AttributeError,ArithmeticError,ValueError) as exc:
        raise CloseHold("HOLD: malformed model close ACK") from exc


def reconcile_model_close(attempt,response,*,intent,action,close_response,close_status,
                          children,fills,before,after,end_ms):
    """Independent model-close proof; a manual or protective exit is not this."""
    _,start=exits._prepared(attempt)
    plan=trial.TrialPlan(**attempt["plan"])
    validate_close_wire(plan,intent,action)
    if type(end_ms) is not int or not intent.nonce_ms<=end_ms<=start+MAX_WINDOW_MS:
        raise CloseHold("HOLD: model close evidence outside bounded window")
    oid,avg=decode_close_ack(plan,intent,close_response)
    try:
        if close_status["status"]!="order":
            raise CloseHold("HOLD: model closing order not found")
        record=close_status["order"];order=record["order"]
        if (record["status"]!="filled" or ack._oid(order["oid"])!=oid
                or order["cloid"]!=intent.cloid or order["coin"]!="SOL"
                or order["side"]!="A" or order["reduceOnly"] is not True
                or order["isTrigger"] is not False
                or ("tif" in order and order["tif"]!="Ioc")
                or ack._decimal(order["sz"])!=0
                or ack._decimal(order["origSz"])!=ack._decimal(intent.quantity)
                or ack._decimal(order["limitPx"])!=ack._decimal(intent.limit_floor)):
            raise CloseHold("HOLD: historical model close differs")
        exits._time(order["timestamp"],intent.nonce_ms,intent.expires_ms)
        exits._time(record["statusTimestamp"],order["timestamp"],end_ms)
        base=exits._reconcile_window(attempt,response,children,fills,before,after,
                                    end_ms=end_ms,cleanup_only=False,window_ms=MAX_WINDOW_MS)
        if base.result!=OTHER_RESULT:
            raise CloseHold("HOLD: not the model close; protective or other exit")
        closed=[f for f in fills if f["dir"]=="Close Long"]
        if (not closed or any(f["oid"]!=oid or not intent.nonce_ms<=f["time"]<=intent.expires_ms
                               or ack._decimal(f["px"])<ack._decimal(intent.limit_floor) for f in closed)
                or sum(ack._decimal(f["sz"])*ack._decimal(f["px"]) for f in closed)
                    !=ack._decimal(intent.quantity)*avg):
            raise CloseHold("HOLD: actual close fills do not match exact ACK")
        return replace(base,result=MODEL_RESULT)
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError,IndexError) as exc:
        raise CloseHold("HOLD: malformed model close evidence") from exc


def _fill_query(start,end,*,recent):
    if type(start) is not int or type(end) is not int or not 0<start<end<=start+MAX_WINDOW_MS:
        raise CloseHold("HOLD: invalid public fill history interval")
    if type(recent) is not bool:
        raise CloseHold("HOLD: invalid public fill history mode")
    body={"type":"userFills" if recent else "userFillsByTime",
          "user":TESTNET_ACCOUNT,"aggregateByTime":False}
    if not recent:body.update(startTime=start,endTime=end)
    return body


def fetch_history(start,end,*,recent,connection_factory=None):
    """Exactly one fixed public Testnet /info read, no truncation/retry."""
    body=_fill_query(start,end,recent=recent)
    if connection_factory is None:
        connection_factory=lambda:http.client.HTTPSConnection(HOST,443,timeout=8,
            context=ssl.create_default_context())
    conn=connection_factory()
    try:
        conn.request("POST","/info",body=trial._canonical(body),
                     headers={"Content-Type":"application/json","Connection":"close"})
        res=conn.getresponse()
        if res.status!=200:raise CloseHold("HOLD: public fill history unavailable")
        raw=res.read(exits.MAX_FILL_BYTES+1)
        if len(raw)>exits.MAX_FILL_BYTES:raise CloseHold("HOLD: oversized fill history")
        rows=json.loads(raw.decode("utf-8"))
        if type(rows) is not list or len(rows)>=exits.MAX_FILLS:
            raise CloseHold("HOLD: capped or invalid fill history")
        return rows
    finally:
        conn.close()


def corroborate_history(start,end,timed,recent):
    """Require matching histories; reject capped, duplicate or post-window fills.

    The exact entry anchor/full position chain is separately required by the
    exit proof. This intentionally rejects high-activity accounts rather than
    assume missing pages. It is not a guarantee about exchange retention.
    """
    _fill_query(start,end,recent=False)
    def index(rows,*,filter_old):
        if type(rows) is not list or len(rows)>=exits.MAX_FILLS:
            raise CloseHold("HOLD: capped fill view")
        out={};seen=set()
        for f in rows:
            if type(f) is not dict:raise CloseHold("HOLD: malformed fill view")
            tid=ack._oid(f.get("tid"));stamp=f.get("time")
            if tid in seen or type(stamp) is not int or not 0<stamp<=end:
                raise CloseHold("HOLD: duplicate, future or post-window fill")
            seen.add(tid)
            if stamp<start:
                if filter_old:continue
                raise CloseHold("HOLD: time-bounded response outside interval")
            out[tid]=f
        return out
    a=index(timed,filter_old=False);b=index(recent,filter_old=True)
    if not a or a!=b:raise CloseHold("HOLD: public fill histories disagree")
    return list(a.values())


def _historical_protective_child(source, ack_oid, result, start, end):
    """Recognize the exact filled trigger's observed post-trigger shape.

    The Testnet 2026-12-23 stop kept its original client/exchange identity,
    reduce-only side/type/quantity, but returned isTrigger=False,
    triggerPx=0, triggerCondition=Triggered, tif=Gtc and a rewritten limit.
    This alternate representation applies ONLY to fully filled terminal
    grouped market triggers; all live/canceled child checks stay unchanged.
    The existing fill chain must still satisfy the ORIGINAL approved floor.
    """
    if type(result) is not dict or result.get("status")!="order":
        return exits._child(source,ack_oid,result,start,end)
    e=result["order"];o=e["order"]
    if o.get("isTrigger") is not False:
        return exits._child(source,ack_oid,result,start,end)
    t=source["order_type"]["trigger"]
    oid=ack._oid(o["oid"])
    placed=exits._time(o["timestamp"],start,end)
    exits._time(e["statusTimestamp"],placed,end)
    if (e["status"]!="filled" or (ack_oid is not None and ack_oid!=oid)
            or o["cloid"]!=source["cloid"] or t["isMarket"] is not True
            or o["coin"]!="SOL" or o["side"]!="A" or o["reduceOnly"] is not True
            or o["orderType"]!=("Stop Market" if t["tpsl"]=="sl" else "Take Profit Market")
            or o["triggerCondition"]!="Triggered" or o["tif"]!="Gtc"
            or o["isPositionTpsl"] is not False or o["children"]!=[]
            or ack._decimal(o["origSz"])!=ack._decimal(source["sz"])
            or ack._decimal(o["sz"])!=0 or ack._decimal(o["triggerPx"])!=0
            or not 0<ack._decimal(o["limitPx"])<=ack._decimal(source["limit_px"])):
        raise exits.ExitHold("HOLD: rewritten filled trigger identity or terminal shape differs")
    return oid,"filled",placed


def reconcile_protective(attempt,response,children,fills,before,after,*,end_ms):
    """Aggressive-only terminal proof, retaining the original fill constraints."""
    proof=exits._reconcile_window(attempt,response,children,fills,before,after,
                end_ms=end_ms,cleanup_only=False,window_ms=MAX_WINDOW_MS,
                child_validator=_historical_protective_child)
    if proof.result not in automatic.EXIT_RESULTS:
        raise exits.ExitHold("HOLD: Aggressive protective exit not independently established")
    return proof


def collect_terminal(attempt,response,*,intent=None,action=None,close_response=None,
                      fetch_account=fetch_public_info,fetch_status=ack.fetch_order_status,
                      history=fetch_history,clock=time.time,mono=time.monotonic,budget=automatic._bounded):
    """Collect independently and verify in one bounded read-only review cycle."""
    bundle,start=exits._prepared(attempt)
    ack.decode_trial_ack(response,bundle)
    plan=trial.TrialPlan(**attempt["plan"])
    trial._validate_plan(plan,plan.expires-trial.TTL)
    if (intent is None)!=(action is None) or (intent is None)!=(close_response is None):
        raise CloseHold("HOLD: incomplete model-close evidence binding")
    if intent is not None:
        validate_close_wire(plan,intent,action);decode_close_ack(plan,intent,close_response)
    began=mono()
    def snapshot():
        return tuple(fetch_account(k) for k in ("clearinghouseState","openOrders","frontendOpenOrders"))
    with budget(READ_BUDGET):
        before=snapshot();exits._flat(before)
        children=tuple(fetch_status(s["cloid"]) for s in bundle.orders[1:])
        close_status=fetch_status(intent.cloid) if intent is not None else None
        # The inclusive end is sampled after statuses and before both fill
        # reads. A later fill in recent history or non-flat after view holds.
        end=int(clock()*1000)
        _fill_query(start,end,recent=False)
        timed=history(start,end,recent=False);recent=history(start,end,recent=True)
        fills=corroborate_history(start,end,timed,recent)
        after=snapshot();exits._flat(after)
    if not 0<=mono()-began<=READ_BUDGET or not 0<=int(clock()*1000)-end<=READ_BUDGET*1000:
        raise CloseHold("HOLD: stale terminal read")
    evidence={"children":children,"fills":fills,"before":before,"after":after,"end_ms":end}
    if intent is None:
        proof=reconcile_protective(attempt,response,**evidence)
    else:
        evidence["close_status"]=close_status
        proof=reconcile_model_close(attempt,response,intent=intent,action=action,
                                    close_response=close_response,**evidence)
    # Persist both cross-check views for the later journal replay; these
    # may exceed a journal event limit, in which case stay held.
    return proof,{**evidence,"timed_history":timed,"recent_history":recent}
