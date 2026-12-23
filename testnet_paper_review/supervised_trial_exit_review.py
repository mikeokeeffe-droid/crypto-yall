"""Public Testnet exit reconciliation: evidence only, never order authority.

Accepts a preserved supervised trial attempt and ACK. Requires exact child
identities, unaggregated full fill history and two flat account-wide views.
An unrelated closing order is NOT evidence of a protective exit. No SDK,
signer, order endpoint, journal write or recovery transition is used.
"""
import argparse
from dataclasses import asdict, dataclass
from decimal import Decimal
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import stat
import time

from testnet_paper_review.offline_order_guard import TESTNET_ACCOUNT, TESTNET_ENDPOINT
from testnet_paper_review.offline_client_order_bundle import OfflineClientOrderBundle
from testnet_paper_review.supervised_trial_ack_review import (
    AckHold, decode_trial_ack, fetch_order_status, _decimal, _oid,
)
from testnet_paper_review.testnet_daily_readonly_preflight import (
    ReadOnlyError, fetch_public_info, verify_consistent_order_views,
)

HOST = "api.hyperliquid-testnet.xyz"
PRIOR_TRIAL = Path("/home/testadmin/crypto-yall-supervised-testnet-trial")
MAX_RECORD_BYTES = 65536
MAX_FILL_BYTES = 512 * 1024
MAX_FILLS = 2000
WINDOW_MS = 30 * 60 * 1000
CLEANUP_WINDOW_MS = 90 * 60 * 1000
CLEANUP_RESULT = "POST_TRIAL_OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT"
TTL = 60
SIBLING_TERMINAL = frozenset(("siblingFilledCanceled", "reduceOnlyCanceled"))
EXECUTED = frozenset(("triggered", "filled"))
PLAN_FIELDS = frozenset(("account", "endpoint", "agent", "request_id", "manifest",
    "reference", "decimals", "asset", "expires", "quantity", "entry", "take",
    "stop", "take_limit", "stop_limit", "notional"))


class ExitHold(RuntimeError):
    pass


@dataclass(frozen=True)
class ExitReview:
    result: str
    exit_quantity: str
    positions: int = 0
    open_orders: int = 0
    may_trade: bool = False
    may_close: bool = False
    status: str = "REVIEW_ONLY_HOLD"


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def _hex(value, length):
    return type(value) is str and re.fullmatch(r"[a-f0-9]{%s}" % length, value) is not None


