"""One-coin, keyless review of the original 30-minute Aggressive model.

SOL long only. Pyramids are observed but cannot become orders during this
pilot. A new BUY is an actual 0 -> 1 completed candle edge, never hold-sync.
No legacy executor, Daily signal substitution, guessed input, or signer.
"""
import math
import time

from testnet_paper_review import read_only_original_intraday_signals as original

Observation=original.Observation
STEP_MS=1_800_000
MAX_SIGNAL_AGE_S=15
SCOPE="AGGRESSIVE_SOL_VIRTUAL_30M_SIGNAL_REVIEW_ONLY"

class SignalHold(RuntimeError): pass


def completed_bar_ms(now):
    """Exclusive end timestamp of the most recently completed UTC candle."""
    if type(now) is not int or now<=0:
        raise SignalHold("HOLD: invalid strategy clock")
    return now*1000//STEP_MS*STEP_MS


def is_new_buy(s):
    return s.action=="buy" and s.previous_signal==0 and s.signal==1


def validate(s,*,now,observed_at):
    bar=completed_bar_ms(now)
    if (type(s) is not Observation or type(observed_at) is not int
            or not 0<=now-observed_at<=MAX_SIGNAL_AGE_S
            or completed_bar_ms(observed_at)!=bar
            or s.ticker!="SOL-USD" or s.coin!="SOL" or s.mode!="aggressive" or s.interval!="30m"
            or type(s.bar_close_ms) is not int or s.bar_close_ms!=bar
            or type(s.bar_open_ms) is not int or s.bar_open_ms!=bar-STEP_MS
            or s.scope!=original.SCOPE or s.may_trade is not False or s.may_close is not False
            or s.allows_short is not False
            or type(s.previous_signal) is not int or s.previous_signal not in (0,1)
            or type(s.signal) is not int or s.signal not in (0,1)
            or type(s.pyramid_count) is not int or not 0<=s.pyramid_count<=2
            or type(s.fresh_pyramid_hint) is not bool):
        raise SignalHold("HOLD: stale or wrong Aggressive SOL receipt")
    action={(0,1):"buy",(1,1):"hold_long",(1,0):"sell_exit",(0,0):"flat"}[(s.previous_signal,s.signal)]
    if (s.action!=action
            or (s.pyramid_count!=0 and action!="hold_long")
            or (s.fresh_pyramid_hint and (action!="hold_long" or s.pyramid_count==0))
            or any(type(x) not in (int,float) or not math.isfinite(x) for x in (s.close,s.atr,s.oscillator))
            or min(s.close,s.atr)<=0):
        raise SignalHold("HOLD: inconsistent Aggressive SOL receipt")
    return bar


def fresh_model(*,scan=original.scan,verify=original.verify_sources,clock=time.time):
    """Return one verified observation; operational caller must be keyless."""
    began=int(clock())
    if verify() is not True:raise SignalHold("HOLD: original sources unverified")
    result=scan("aggressive",tickers=("SOL-USD",))
    now=int(clock())
    if (not 0<=now-began<=120 or completed_bar_ms(began)!=completed_bar_ms(now)
            or verify() is not True or type(result) is not dict
            or result.get("result")!="REVIEW_COMPLETE" or result.get("scope")!=original.SCOPE
            or result.get("mode")!="aggressive" or result.get("held")!=[]
            or result.get("may_trade") is not False or result.get("may_close") is not False
            or type(result.get("observations")) is not list or len(result["observations"])!=1
            or type(result.get("observed_at_ms")) is not int
            or type(result.get("bar_close_ms")) is not int
            or result["bar_close_ms"]!=completed_bar_ms(now)):
        raise SignalHold("HOLD: complete original Aggressive observation unavailable")
    at=result["observed_at_ms"]//1000
    signal=Observation(**result["observations"][0])
    validate(signal,now=now,observed_at=at)
    if at<began:raise SignalHold("HOLD: observation predates model cycle")
    return signal,at
