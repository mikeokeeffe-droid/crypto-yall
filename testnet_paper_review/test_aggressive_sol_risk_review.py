"""Offline risk/accounting tests. No network or signing."""
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
import copy
import unittest
from unittest.mock import Mock

from testnet_paper_review import aggressive_sol_risk_review as risk
from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import aggressive_sol_close_evidence_review as close
from testnet_paper_review.test_aggressive_sol_execution_review import signal
from testnet_paper_review import test_aggressive_sol_execution_review as fixture
from testnet_paper_review import test_aggressive_sol_triggered_exit_review as stopped


class RiskTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.AggressiveTests();self.f.setUp();self.addCleanup(self.f.doCleanups)

    def stop(self,fee="0.01"):
        self.f.cycle()
        ev=stopped.TriggeredExitTests();ev.setUp()
        e=ev.evidence()
        for f in e["fills"]:f.update(fee=fee,feeToken="USDC")
        self.f.now=ev.end//1000
        self.f.obs.return_value="FLAT_RECONCILE"
        def collect(a,r,**kw):
            return close.reconcile_protective(a,r,**e),e|{"timed_history":copy.deepcopy(e["fills"]),"recent_history":copy.deepcopy(e["fills"])}
        self.assertEqual(self.f.cycle(collect=collect).outcome,"STOP_LOSS_FILL_VERIFIED")
        return e["fills"][-1]["time"]

    def assess(self,day=None):
        day=day if day is not None else self.f.simulated_risk_day(clock=lambda:self.f.now)
        with lifecycle.ReviewJournal(self.f.path) as j:
            return risk.assess(j,day,now_ms=self.f.now*1000)

    def test_limit_is_confirmed_allocation_and_empty_day(self):
        self.assertEqual(risk.LOSS_LIMIT,Decimal("0.60"))
        a=self.assess()
        self.assertEqual(a.daily_loss_usdc,0)
        self.assertEqual(a.outcome,"ENTRY_RISK_CHECK_PASSED")

    def test_stop_cooldown_survives_reopen_and_blocks_new_buy(self):
        fill=self.stop()
        self.f.now=fill//1000+1800
        self.f.sig=signal(self.f.now)
        self.assertEqual(self.assess().outcome,"HOLD_STOP_LOSS_COOLDOWN")
        self.assertEqual(self.f.cycle(request_id=lambda:"c"*32).outcome,"HOLD_STOP_LOSS_COOLDOWN")
        self.assertEqual(self.f.post.call_count,1)
        self.assertEqual(self.f.current(),"IDLE")
        day=self.f.simulated_risk_day(clock=lambda:self.f.now)
        with lifecycle.ReviewJournal(self.f.path) as j:
            until=fill+risk.COOLDOWN_MS
            # At the precise boundary an otherwise fresh, complete receipt is eligible.
            day=replace(day,end_ms=until-1)
            self.assertEqual(risk.assess(j,day,now_ms=until-1).outcome,"HOLD_STOP_LOSS_COOLDOWN")
            self.assertEqual(risk.assess(j,day,now_ms=until).outcome,"ENTRY_RISK_CHECK_PASSED")

    def test_realized_loss_plus_fees_and_funding_latches_until_utc_rollover(self):
        fill=self.stop(fee="0.20")
        self.f.now=fill//1000+3601
        day=self.f.simulated_risk_day(clock=lambda:self.f.now)
        funding=[{"time":day.end_ms-1,"delta":{"type":"funding","coin":"SOL","usdc":"-0.60"}}]
        day=replace(day,funding=funding)
        a=self.assess(day)
        self.assertEqual(a.fees_usdc,Decimal("0.40"))
        self.assertEqual(a.funding_usdc,Decimal("0.60"))
        self.assertGreater(a.adverse_fills_usdc,0)
        self.assertEqual(a.outcome,"HOLD_DAILY_LOSS_LIMIT")
        self.f.sig=signal(self.f.now)
        self.assertEqual(self.f.cycle(risk_reader=lambda **kw:day).outcome,"HOLD_DAILY_LOSS_LIMIT")
        self.assertEqual(self.f.post.call_count,1)
        self.f.now=(day.start_ms+risk.DAY_MS)//1000+1
        self.assertEqual(self.assess().outcome,"ENTRY_RISK_CHECK_PASSED")

    def test_exact_limit_inclusive_and_credits_never_offset(self):
        day=self.f.simulated_risk_day(clock=lambda:self.f.now)
        funding=[{"time":day.end_ms-1,"delta":{"type":"funding","coin":"SOL","usdc":"-0.60"}},
                 {"time":day.end_ms,"delta":{"type":"funding","coin":"SOL","usdc":"1.0"}}]
        self.assertEqual(self.assess(replace(day,funding=funding)).outcome,"HOLD_DAILY_LOSS_LIMIT")

    def test_missing_stale_uncorroborated_or_foreign_data_blocks_before_claim(self):
        day=self.f.simulated_risk_day(clock=lambda:self.f.now)
        foreign={"tid":100,"time":day.end_ms,"coin":"BTC"}
        for bad in (replace(day,end_ms=day.end_ms-46000),
                    replace(day,start_ms=day.start_ms-risk.DAY_MS),
                    replace(day,timed=[foreign]),
                    replace(day,timed=[foreign],recent=[foreign]),
                    replace(day,funding=[{"time":day.end_ms,"delta":{"type":"funding","coin":"SOL","usdc":"NaN"}}])):
            with self.subTest(bad=bad):
                self.assertEqual(self.f.cycle(risk_reader=lambda **kw:bad).outcome,"HOLD_RISK_EVIDENCE_UNAVAILABLE")
                self.assertEqual(self.f.current(),"IDLE")
        self.f.wallet.assert_not_called();self.f.post.assert_not_called()

    def test_midnight_receipt_expiry(self):
        day=self.f.simulated_risk_day(clock=lambda:self.f.now)
        with lifecycle.ReviewJournal(self.f.path) as j:
            with self.assertRaises(risk.RiskHold):risk.assess(j,day,now_ms=day.start_ms+risk.DAY_MS)

    def test_missing_fee_not_assumed_free(self):
        self.stop()
        day=self.f.simulated_risk_day(clock=lambda:self.f.now)
        # Missing or edited fees in public history never match saved proof.
        day.timed[0].pop("fee")
        day.recent[0].pop("fee")
        with self.assertRaises(risk.RiskHold):self.assess(day)

    def test_bounded_public_read_can_handle_no_fills_and_funding_failure(self):
        empty=Mock(return_value=[])
        day=risk.read_day(clock=lambda:self.f.now,history=empty,funding=empty,budget=nullcontext)
        self.assertEqual(self.assess(day).outcome,"ENTRY_RISK_CHECK_PASSED")
        with self.assertRaises(risk.RiskHold):
            risk.read_day(clock=lambda:self.f.now,history=empty,funding=Mock(side_effect=TimeoutError),budget=nullcontext)

    def test_protective_reconciliation_and_reduce_only_exits_not_subject_to_entry_budget(self):
        self.f.cycle();self.f.now+=1800;self.f.sig=signal(self.f.now,1,1)
        rr=Mock(side_effect=RuntimeError)
        self.assertEqual(self.f.cycle(risk_reader=rr).outcome,"KEEP_PROTECTED_LONG")
        rr.assert_not_called()

if __name__=="__main__":unittest.main()