def _prepared(attempt):
    """Reconstruct inert source rows from the exact recorded plan and action."""
    p = attempt["plan"]
    if (type(attempt) is not dict or set(attempt) != {"plan", "action", "scope", "approval_sha256"}
            or attempt["scope"] != "SUPERVISED_TESTNET_ONLY_NO_RETRY"
            or type(p) is not dict or set(p) != PLAN_FIELDS
            or p["account"] != TESTNET_ACCOUNT or p["endpoint"] != TESTNET_ENDPOINT
            or not _hex(p["request_id"], 32) or not _hex(p["manifest"], 64)
            or type(p["agent"]) is not str or re.fullmatch(r"0x[0-9a-fA-F]{40}", p["agent"]) is None
            or type(p["expires"]) is not int or p["expires"] <= TTL
            or type(p["decimals"]) is not int or not 0 <= p["decimals"] <= 5
            or type(p["asset"]) is not int or not 0 <= p["asset"] < 10000):
        raise ExitHold("HOLD: invalid preserved trial")
    identity = _digest(p)
    if attempt["approval_sha256"] != identity:
        raise ExitHold("HOLD: plan digest does not match preserved approval")
    qty, entry, ref, take, stop, tl, sl, ntl = (
        _decimal(p[k]) for k in ("quantity", "entry", "reference", "take", "stop",
                                 "take_limit", "stop_limit", "notional"))
    if not (qty > 0 and qty == qty.quantize(Decimal(1).scaleb(-p["decimals"]))
            and 12 <= ntl == qty * entry <= 20 and 0 < sl < stop < ref < take
            and 0 < tl < take and ref <= entry):
        raise ExitHold("HOLD: invalid trial size/prices")
    def row(role, buy, price, order_type, reduce):
        return {"coin": "SOL", "is_buy": buy, "sz": p["quantity"], "limit_px": price,
            "order_type": order_type, "reduce_only": reduce,
            "cloid": "0x" + hashlib.sha256((identity + ":" + role).encode("ascii")).hexdigest()[:32]}
    rows = (row("entry", True, p["entry"], {"limit": {"tif": "Ioc"}}, False),
            row("tp", False, p["take_limit"], {"trigger": {"triggerPx": p["take"], "isMarket": True, "tpsl": "tp"}}, True),
            row("sl", False, p["stop_limit"], {"trigger": {"triggerPx": p["stop"], "isMarket": True, "tpsl": "sl"}}, True))
    action = attempt["action"]
    if (type(action) is not dict or set(action) != {"type", "orders", "grouping"}
            or action["type"] != "order" or action["grouping"] != "normalTpsl"
            or type(action["orders"]) is not list or len(action["orders"]) != 3):
        raise ExitHold("HOLD: recorded action is not the approved bracket")
    for src, wire in zip(rows, action["orders"], strict=True):
        if (type(wire) is not dict or set(wire) != {"a", "b", "p", "s", "r", "t", "c"}
                or type(wire["a"]) is not int or wire["a"] != p["asset"]
                or wire["b"] is not src["is_buy"] or wire["r"] is not src["reduce_only"]
                or wire["c"] != src["cloid"] or _decimal(wire["p"]) != _decimal(src["limit_px"])
                or _decimal(wire["s"]) != qty):
            raise ExitHold("HOLD: recorded wire order not bound to plan")
        if "limit" in src["order_type"]:
            if wire["t"] != src["order_type"]:
                raise ExitHold("HOLD: recorded entry changed")
        else:
            t = wire["t"]["trigger"]; expected = src["order_type"]["trigger"]
            if (set(wire["t"]) != {"trigger"} or set(t) != set(expected)
                    or t["isMarket"] is not True or t["tpsl"] != expected["tpsl"]
                    or _decimal(t["triggerPx"]) != _decimal(expected["triggerPx"])):
                raise ExitHold("HOLD: recorded trigger changed")
    return OfflineClientOrderBundle(identity, p["account"], p["endpoint"], p["request_id"],
        p["manifest"][:40], "normalTpsl", rows), (p["expires"]-TTL)*1000


def _time(value, start, end):
    if type(value) is not int or not start <= value <= end:
        raise ExitHold("HOLD: invalid evidence timestamp")
    return value


def _child(source, ack_oid, result, start, end):
    if type(result) is not dict or result.get("status") != "order":
        raise ExitHold("HOLD: unknown child identity")
    e = result["order"]; o = e["order"]; t = source["order_type"]["trigger"]
    oid = _oid(o["oid"])
    placed = _time(o["timestamp"], start, end)
    _time(e["statusTimestamp"], placed, end)
    if ((ack_oid is not None and ack_oid != oid) or o["cloid"] != source["cloid"]
            or o["coin"] != "SOL" or o["side"] != "A" or o["reduceOnly"] is not True
            or o["isTrigger"] is not True
            or o["orderType"] != ("Take Profit Market" if t["tpsl"]=="tp" else "Stop Market")
            or _decimal(o["origSz"]) != _decimal(source["sz"])
            or not 0 <= _decimal(o["sz"]) <= _decimal(source["sz"])
            or _decimal(o["triggerPx"]) != _decimal(t["triggerPx"])
            or _decimal(o["limitPx"]) != _decimal(source["limit_px"])):
        raise ExitHold("HOLD: historical child does not match exact order")
    return oid, e["status"], placed


def _flat(snapshot):
    state, basic, detailed = snapshot
    if (type(state) is not dict or type(state.get("assetPositions")) is not list
            or state["assetPositions"] or verify_consistent_order_views(basic, detailed) != 0):
        raise ExitHold("HOLD: account-wide flatness not established")


def _window(cleanup_only):
    if type(cleanup_only) is not bool:
        raise ExitHold("HOLD: invalid evidence mode")
    return CLEANUP_WINDOW_MS if cleanup_only else WINDOW_MS


def reconcile(attempt, response, children, fills, before, after, *, end_ms, cleanup_only=False):
    """Keep the original short supervised evidence window unchanged."""
    return _reconcile_window(attempt,response,children,fills,before,after,end_ms=end_ms,
                             cleanup_only=cleanup_only,window_ms=_window(cleanup_only))


