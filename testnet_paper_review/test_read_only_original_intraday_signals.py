"""Pure historical/HTTP fixtures, plus actual pinned numerical strategy checks."""
from copy import deepcopy
from pathlib import Path
import json
import math
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import read_only_original_intraday_signals as r


class IntradayReviewTests(unittest.TestCase):
    anchor=1797944107_000
    def candles(self,ticker="SOL-USD",mode="intraday"):
        i,step,start,end=r._window(mode,self.anchor)
        out=[]
        for n,t in enumerate(range(start,end,step)):
            c=100+5*math.sin(n/12)+2*math.cos(n/5)
            out.append({"s":r.ASSETS[ticker],"i":i,"t":t,"T":t+step-1,
                        "o":str(c-0.1),"h":str(c+0.5),"l":str(c-0.5),"c":str(c),
                        "v":"200.0","n":10})
        return out

    def test_exact_pins_and_original_asset_policy(self):
        self.assertTrue(r.verify_sources())
        self.assertEqual(r.asset_profiles(),{t:t in ("BTC-USD","ETH-USD") for t in r.ASSETS})
        self.assertEqual(r.MODES["intraday"],("1h",3600000))
        self.assertEqual(r.MODES["aggressive"],("30m",1800000))

    def test_actual_original_models_on_complete_fixture(self):
        from intraday_strategy import generate_intraday_signals,classify_intraday_signal
        from aggressive_strategy import generate_aggressive_signals,classify_aggressive_signal
        for mode,model,classify in (
            ("intraday",generate_intraday_signals,classify_intraday_signal),
            ("aggressive",generate_aggressive_signals,classify_aggressive_signal)):
            for ticker in ("SOL-USD","BTC-USD"):
                with self.subTest(mode=mode,ticker=ticker):
                    p=ticker=="BTC-USD";df=r.closed_frame(self.candles(ticker,mode),ticker,mode,self.anchor)
                    expected=model(df,allow_short=p)
                    result=r.compute(ticker,mode,self.anchor,df,allow_short=p)
                    self.assertEqual(result.signal,int(expected["Signal"].iloc[-1]))
                    self.assertEqual(result.previous_signal,int(expected["Signal"].iloc[-2]))
                    self.assertEqual(result.action,classify(result.signal,result.previous_signal))
                    self.assertAlmostEqual(result.oscillator,expected["TwoPole_Osc"].iloc[-1])
                    self.assertAlmostEqual(result.atr,expected["ATR"].iloc[-1])
                    self.assertFalse(result.may_trade or result.may_close)
                    self.assertEqual(result.pyramid_count,int(expected["Pyramid"].iloc[-1]) if mode=="aggressive" else 0)

    def test_open_candle_ignored_never_changes_completed_bar(self):
        rows=self.candles()
        step=r.HOUR_MS
        opened=rows[-1]|{"t":rows[-1]["t"]+step,"T":rows[-1]["T"]+step,"c":"9999999"}
        original=r.closed_frame(rows,"SOL-USD","intraday",self.anchor)
        new=r.closed_frame(rows+[opened],"SOL-USD","intraday",self.anchor)
        self.assertTrue(original.equals(new))

    def test_gaps_duplicates_wrong_coins_stale_and_nonfinite_rejected(self):
        rows=self.candles()
        for bad in (rows[:-1],rows[1:],rows[:-1]+[rows[-2]],
                    rows[:-1]+[rows[-1]|{"s":"BTC"}],rows[:-1]+[rows[-1]|{"i":"30m"}],
                    rows[:-1]+[rows[-1]|{"T":rows[-1]["T"]+1}],
                    rows[:-1]+[rows[-1]|{"c":"NaN"}],rows[:-1]+[rows[-1]|{"v":"-1"}],
                    rows[:-1]+[rows[-1]|{"h":"0.001"}]):
            with self.subTest(last=bad[-1]),self.assertRaises(r.ReviewHold):
                r.closed_frame(bad,"SOL-USD","intraday",self.anchor)

    def test_public_request_fixed_endpoint_and_closed_boundaries(self):
        connection=Mock()
        response=Mock(status=200)
        response.getheader.return_value=None
        response.read.return_value=b"[]"
        connection.getresponse.return_value=response
        with patch.object(r.http.client,"HTTPSConnection",return_value=connection) as factory:
            self.assertEqual(r.fetch_candles("SOL-USD","aggressive",self.anchor),[])
            self.assertEqual(factory.call_args.args[0],r.HOST)
            args,kw=connection.request.call_args
            self.assertEqual(args,("POST","/info"))
            body=json.loads(kw["body"]);_,_,start,cutoff=r._window("aggressive",self.anchor)
            self.assertEqual(body,{"type":"candleSnapshot","req":{"coin":"SOL","interval":"30m",
                                                                  "startTime":start,"endTime":cutoff-1}})
        connection.close.assert_called_once()

    def test_failed_market_is_not_flat_and_no_order(self):
        def reader(ticker,mode,anchor):
            if ticker=="ETH-USD":raise TimeoutError()
            return self.candles(ticker,mode)
        result=r.scan("intraday",tickers=("BTC-USD","ETH-USD"),reader=reader,clock=lambda:self.anchor)
        self.assertEqual(result["result"],"REVIEW_PARTIAL_HOLD")
        self.assertEqual(len(result["observations"]),1)
        self.assertEqual(result["held"][0]["coin"],"ETH")
        self.assertNotIn("action",result["held"][0])
        self.assertFalse(result["may_trade"] or result["may_close"])

    def test_source_mismatch_fails_before_network(self):
        reader=Mock()
        with patch.object(r,"verify_sources",return_value=False):
            with self.assertRaises(r.ReviewHold):r.scan("intraday",reader=reader)
        reader.assert_not_called()

    def test_crossed_boundary_or_stale_scan_rejected(self):
        for end in (self.anchor+r.MAX_SCAN_MS+1,self.anchor+r.HOUR_MS):
            clock=Mock(side_effect=[self.anchor,end])
            with self.assertRaises(r.ReviewHold):
                r.scan("intraday",tickers=("SOL-USD",),reader=lambda *a:self.candles(),clock=clock)

    def test_legacy_executor_modules_never_imported(self):
        import sys
        r.scan("aggressive",tickers=("SOL-USD",),reader=lambda *a:self.candles("SOL-USD","aggressive"),
               clock=lambda:self.anchor)
        for name in ("intraday_executor","aggressive_executor","hyperliquid_executor",
                     "intraday_data_loader","backtester"):
            self.assertNotIn(name,sys.modules)


if __name__=="__main__":unittest.main()
