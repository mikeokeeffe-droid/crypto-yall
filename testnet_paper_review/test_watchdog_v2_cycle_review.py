"""Offline V2 cycle regressions; no operational state or live observations."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat
from testnet_paper_review import watchdog_v2_cycle_review as review

class V2CycleTests(unittest.TestCase):
    def rehearse(self, receipts):
        with patch("socket.socket", side_effect=AssertionError("network forbidden")):
            return review.rehearse_cycles(receipts)

    def test_flat_does_not_authorize_monitoring_or_trading(self):
        result=self.rehearse([flat(),flat()])
        self.assertEqual([x.outcome for x in result.observations],["FLAT","FLAT"])
        self.assertIsNone(result.final_incident)
        self.assertEqual(result.events,((1,"INITIALIZED"),))
        self.assertTrue(result.legacy_incident_unresolved)
        for field in ("monitoring_authorized","may_send_heartbeat","may_trade","may_close"):
            self.assertIs(getattr(result,field),False)

    def test_foreign_exposure_persists_after_flat(self):
        foreign=replace(flat(),stage="UNOWNED_EXPOSURE",position_count=1,
                        needs_operator=True)
        result=self.rehearse([foreign,flat()])
        self.assertEqual(result.final_incident,"FOREIGN_EXPOSURE")
        self.assertTrue(result.observations[-1].needs_operator)
        self.assertEqual(result.events,((1,"INITIALIZED"),(2,"FOREIGN_EXPOSURE")))

    def test_missing_and_invalid_receipts_record_each_fault(self):
        result=self.rehearse([None,replace(flat(),may_trade=True),flat()])
        self.assertEqual(result.final_incident,"UNVERIFIED")
        self.assertEqual(result.events,((1,"INITIALIZED"),(2,"UNVERIFIED"),
                                        (3,"UNVERIFIED")))
        self.assertTrue(result.observations[-1].needs_operator)

    def test_bracket_is_attention_not_authority(self):
        receipt=replace(flat(),stage="BRACKET_MATCHED_ONE_OBSERVATION",
                        position_count=1,open_order_count=2,observed_bracket=True,
                        needs_operator=True)
        result=self.rehearse([receipt])
        self.assertEqual(result.observations[0].outcome,"BRACKET_OBSERVED")
        self.assertTrue(result.observations[0].needs_operator)
        self.assertFalse(result.may_send_heartbeat)
        self.assertEqual(result.events,((1,"INITIALIZED"),(2,"BRACKET_OBSERVED")))

    def test_disposable_ledgers_are_independent(self):
        self.assertEqual(self.rehearse([None]).final_incident,"UNVERIFIED")
        result=self.rehearse([flat()])
        self.assertIsNone(result.final_incident)
        self.assertTrue(result.legacy_incident_unresolved)

    def test_rejects_bad_inputs_and_changed_hold_before_state_creation(self):
        with patch.object(review,"TemporaryDirectory") as directory:
            for bad in ([],[flat()]*101,[{}],iter([flat()])):
                with self.assertRaises(ValueError):
                    self.rehearse(bad)
            with patch.object(review,"REVIEW_HOLD",False):
                with self.assertRaises(RuntimeError):
                    self.rehearse([flat()])
            directory.assert_not_called()

if __name__=="__main__":
    unittest.main()