def reconcile_daily_protective(attempt,response,children,fills,before,after,*,end_ms):
    """Separate *inert* seven-day Daily evidence fixture proof.

    Callers must supply complete, independently read, unaggregated fills for
    the whole interval. No request/pagination adapter, permission, timer or
    forced exit rule is added. A manual/other order is not acceptable.
    The existing supervised reader and limits are unchanged.
    """
    result=_reconcile_window(attempt,response,children,fills,before,after,end_ms=end_ms,
                             cleanup_only=False,window_ms=7*24*60*60*1000)
    if result.result not in ("TAKE_PROFIT_FILL_VERIFIED","STOP_LOSS_FILL_VERIFIED"):
        raise ExitHold("HOLD: Daily protective exit not independently established")
    return result


def _reconcile_window(attempt, response, children, fills, before, after, *, end_ms, cleanup_only,window_ms,child_validator=_child):
    """Only prove closure by an exact child OID, never infer from price/trigger."""
    try:
        bundle, start = _prepared(attempt)
        if type(end_ms) is not int or not start < end_ms <= start + window_ms:
            raise ExitHold("HOLD: invalid bounded fill window")
        ack = decode_trial_ack(response, bundle)
        qty = _decimal(bundle.orders[0]["sz"])
        _flat(before); _flat(after)
        if type(children) not in (tuple, list) or len(children) != 2:
            raise ExitHold("HOLD: both historical child records required")
        records = tuple(child_validator(s, aid, c, start, end_ms) for s, aid, c in
                        zip(bundle.orders[1:], ack.child_ack_oids, children, strict=True))
        if len({ack.entry_oid, records[0][0], records[1][0]}) != 3:
            raise ExitHold("HOLD: duplicate exchange IDs")
        if type(fills) is not list or not 1 <= len(fills) < MAX_FILLS:
            raise ExitHold("HOLD: missing or potentially truncated fills")
        entries, exits, seen = [], [], set()
        for f in fills:
            if type(f) is not dict or f["coin"] != "SOL":
                raise ExitHold("HOLD: foreign or malformed fill during supervised window")
            oid = _oid(f["oid"]); tid = _oid(f["tid"])
            when = _time(f["time"], start, end_ms)
            size = _decimal(f["sz"]); price = _decimal(f["px"]); pre = _decimal(f["startPosition"])
            if tid in seen or size <= 0 or price <= 0:
                raise ExitHold("HOLD: duplicate/invalid fill")
            seen.add(tid)
            if oid == ack.entry_oid and f["side"] == "B" and f["dir"] == "Open Long":
                if price > _decimal(bundle.orders[0]["limit_px"]):
                    raise ExitHold("HOLD: entry execution outside approved limit")
                entries.append((when, pre, size, price))
            elif oid != ack.entry_oid and f["side"] == "A" and f["dir"] == "Close Long":
                exits.append((when, pre, size, price, oid))
            else:
                raise ExitHold("HOLD: unrelated or non-closing execution")
        if not entries or not exits:
            raise ExitHold("HOLD: entry or full exit fill evidence absent")
        pos = Decimal(0)
        for when, pre, size, price in sorted(entries):
            if pre != pos:
                raise ExitHold("HOLD: inconsistent entry fill position chain")
            pos += size
        if pos != qty or sum(x[2]*x[3] for x in entries) != qty * _decimal(
                response["response"]["data"]["statuses"][0]["filled"]["avgPx"]):
            raise ExitHold("HOLD: entry fills do not reconcile with ACK")
        last_entry = max(x[0] for x in entries)
        # Descending prior position breaks same-timestamp split-fill ties.
        for when, pre, size, _, oid in sorted(exits, key=lambda x:(x[0], -x[1])):
            if when < last_entry or pre != pos or size > pos:
                raise ExitHold("HOLD: inconsistent close fill position chain")
            pos -= size
        if pos != 0:
            raise ExitHold("HOLD: exit not fully filled")
        ids = {x[4] for x in exits}
        if len(ids) != 1:
            raise ExitHold("HOLD: mixed exit order identities")
        oid = ids.pop()
        for i, (child, state, placed) in enumerate(records):
            if oid != child:
                continue
            if cleanup_only:
                raise ExitHold("HOLD: cleanup-only mode cannot verify automatic exit")
            if (state not in EXECUTED or records[1-i][1] not in SIBLING_TERMINAL
                    or any(x[0] < placed or x[3] < _decimal(bundle.orders[i+1]["limit_px"]) for x in exits)):
                raise ExitHold("HOLD: triggered child, sibling or execution not proven")
            return ExitReview("TAKE_PROFIT_FILL_VERIFIED" if i==0 else "STOP_LOSS_FILL_VERIFIED", str(qty))
        if all(r[1]=="reduceOnlyCanceled" for r in records):
            return ExitReview(CLEANUP_RESULT if cleanup_only else "OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT", str(qty))
        raise ExitHold("HOLD: exit identity cannot be linked to approved children")
    except (AckHold, ReadOnlyError, KeyError, TypeError, ValueError, AttributeError, ArithmeticError, IndexError) as exc:
        raise ExitHold("HOLD: malformed exit review evidence") from exc


