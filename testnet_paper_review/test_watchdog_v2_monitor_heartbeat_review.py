"""Offline integration tests: no live account, credentials or heartbeat."""
from dataclasses import replace
from contextlib import ExitStack
import hashlib
import unittest
from unittest.mock import patch
from testnet_paper_review import watchdog_v2_monitor_heartbeat_review as integration
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt

V2="https://hc-ping.com/11111111-1111-1111-1111-111111111111"
OLD_URL="https://hc-ping.com/22222222-2222-2222-2222-222222222222"
OLD=hashlib.sha256(OLD_URL.encode("ascii")).hexdigest()
FLAT=CycleReceipt("FLAT",None,False)

class MonitorHeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.record = {"fixture": "binding"}
        self.deployment = {"fixture": "deployment"}
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.observe=stack.enter_context(patch.object(integration.monitor,"_candidate_cycle",return_value=FLAT))
        self.send=stack.enter_context(patch.object(integration.heartbeat,"_candidate_send"))
        self.clock=stack.enter_context(patch.object(integration.time,"monotonic",side_effect=[100,102]))
        stack.enter_context(patch("socket.socket",side_effect=AssertionError("network forbidden")))

    def invoke(self, url=V2):
        return integration._candidate_observe_and_ping(url, OLD,
            binding_record=self.record, deployment=self.deployment)

    def test_missing_binding_stops_before_observation(self):
        self.release_fixture()
        with self.assertRaises(integration.IntegrationHold):
            integration._candidate_observe_and_ping(V2, OLD)
        self.observe.assert_not_called()
        self.send.assert_not_called()

    def release_fixture(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(integration,"INTEGRATION_HOLD",False))
        stack.enter_context(patch.object(integration.monitor,"COMMISSIONING_HOLD",False))
        stack.enter_context(patch.object(integration.heartbeat,"HEARTBEAT_HOLD",False))

    def test_default_hold_prevents_observation_and_ping(self):
        with self.assertRaises(integration.IntegrationHold):
            self.invoke()
        self.observe.assert_not_called()
        self.send.assert_not_called()

    def test_each_hold_independently_blocks(self):
        self.release_fixture()
        for module,flag in ((integration,"INTEGRATION_HOLD"),
                            (integration.monitor,"COMMISSIONING_HOLD"),
                            (integration.heartbeat,"HEARTBEAT_HOLD")):
            with patch.object(module,flag,True),self.assertRaises(integration.IntegrationHold):
                self.invoke()
        self.observe.assert_not_called()
        self.send.assert_not_called()

    def test_fresh_flat_observation_then_one_ping(self):
        self.release_fixture()
        def verify_order(*args):
            self.observe.assert_called_once_with(binding_record=self.record, deployment=self.deployment)
        self.send.side_effect=verify_order
        result=self.invoke()
        self.assertIn("LEGACY_UNRESOLVED",result)
        self.send.assert_called_once_with(V2,OLD)

    def test_faults_and_untrusted_receipts_never_ping(self):
        self.release_fixture()
        for receipt in (None,{},replace(FLAT,incident="READ_FAILED"),
                        replace(FLAT,outcome="BRACKET_OBSERVED",needs_operator=True),
                        replace(FLAT,needs_operator=True),replace(FLAT,may_trade=True),
                        replace(FLAT,may_close=True),replace(FLAT,outcome="UNVERIFIED")):
            self.clock.side_effect=[100,102]
            self.observe.return_value=receipt
            with self.assertRaises(integration.IntegrationHold):
                self.invoke()
        self.send.assert_not_called()

    def test_stale_or_reversed_clock_never_pings(self):
        self.release_fixture()
        for times in ([100,113],[100,99]):
            self.clock.side_effect=times
            with self.assertRaises(integration.IntegrationHold):
                self.invoke()
        self.send.assert_not_called()

    def test_legacy_destination_rejected_before_observation(self):
        self.release_fixture()
        with self.assertRaises(integration.IntegrationHold):
            self.invoke(OLD_URL)
        self.observe.assert_not_called()
        self.send.assert_not_called()

    def test_observer_failure_never_pings(self):
        self.release_fixture()
        self.observe.side_effect=RuntimeError("observation failed")
        with self.assertRaises(integration.IntegrationHold):
            self.invoke()
        self.send.assert_not_called()

    def test_delivery_failure_not_success_and_no_retry(self):
        self.release_fixture()
        self.send.side_effect=RuntimeError(V2)
        with self.assertRaises(integration.IntegrationHold) as error:
            self.invoke()
        self.assertNotIn(V2,str(error.exception))
        self.send.assert_called_once_with(V2,OLD)

    def test_cli_stays_inert(self):
        self.release_fixture()
        self.assertEqual(integration.main(),2)
        self.observe.assert_not_called()
        self.send.assert_not_called()

if __name__=="__main__":
    unittest.main()
