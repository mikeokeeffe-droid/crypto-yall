"""Public-only review of the original Hourly and 30-minute strategies.

This scanner imports only the actual pinned pure oscillator/indicator modules.
The old executors, loader and profiles are fingerprinted, not imported. The
original loader used the production public market feed; this distinct Testnet
review replaces only the data transport, not the strategy. No position reads,
credentials, Gists, live order endpoints, state writes or trading authority.
"""
from dataclasses import asdict, dataclass
from decimal import Decimal
import argparse
import ast
import hashlib
import http.client
import json
import math
from pathlib import Path
import ssl
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
HOST="api.hyperliquid-testnet.xyz"
SCOPE="ORIGINAL_INTRADAY_AGGRESSIVE_TESTNET_PUBLIC_REVIEW_ONLY"
HOUR_MS=3_600_000
LOOKBACK_HOURS=1000
MAX_BODY=2*1024*1024
MAX_SCAN_MS=120_000
ASSETS={"BTC-USD":"BTC","ETH-USD":"ETH","SOL-USD":"SOL","AVAX-USD":"AVAX",
        "LINK-USD":"LINK","SUI20947-USD":"SUI","XRP-USD":"XRP","ONDO-USD":"ONDO"}
MODES={"intraday":("1h",HOUR_MS),"aggressive":("30m",HOUR_MS//2)}
BLOBS={
    "intraday_strategy.py":"8ad689bfc22637341c0b8d8e0831458b267fe983",
    "aggressive_strategy.py":"9d309f2a51b7ea8c48a03a0f47b4ccc53dcda3b0",
    "indicators.py":"085bafd169513a371eae147ff71ec8df482ff4c0",
    "backtester.py":"04642c1a41696bb85004767ce85a994a274c7d87",
    "intraday_data_loader.py":"c43f2c79c869d18578488c96ca3b8762b0aae3ed",
    "intraday_executor.py":"2a3984dbe52dfa443de4823c157a22410974eb41",
    "aggressive_executor.py":"62bd386693c4c76517ba23fd7520b360f373c685",
    "hyperliquid_executor.py":"d98cba6e73507192f5155dfd7f2e414dddc7fcb4",
}


class ReviewHold(RuntimeError): pass


def now_ms():return time.time_ns()//1_000_000


def verify_sources(root=ROOT):
    for name,expected in BLOBS.items():
        p=Path(root)/name
        if not p.is_file() or p.is_symlink():raise ReviewHold("HOLD: pinned source missing")
        raw=p.read_bytes()
        if hashlib.sha1(b"blob "+str(len(raw)).encode("ascii")+b"\0"+raw).hexdigest()!=expected:
            raise ReviewHold("HOLD: original source changed")
    return True


def asset_profiles(root=ROOT):
    """Extract the original literal profiles without importing the backtester."""
    if verify_sources(root) is not True:raise ReviewHold("HOLD: unverified profile source")
    tree=ast.parse((Path(root)/"backtester.py").read_text())
    matches=[n.value for n in tree.body if isinstance(n,ast.Assign) and
             any(isinstance(t,ast.Name) and t.id=="ASSET_PROFILES" for t in n.targets)]
    if len(matches)!=1:raise ReviewHold("HOLD: missing original profiles")
    raw=ast.literal_eval(matches[0])
    out={}
    for profile in raw.values():
        allow=profile["allow_short"]
        if type(allow) is not bool:raise ReviewHold("HOLD: invalid short policy")
        for ticker in profile["tickers"]:
            if ticker in out:raise ReviewHold("HOLD: overlapping profiles")
            out[ticker]=allow
    if set(out)!=set(ASSETS) or any(out[t]!=(t in ("BTC-USD","ETH-USD")) for t in out):
        raise ReviewHold("HOLD: original short policy changed")
    return out


def _window(mode,anchor):
    if mode not in MODES or type(anchor) is not int or anchor<=LOOKBACK_HOURS*HOUR_MS:
        raise ReviewHold("HOLD: invalid scan boundary")
    interval,step=MODES[mode]
    cutoff=anchor//step*step
    return interval,step,cutoff-LOOKBACK_HOURS*HOUR_MS,cutoff


def _unique_pairs(pairs):
    out={}
    for k,v in pairs:
        if k in out:raise ReviewHold("HOLD: duplicate response field")
        out[k]=v
    return out


def fetch_candles(ticker,mode,anchor,*,connection_factory=None):
    if ticker not in ASSETS:raise ReviewHold("HOLD: unknown coin")
    interval,_,start,cutoff=_window(mode,anchor)
    payload={"type":"candleSnapshot","req":{"coin":ASSETS[ticker],"interval":interval,
                                            "startTime":start,"endTime":cutoff-1}}
    factory=connection_factory or (lambda:http.client.HTTPSConnection(HOST,443,timeout=10,
                                                                      context=ssl.create_default_context()))
    conn=factory()
    try:
        conn.request("POST","/info",body=json.dumps(payload,separators=(",",":")),
                     headers={"Content-Type":"application/json","Accept":"application/json"})
        response=conn.getresponse()
        if response.status!=200:raise ReviewHold("HOLD: Testnet candle query unavailable")
        length=response.getheader("Content-Length")
        if length is not None and (not length.isascii() or not length.isdecimal()
                                    or int(length)>MAX_BODY):
            raise ReviewHold("HOLD: oversized candle reply")
        body=response.read(MAX_BODY+1)
        if not 0<len(body)<=MAX_BODY:raise ReviewHold("HOLD: invalid candle reply size")
        return json.loads(body.decode("utf-8"),object_pairs_hook=_unique_pairs)
    finally:conn.close()


def _number(value,*,positive):
    if type(value) is not str or len(value)>64:
        raise ReviewHold("HOLD: malformed price/volume")
    try:
        v=Decimal(value);f=float(v)
    except (ValueError,ArithmeticError,OverflowError) as exc:
        raise ReviewHold("HOLD: invalid numeric market data") from exc
    if not v.is_finite() or not math.isfinite(f) or v<0 or positive and (v<=0 or f<=0):
        raise ReviewHold("HOLD: invalid numeric market data")
    return v,f


def closed_frame(rows,ticker,mode,anchor):
    """Require the full intended 1000h of consecutive, completed UTC bars.

    Unlike the legacy rolling loader, an unverified/missing Testnet hourly
    bar is not silently dropped or filled. The request ends at the completed
    boundary; an exact in-progress row can be discarded, never used.
    """
    import pandas as pd
    if ticker not in ASSETS:raise ReviewHold("HOLD: unknown coin")
    interval,step,start,cutoff=_window(mode,anchor)
    count=(cutoff-start)//step
    if type(rows) is not list or not count<=len(rows)<=count+1:
        raise ReviewHold("HOLD: incomplete candle history")
    candles={}
    seen=set()
    for r in rows:
        if (type(r) is not dict or not {"s","i","t","T","o","h","l","c","v","n"}<=r.keys()
                or r["s"]!=ASSETS[ticker] or r["i"]!=interval
                or type(r["t"]) is not int or type(r["T"]) is not int
                or r["t"]%step or r["T"]!=r["t"]+step-1 or r["t"] in seen
                or type(r["n"]) is not int or r["n"]<0):
            raise ReviewHold("HOLD: candle identity/timestamps invalid")
        t=r["t"];seen.add(t)
        if t==cutoff and t<=anchor<=r["T"]:continue
        if not start<=t<cutoff or r["T"]>=cutoff:
            raise ReviewHold("HOLD: candle outside completed window")
        o,h,l,c,v=(_number(r[k],positive=k!="v") for k in ("o","h","l","c","v"))
        if l[0]>min(o[0],c[0]) or h[0]<max(o[0],c[0]) or l[0]>h[0]:
            raise ReviewHold("HOLD: inconsistent OHLC")
        candles[t]=(o[1],h[1],l[1],c[1],v[1])
    expected=range(start,cutoff,step)
    if set(candles)!=set(expected):raise ReviewHold("HOLD: missing or stale completed candle")
    # Match the original loader's UTC-naive pandas DatetimeIndex.
    return pd.DataFrame([candles[t] for t in expected],columns=["Open","High","Low","Close","Volume"],
                        index=pd.DatetimeIndex(pd.to_datetime(list(expected),unit="ms"),name="Date"))


@dataclass(frozen=True)
class Observation:
    ticker:str
    coin:str
    mode:str
    interval:str
    bar_open_ms:int
    bar_close_ms:int
    action:str
    previous_signal:int
    signal:int
    close:float
    oscillator:float
    atr:float
    allows_short:bool
    pyramid_count:int
    fresh_pyramid_hint:bool
    scope:str=SCOPE
    may_trade:bool=False
    may_close:bool=False


def _int_signal(value,allowed):
    # numpy integer values are used by the original strategy, but fractional
    # numbers must never be truncated into legitimate directions.
    v=int(value)
    if isinstance(value,bool) or v!=value or v not in allowed:
        raise ReviewHold("HOLD: original signal outside valid domain")
    return v


def compute(ticker,mode,anchor,df,*,allow_short):
    if verify_sources() is not True:raise ReviewHold("HOLD: source unverified")
    if ticker not in ASSETS or type(allow_short) is not bool or allow_short!=(ticker in ("BTC-USD","ETH-USD")):
        raise ReviewHold("HOLD: source profile mismatch")
    interval,step,start,cutoff=_window(mode,anchor)
    if len(df)!=(cutoff-start)//step or int(df.index[-1].value//1_000_000)!=cutoff-step:
        raise ReviewHold("HOLD: model frame misaligned")
    if mode=="intraday":
        from intraday_strategy import generate_intraday_signals as strategy,classify_intraday_signal as classify
    else:
        from aggressive_strategy import generate_aggressive_signals as strategy,classify_aggressive_signal as classify
    # The reviewed packages must actually have been imported from the pinned
    # source root, not an earlier cached copy or a different sys.path entry.
    module="intraday_strategy" if mode=="intraday" else "aggressive_strategy"
    for name in (module,"indicators"):
        origin=getattr(sys.modules.get(name),"__file__",None)
        if not origin or Path(origin).resolve()!=ROOT/(name+".py"):
            raise ReviewHold("HOLD: model imported from different source")
    out=strategy(df,allow_short=allow_short)
    if len(out)!=len(df) or not out.index.equals(df.index):
        raise ReviewHold("HOLD: output index differs")
    prior=_int_signal(out["Signal"].iloc[-2],(-1,0,1))
    last=_int_signal(out["Signal"].iloc[-1],(-1,0,1))
    if not allow_short and -1 in (prior,last) or prior*last==-1:
        raise ReviewHold("HOLD: unexpected original position direction")
    action=classify(last,prior)
    expected={(0,1):"buy",(0,-1):"enter_short",(1,0):"sell_exit",(-1,0):"cover_short",
              (1,1):"hold_long",(-1,-1):"hold_short",(0,0):"flat"}[(prior,last)]
    price=float(df["Close"].iloc[-1]);osc=float(out["TwoPole_Osc"].iloc[-1]);atr=float(out["ATR"].iloc[-1])
    if action!=expected or not all(math.isfinite(x) for x in (price,osc,atr)) or min(price,atr)<=0:
        raise ReviewHold("HOLD: original strategy output unverified")
    pyramid=0;added=False
    if mode=="aggressive":
        pyramid=_int_signal(out["Pyramid"].iloc[-1],(0,1,2))
        old=_int_signal(out["Pyramid"].iloc[-2],(0,1,2))
        if (last==0 and pyramid!=0 or prior==0 and pyramid!=0
                or prior==last and last!=0 and not old<=pyramid<=old+1):
            raise ReviewHold("HOLD: invalid model pyramid")
        added=prior==last and last!=0 and pyramid>old
    if verify_sources() is not True:raise ReviewHold("HOLD: source changed")
    return Observation(ticker,ASSETS[ticker],mode,interval,cutoff-step,cutoff,
                       action,prior,last,price,osc,atr,allow_short,pyramid,added)


def scan(mode,*,tickers=tuple(ASSETS),reader=fetch_candles,clock=now_ms):
    if type(tickers) is not tuple or not tickers or len(set(tickers))!=len(tickers) or any(t not in ASSETS for t in tickers):
        raise ReviewHold("HOLD: invalid review asset list")
    profiles=asset_profiles()
    began=clock();_,step,_,cutoff=_window(mode,began)
    observed=[];held=[]
    for ticker in tickers:
        try:
            rows=reader(ticker,mode,began)
            df=closed_frame(rows,ticker,mode,began)
            observed.append(asdict(compute(ticker,mode,began,df,allow_short=profiles[ticker])))
        except Exception as exc:
            # Distinct failed market, never represent missing input as flat.
            held.append({"ticker":ticker,"coin":ASSETS[ticker],"result":"HOLD_DATA_OR_MODEL_UNVERIFIED",
                         "error":type(exc).__name__})
        ended=clock()
        if not 0<=ended-began<=MAX_SCAN_MS or ended//step*step!=cutoff:
            raise ReviewHold("HOLD: scan crossed bar or exceeded observation deadline")
    if verify_sources() is not True:raise ReviewHold("HOLD: source changed")
    return {"scope":SCOPE,"mode":mode,"observed_at_ms":ended,"bar_close_ms":cutoff,
            "observations":observed,"held":held,"may_trade":False,"may_close":False,
            "result":"REVIEW_COMPLETE" if not held else "REVIEW_PARTIAL_HOLD" if observed else "REVIEW_HOLD"}


def main(argv=None):
    p=argparse.ArgumentParser(description="Review original Intraday/Aggressive on public TESTNET candles")
    p.add_argument("--mode",required=True,choices=tuple(MODES))
    p.add_argument("--coin",choices=tuple(ASSETS.values()))
    args=p.parse_args(argv)
    tickers=tuple(t for t,c in ASSETS.items() if args.coin is None or c==args.coin)
    try:out=scan(args.mode,tickers=tickers)
    except Exception as exc:
        print(json.dumps({"scope":SCOPE,"result":"REVIEW_HOLD","error":type(exc).__name__,
                          "may_trade":False,"may_close":False}));return 2
    print(json.dumps(out,sort_keys=True,allow_nan=False))
    return 0 if out["result"]=="REVIEW_COMPLETE" else 2


if __name__=="__main__":raise SystemExit(main())
