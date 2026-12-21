"""Offline-only signal/schedule bridge tests; no data download/keys/orders."""
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime,timezone
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import testnet_daily_roundtrip_review as r
from testnet_paper_review import read_only_original_daily_sol_signal as model
from testnet_paper_review import supervised_sol_timed_roundtrip as timed
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review.daily_testnet_signal_adapter import DailyTestnetCandidate


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.now=int(datetime(2026,12,21,20,5,tzinfo=timezone.utc).timestamp())
        self.bar="2026-12-20"
        self.proof=exits.ExitReview(timed.TIMED_RESULT,"0.34")
        self.base=model.DailySolObservation("SOL-USD",self.bar,"Chop",0,0,"flat","0.0")
        self.buy=replace(self.base,regime="Bull",last_signal=1,action="buy",legacy_leverage="1.5",
                         is_new_daily_sol_buy=True,status="NEW_SOL_BUY_REVIEW_ONLY_HOLD")
        self.snapshot=Mock(return_value=("56.8885",2,0))

    def review(self,obs=None,proof=None,**kwargs):
        kw=dict(reader=lambda:obs or self.base,proof_reader=lambda _:proof or self.proof,
                snapshot=self.snapshot,source_check=lambda:True,clock=lambda:self.now,budget=nullcontext)
        return r.review_once(**(kw|kwargs))

    def test_flat_or_hold_or_exit_no_order_preview(self):
        for obs in (self.base,replace(self.base,last_signal=1,prior_signal=1,action="hold_long"),
                    replace(self.base,prior_signal=1,action="sell_exit"),
                    replace(self.base,regime="Bear",action="liquidate")):
            out=self.review(obs)
            self.assertFalse(out.may_trade or out.may_close)
            self.assertEqual(out.decision,"NO_NEW_DAILY_SOL_BUY")
            self.assertIsNone(out.preview)
        self.snapshot.assert_not_called()

    def test_real_buy_gets_only_bounded_proven_transport_shape(self):
        candidate=DailyTestnetCandidate("SOL","buy","OFFLINE_SIGNAL_REVIEW",self.now,self.now-100,self.bar)
        with patch.object(r,"review_daily_signal",return_value=candidate) as check, \
             patch.object(trial,"load_local_agent") as key,patch.object(trial,"_post") as send:
            out=self.review(self.buy)
            self.assertEqual(out.decision,"FRESH_DAILY_SOL_BUY_PREVIEW_ONLY")
            self.assertTrue(12<=Decimal(out.preview["planned_notional_usdc"])<=20)
            self.assertEqual(out.preview["leverage"],1)
            self.assertEqual(out.preview["endpoint"],trial.TESTNET_ENDPOINT)
            self.assertEqual(out.preview["direction"],"long")
            self.assertLess(Decimal(out.preview["stop_limit"]),Decimal(out.preview["stop_trigger"]))
            self.assertFalse(out.may_trade or out.may_close)
            check.assert_called_once();key.assert_not_called();send.assert_not_called()

    def test_bad_signal_or_prior_evidence_never_generates_trade(self):
        for obs in (replace(self.buy,daily_bar_utc="2026-12-19"),replace(self.buy,may_send=True),
                    replace(self.buy,regime="Bear"),replace(self.buy,prior_signal=1),
                    replace(self.buy,is_new_daily_sol_buy=False),
                    replace(self.base,ticker="BTC-USD"),replace(self.base,last_signal=-1)):
            with self.subTest(obs=obs),self.assertRaises(r.ReviewHold):self.review(obs)
        for proof in (replace(self.proof,result="OTHER_CLOSING_ORDER_VERIFIED_NOT_AUTOMATIC_EXIT"),
                      replace(self.proof,positions=1),replace(self.proof,open_orders=1),
                      replace(self.proof,may_trade=True)):
            with self.assertRaises(r.ReviewHold):self.review(proof=proof)
        self.snapshot.assert_not_called()

    def test_pinned_sources_clock_and_bar_boundary(self):
        with self.assertRaises(r.ReviewHold):self.review(source_check=lambda:False)
        with self.assertRaises(r.ReviewHold):self.review(clock=Mock(side_effect=[self.now,self.now+601]))
        midnight=int(datetime(2026,12,22,tzinfo=timezone.utc).timestamp())
        with self.assertRaises(r.ReviewHold):self.review(clock=Mock(side_effect=[midnight-1,midnight]))

    def test_prior_proof_is_real_timed_review_only(self):
        self.assertIs(timed.REVIEW_HOLD,True)
        with patch.object(timed,"_terminal_review",return_value=self.proof) as t:
            self.assertEqual(r._prior_timed_proof(self.now*1000),self.proof)
            t.assert_called_once_with(sent_close=True,now_ms=self.now*1000)
        with patch.object(timed,"REVIEW_HOLD",False),self.assertRaises(r.ReviewHold):
            r._prior_timed_proof(self.now*1000)

    def test_immutable_per_bar_receipt_no_overwrite(self):
        result=self.review()
        with TemporaryDirectory() as tmp,patch.object(r,"STATE_DIR",Path(tmp)):
            r._record_once(result)
            p=Path(tmp)/(self.bar+".json");saved=p.read_bytes()
            self.assertEqual(p.stat().st_mode&0o777,0o600)
            self.assertFalse(json.loads(saved)["may_trade"])
            with self.assertRaises(FileExistsError):r._record_once(result)
            self.assertEqual(p.read_bytes(),saved)
            p.unlink();p.symlink_to(Path(tmp)/"other")
            with self.assertRaises(FileExistsError):r._record_once(result)
            self.assertFalse((Path(tmp)/"other").exists())

    def test_scheduled_repeat_never_recomputes_or_overwrites(self):
        result=self.review()
        with TemporaryDirectory() as tmp,patch.object(r,"STATE_DIR",Path(tmp)), \
             patch.object(r.time,"time",return_value=self.now),patch.object(r,"review_once") as read, \
             patch("builtins.print"):
            r._record_once(result)
            self.assertEqual(r.main(["--scheduled-review"]),0)
            read.assert_not_called()


if __name__=="__main__":unittest.main()
