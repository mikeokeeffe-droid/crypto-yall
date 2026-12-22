"""Offline tests only: deterministic synthetic data; no market or order calls."""
from datetime import datetime, timezone
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from aggressive_strategy import generate_aggressive_signals
from testnet_paper_review import read_only_original_aggressive_sol_signal as mod

NOW = int(datetime(2026, 12, 22, 11, 12, tzinfo=timezone.utc).timestamp())
END = (NOW // mod.BAR_SECONDS - 1) * mod.BAR_SECONDS


def candles():
    index = pd.date_range(end=pd.Timestamp(END, unit="s"), periods=2000, freq="30min")
    p = 100 + np.sin(np.arange(2000) / 8) * 3
    return pd.DataFrame({"Open": p, "High": p + 1, "Low": p - 1,
                         "Close": p + 0.1, "Volume": 100}, index=index)


def fixture(prior=0, last=1, pyramid=0):
    def f(frame, *, allow_short):
        if allow_short is not False:
            raise AssertionError("incorrect SOL profile")
        result = frame.copy()
        result["Signal"] = [0] * (len(frame) - 2) + [prior, last]
        result["Pyramid"] = pyramid
        result["TwoPole_Osc"] = 0.4
        result["ATR"] = 1.5
        return result
    return f


def observe(frame=None, strategy=None, clock=lambda: NOW, source_check=mod.verify_sources):
    if frame is None:
        frame = candles()
    def reader(ticker, interval, lookback_hours):
        assert (ticker, interval, lookback_hours) == ("SOL-USD", "30m", 1000)
        return frame
    return mod.observe(reader=reader, strategy=strategy or fixture(), clock=clock,
                       source_check=source_check)


class AggressiveReadOnlyTests(unittest.TestCase):
    def test_pins(self):
        self.assertTrue(mod.verify_sources())

    def test_all_long_only_transitions(self):
        for p, s, action in [(0, 0, "flat"), (0, 1, "buy"),
                             (1, 0, "sell_exit"), (1, 1, "hold_long")]:
            with self.subTest(p=p, s=s):
                result = observe(strategy=fixture(p, s))
                self.assertEqual(result.action, action)
                self.assertEqual(result.status, "REVIEW_ONLY_HOLD")
                self.assertFalse(result.may_send)
                self.assertFalse(result.may_trade)
                self.assertFalse(result.may_pyramid)
                self.assertEqual(result.trial_leverage, 1)
                self.assertEqual(result.max_positions, 1)
                self.assertEqual(result.closed_bar_at_s, END + 1800)

    def test_legacy_pyramid_is_diagnostic_only(self):
        result = observe(strategy=fixture(1, 1, 2))
        self.assertEqual(result.legacy_pyramid_count, 2)
        self.assertFalse(result.may_pyramid)

    def test_reject_short_and_unknown_signal(self):
        for last in [-1, 0.5, 2, np.nan]:
            with self.subTest(last=last), self.assertRaises(mod.EvidenceHold):
                observe(strategy=fixture(0, last))

    def test_reject_invalid_pyramid(self):
        with self.assertRaises(mod.EvidenceHold):
            observe(strategy=fixture(0, 1, 2))

    def test_reject_stale_and_forming_candles(self):
        for delta in [-30, 30]:
            df = candles()
            df.index = df.index + pd.Timedelta(minutes=delta)
            with self.assertRaises(mod.EvidenceHold):
                observe(df)

    def test_reject_duplicate_and_gapped_candles(self):
        df = candles()
        for bad in [df.drop(df.index[50]), pd.concat([df.iloc[:-1], df.iloc[[-2]]])]:
            with self.assertRaises(mod.EvidenceHold):
                observe(bad)

    def test_reject_invalid_prices(self):
        for invalid in [np.nan, -1, np.inf]:
            df = candles()
            df.iloc[-1, 3] = invalid
            with self.assertRaises(mod.EvidenceHold):
                observe(df)

    def test_reject_unverified_sources_and_stale_observation(self):
        with self.assertRaises(mod.EvidenceHold):
            observe(source_check=lambda: False)
        times = iter([NOW, NOW+121])
        with self.assertRaises(mod.EvidenceHold):
            observe(clock=lambda: next(times))

    def test_original_model_runs_on_synthetic_data_only(self):
        result = observe(strategy=generate_aggressive_signals)
        self.assertIn(result.action, ["flat", "buy", "sell_exit", "hold_long"])
        self.assertFalse(result.may_trade)

    def test_cli_requires_explicit_readonly_flag(self):
        with patch.object(mod, "run_readonly_model") as runner:
            self.assertEqual(mod.main([]), 2)
            runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