def fetch_fills(start, end, *, cleanup_only=False):
    """One bounded unaggregated userFillsByTime query. Fixed Testnet /info."""
    if type(start) is not int or type(end) is not int or not 0 < start < end <= start+_window(cleanup_only):
        raise ExitHold("HOLD: invalid fill query time range")
    conn = http.client.HTTPSConnection(HOST, 443, timeout=8, context=ssl.create_default_context())
    try:
        body = _canonical({"type":"userFillsByTime", "user":TESTNET_ACCOUNT,
                           "startTime":start, "endTime":end, "aggregateByTime":False})
        conn.request("POST", "/info", body=body, headers={"Content-Type":"application/json","Connection":"close"})
        response = conn.getresponse()
        if response.status != 200:
            raise ExitHold("HOLD: fill history unavailable")
        raw = response.read(MAX_FILL_BYTES+1)
        if len(raw) > MAX_FILL_BYTES:
            raise ExitHold("HOLD: fill history exceeds bound")
        result = json.loads(raw.decode("utf-8"))
        if type(result) is not list or len(result) >= MAX_FILLS:
            raise ExitHold("HOLD: malformed or capped fill history")
        return result
    finally:
        conn.close()


def _read_record(fd, name):
    f = os.open(name, os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(f, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1
                or not 0 < info.st_size <= MAX_RECORD_BYTES):
            raise ExitHold("HOLD: unsafe trial evidence record")
        raw = stream.read(MAX_RECORD_BYTES+1)
        if len(raw)!=info.st_size:
            raise ExitHold("HOLD: trial record changed")
        return json.loads(raw.decode("utf-8"))


def read_prior_trial():
    fd = os.open(PRIOR_TRIAL, os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
            raise ExitHold("HOLD: unsafe preserved trial directory")
        return _read_record(fd, "attempt.json"), _read_record(fd, "response.json")
    finally:
        os.close(fd)


def review_once(attempt, response, *, now_ms, clock=time.monotonic, cleanup_only=False):
    bundle, start = _prepared(attempt)
    end = min(now_ms, start+_window(cleanup_only))
    if not start < end:
        raise ExitHold("HOLD: trial time window unavailable")
    began = clock()
    def snapshot():
        return tuple(fetch_public_info(kind) for kind in
                     ("clearinghouseState", "openOrders", "frontendOpenOrders"))
    before = snapshot()
    _flat(before)
    children = tuple(fetch_order_status(source["cloid"]) for source in bundle.orders[1:])
    fills = fetch_fills(start, end, cleanup_only=True) if cleanup_only else fetch_fills(start, end)
    after = snapshot()
    elapsed = clock()-began
    if not 0 <= elapsed <= 30:
        raise ExitHold("HOLD: stale comparison across public snapshots")
    return reconcile(attempt, response, children, fills, before, after, end_ms=end, cleanup_only=cleanup_only)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Review preserved SOL Testnet exit only, no order authority")
    parser.add_argument("--review-prior-trial", required=True, action="store_true")
    parser.parse_args(argv)
    try:
        result = review_once(*read_prior_trial(), now_ms=int(time.time()*1000))
        print(json.dumps(asdict(result), sort_keys=True))
        return 0
    except Exception:
        print("HOLD: exit evidence incomplete or inconsistent; no automatic-exit proof, no trade authority")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
