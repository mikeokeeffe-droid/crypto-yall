"""Read-only acknowledgement and exact child order review for the supervised trial.

Testnet returned a full entry fill and two literal `waitingForTrigger` statuses.
Those statuses acknowledge trigger orders but contain no order IDs. They are
NOT live protective evidence. Resolve each separately by the approved cloid;
only an exact open reduce-only trigger bound to an account-wide order view is
accepted as an observed bracket. No signing, trading, retry or journal writes.
"""
from dataclasses import dataclass
from decimal import Decimal
import http.client
import json
import re
import ssl

from testnet_paper_review.offline_order_guard import TESTNET_ACCOUNT, TESTNET_ENDPOINT
from testnet_paper_review.offline_client_order_bundle import OfflineClientOrderBundle

HOST="api.hyperliquid-testnet.xyz"
MAX_BYTES=65536
CLOID=re.compile(r"0x[0-9a-f]{32}\Z")
NUMBER=re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]{1,8})?\Z")


class AckHold(RuntimeError):
    pass


def _decimal(value):
    if type(value) is not str or NUMBER.fullmatch(value) is None:
        raise AckHold("HOLD: malformed order decimal")
    number=Decimal(value)
    if not number.is_finite():
        raise AckHold("HOLD: non-finite order decimal")
    return number


def _oid(value):
    if type(value) is not int or not 1<=value<=2**64-1:
        raise AckHold("HOLD: invalid exchange order ID")
    return value


@dataclass(frozen=True)
class TrialAck:
    entry_oid: int
    child_ack_oids: tuple[int|None,int|None]
    full_entry_fill: bool=True
    live_protection_verified: bool=False


def decode_trial_ack(response,bundle):
    """Recognise exact full fill + two acknowledged children, NEVER live proof."""
    try:
        if (type(bundle) is not OfflineClientOrderBundle or bundle.endpoint!=TESTNET_ENDPOINT
                or bundle.account.lower()!=TESTNET_ACCOUNT.lower() or bundle.grouping!="normalTpsl"
                or len(bundle.orders)!=3 or type(response) is not dict or response.get("status")!="ok"):
            raise AckHold("HOLD: wrong account or unsupported acknowledgement")
        statuses=response["response"]["data"]["statuses"]
        if type(statuses) is not list or len(statuses)!=3 or type(statuses[0]) is not dict or set(statuses[0])!={"filled"}:
            raise AckHold("HOLD: incomplete grouped response")
        entry=statuses[0]["filled"]; source=bundle.orders[0]
        if (type(entry) is not dict or source.get("coin")!="SOL" or source.get("is_buy") is not True
                or source.get("reduce_only") is not False or source.get("order_type")!={"limit":{"tif":"Ioc"}}
                or _decimal(entry["totalSz"])!=_decimal(source["sz"])
                or not Decimal(0)<_decimal(entry["avgPx"])<=_decimal(source["limit_px"])
                or ("cloid" in entry and entry["cloid"]!=source["cloid"])):
            raise AckHold("HOLD: partial, wrong or unbounded entry fill")
        parent=_oid(entry["oid"]); ids=[]; seen={parent}
        for status,source,kind in zip(statuses[1:],bundle.orders[1:],("tp","sl"),strict=True):
            trig=source["order_type"]["trigger"]
            if (source.get("coin")!="SOL" or source.get("is_buy") is not False
                    or source.get("reduce_only") is not True or trig.get("isMarket") is not True
                    or trig.get("tpsl")!=kind or type(source.get("cloid")) is not str
                    or not CLOID.fullmatch(source["cloid"])):
                raise AckHold("HOLD: unsupported protective order identity")
            if type(status) is str and status=="waitingForTrigger":
                ids.append(None) # deliberately no fabricated OID
            elif type(status) is dict and set(status)=={"resting"}:
                resting=status["resting"]
                if type(resting) is not dict or ("cloid" in resting and resting["cloid"]!=source["cloid"]):
                    raise AckHold("HOLD: mismatched resting child")
                child=_oid(resting["oid"])
                if child in seen:raise AckHold("HOLD: duplicate ACK order ID")
                seen.add(child);ids.append(child)
            else:raise AckHold("HOLD: unaccepted protective child")
        if len({o["cloid"] for o in bundle.orders})!=3:
            raise AckHold("HOLD: duplicate client IDs")
        return TrialAck(parent,tuple(ids))
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError) as exc:
        raise AckHold("HOLD: malformed grouped acknowledgement") from exc


def fetch_order_status(cloid):
    """One fixed public Testnet orderStatus read, only a valid client order ID."""
    if type(cloid) is not str or not CLOID.fullmatch(cloid):
        raise AckHold("HOLD: invalid client order ID")
    conn=http.client.HTTPSConnection(HOST,443,timeout=8,context=ssl.create_default_context())
    try:
        payload=json.dumps({"type":"orderStatus","user":TESTNET_ACCOUNT,"oid":cloid},separators=(",",":")).encode("ascii")
        conn.request("POST","/info",body=payload,headers={"Content-Type":"application/json","Accept":"application/json","Connection":"close"})
        response=conn.getresponse()
        if response.status!=200:raise AckHold("HOLD: order status read rejected")
        raw=response.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES:raise AckHold("HOLD: order status response oversized")
        value=json.loads(raw.decode("utf-8"))
        if type(value) is not dict:raise AckHold("HOLD: invalid order status response")
        return value
    except (OSError,ValueError,TypeError,http.client.HTTPException) as exc:
        raise AckHold("HOLD: order status unavailable") from exc
    finally:conn.close()


def resolve_live_child(source,ack_oid,result):
    """Return independently resolved OID only for exact, CURRENT OPEN child."""
    try:
        if type(result) is not dict or result.get("status")!="order":
            raise AckHold("HOLD: protective client order not found")
        envelope=result["order"]; row=envelope["order"]; trig=source["order_type"]["trigger"]
        kind="Take Profit Market" if trig["tpsl"]=="tp" else "Stop Market"
        oid=_oid(row["oid"])
        if (envelope.get("status")!="open" or (ack_oid is not None and ack_oid!=oid)
                or row.get("cloid")!=source["cloid"] or row.get("coin")!="SOL" or row.get("side")!="A"
                or row.get("reduceOnly") is not True or row.get("isTrigger") is not True
                or row.get("orderType")!=kind or _decimal(row["origSz"])!=_decimal(source["sz"])
                or _decimal(row["sz"])!=_decimal(source["sz"])
                or _decimal(row["limitPx"])!=_decimal(source["limit_px"])
                or _decimal(row["triggerPx"])!=_decimal(trig["triggerPx"])):
            raise AckHold("HOLD: child not exact, live and reduce-only")
        return oid
    except (KeyError,TypeError,ValueError,AttributeError,ArithmeticError) as exc:
        raise AckHold("HOLD: malformed protective order record") from exc
