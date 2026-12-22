"""Offline/observation-only Aggressive SOL signal evidence. NEVER places orders.

Uses the pinned legacy 30-minute model and its original public candle loader.
No executor imports, keys, private account calls, order interface or mutation.
The legacy SOL asset profile disables shorts. Pyramid counts are evidence only.
"""
import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
PINNED_SOURCES = {
    "aggressive_strategy.py": "9d309f2a51b7ea8c48a03a0f47b4ccc53dcda3b0",
    "indicators.py": "085bafd169513a371eae147ff71ec8df482ff4c0",
    "intraday_data_loader.py": "c43f2c79c869d18578488c96ca3b8762b0aae3ed",
    "backtester.py": "04642c1a41696bb85004767ce85a994a274c7d87",
    "aggressive_executor.py": "62bd386693c4c76517ba23fd7520b360f373c685",
}
TICKER = "SOL-USD"
BAR_SECONDS = 1800
LOOKBACK_HOURS = 1000
MIN_BARS = 1999
MAX_BARS = 2000


class EvidenceHold(RuntimeError):
    """Missing or unsafe evidence must not become a candidate."""


@dataclass(frozen=True)
class AggressiveSolObservation:
    ticker: str
    bar_started_at_s: int
    closed_bar_at_s: int
    observed_at_s: int
    prior_signal: int
    last_signal: int
    action: str
    legacy_pyramid_count: int
    oscillator: float
    atr: float
    source: str = "PINNED_LEGACY_AGGRESSIVE_SOL_REVIEW"
    status: str = "REVIEW_ONLY_HOLD"
    trial_leverage: int = 1
    max_positions: int = 1
    may_send: bool = False
    may_trade: bool = False
    may_pyramid: bool = False


def verify_sources():
    for name, expected in PINNED_SOURCES.items():
        path = ROOT / name
        if not path.is_file() or path.is_symlink():
            raise EvidenceHold("missing or redirected model source")
        raw = path.read_bytes()
        digest = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        if digest != expected:
            raise EvidenceHold("model source changed; re-review required")
    return True


def _clock_seconds(clock):
    value = clock()
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise EvidenceHold("invalid observation clock")
    return int(value)


def observe(*, reader, strategy, clock=time.time, source_check=verify_sources):
    import pandas as pd
    import numpy as np

    try:
        if source_check() is not True:
            raise EvidenceHold("source provenance not verified")
        start = _clock_seconds(clock)
        expected_close = start // BAR_SECONDS * BAR_SECONDS
        frame = reader(TICKER, interval="30m", lookback_hours=LOOKBACK_HOURS)
        if not isinstance(frame, pd.DataFrame) or not MIN_BARS <= len(frame) <= MAX_BARS:
            raise EvidenceHold("insufficient or unexpected candle history")
        idx = frame.index
        if not isinstance(idx, pd.DatetimeIndex) or idx.hasnans:
            raise EvidenceHold("invalid candle timestamps")
        # The pinned loader returns UTC-naive candle-open labels.
        idx = idx.tz_localize("UTC") if idx.tz is None else idx.tz_convert("UTC")
        ns = idx.asi8
        step = BAR_SECONDS * 10**9
        if (not idx.is_unique or not idx.is_monotonic_increasing
                or np.any(ns % step != 0) or np.any(np.diff(ns) != step)
                or ns[-1] != (expected_close - BAR_SECONDS) * 10**9):
            raise EvidenceHold("stale, forming, duplicate or gapped candles")
        cols = ["Open", "High", "Low", "Close", "Volume"]
        if not frame.columns.is_unique or not set(cols).issubset(frame.columns):
            raise EvidenceHold("malformed OHLCV columns")
        prices = frame[cols].to_numpy(dtype=float)
        if (not np.isfinite(prices).all() or (prices[:, :4] <= 0).any()
                or (prices[:, 4] < 0).any()
                or (prices[:, 1] < np.maximum(prices[:, 0], prices[:, 3])).any()
                or (prices[:, 2] > np.minimum(prices[:, 0], prices[:, 3])).any()
                or (prices[:, 1] < prices[:, 2]).any()):
            raise EvidenceHold("invalid OHLCV data")
        # Preserve the reviewed SOL profile; do not broaden trade direction.
        result = strategy(frame.copy(deep=True), allow_short=False)
        if not isinstance(result, pd.DataFrame) or not result.index.equals(frame.index):
            raise EvidenceHold("model returned mismatched candle history")
        signals = result["Signal"].iloc[-2:].to_numpy()
        if not np.isin(signals, [0, 1]).all():
            raise EvidenceHold("unknown signal or forbidden SOL short")
        prior, last = map(int, signals)
        pyramid = result["Pyramid"].iloc[-1]
        if pyramid not in (0, 1, 2):
            raise EvidenceHold("invalid model pyramid output")
        if (last == 0 or prior == 0) and pyramid != 0:
            raise EvidenceHold("unexpected pyramid count on flat or new entry")
        osc, atr = map(float, [result["TwoPole_Osc"].iloc[-1], result["ATR"].iloc[-1]])
        if not math.isfinite(osc) or not math.isfinite(atr) or atr <= 0:
            raise EvidenceHold("invalid oscillator or ATR")
        now = _clock_seconds(clock)
        if not 0 <= now - start <= 120 or now // BAR_SECONDS * BAR_SECONDS != expected_close:
            raise EvidenceHold("observation expired or crossed candle boundary")
        action = {(0, 0): "flat", (0, 1): "buy", (1, 0): "sell_exit", (1, 1): "hold_long"}[prior, last]
        return AggressiveSolObservation(
            ticker=TICKER, bar_started_at_s=expected_close-BAR_SECONDS,
            closed_bar_at_s=expected_close, observed_at_s=now,
            prior_signal=prior, last_signal=last, action=action,
            legacy_pyramid_count=int(pyramid), oscillator=osc, atr=atr,
        )
    except EvidenceHold:
        raise
    except Exception as exc:
        raise EvidenceHold("unable to establish genuine completed Aggressive SOL evidence") from exc


def run_readonly_model():
    verify_sources()
    from intraday_data_loader import fetch_candles
    from aggressive_strategy import generate_aggressive_signals
    return observe(reader=fetch_candles, strategy=generate_aggressive_signals)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only-signal", action="store_true")
    args = parser.parse_args(argv)
    if not args.read_only_signal:
        print("HOLD: explicit read-only signal required", file=sys.stderr)
        return 2
    try:
        result = run_readonly_model()
    except (EvidenceHold, ImportError) as exc:
        print("HOLD: " + type(exc).__name__, file=sys.stderr)
        return 2
    print(json.dumps(asdict(result), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
