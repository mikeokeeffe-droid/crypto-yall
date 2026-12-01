"""Offline durable watchdog integration tests; no API, signer or credentials."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger, WatchdogStateHold
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle, main

class DurableWatchdogTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        with WatchdogLedger(self.root, initialize=True):
            pass

    def cycle(self, inspect=flat, times=(1,2)):
        return run_cycle(self.root, inspect=inspect, clock=Mock(side_effect=times))

    def test_flat_cycle_no_authority(self):
        result = self.cycle()
        self.assertEqual(result.outcome, "FLAT")
        self.assertIsNone(result.incident)
        self.assertFalse(result.needs_operator)
        self.assertFalse(result.may_trade)
        self.assertFalse(result.may_close)

    def test_unknown_ack_then_flat_remains_critical(self):
        result = self.cycle(lambda: replace(flat(), stage="UNKNOWN_ACK_OR_UNRESOLVED_ENTRY", needs_operator=True))
        self.assertEqual(result.incident, "UNKNOWN_ACK")
        result = self.cycle()
        self.assertEqual(result.incident, "UNKNOWN_ACK")
        self.assertTrue(result.needs_operator)

    def test_missing_receipt_latches(self):
        self.assertEqual(self.cycle(lambda: None).incident, "UNVERIFIED")
        self.assertTrue(self.cycle().needs_operator)

    def test_untyped_exception_is_not_recoverable(self):
        self.assertEqual(self.cycle(Mock(side_effect=TimeoutError)).incident, "UNVERIFIED")

    def test_initial_typed_transport_failure_is_read_failed(self):
        from testnet_paper_review.testnet_daily_readonly_preflight import PublicTransportFailure
        from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
        reader=Mock(side_effect=PublicTransportFailure)
        journal=Mock()
        result=self.cycle(lambda:inspect_one_shot_exposure(reader=reader,journal_factory=journal,
                                                           clock=lambda:100))
        self.assertEqual(result.incident,"READ_FAILED")
        reader.assert_called_once_with("clearinghouseState")
        journal.assert_not_called()

    def test_partial_transport_failure_is_unverified(self):
        from testnet_paper_review.testnet_daily_readonly_preflight import PublicTransportFailure
        from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
        reader=Mock(side_effect=[{"assetPositions":[{"position":{"coin":"SOL","szi":"0.30"}}]},
                                 PublicTransportFailure])
        result=self.cycle(lambda:inspect_one_shot_exposure(reader=reader,clock=lambda:100))
        self.assertEqual(result.incident,"UNVERIFIED")
        self.assertEqual(reader.call_count,2)

    def test_stale_cycle_latches(self):
        self.assertEqual(self.cycle(times=(1,12)).incident, "STALE_OBSERVATION")

    def test_clock_reversal_latches(self):
        self.assertEqual(self.cycle(times=(2,1)).incident, "STALE_OBSERVATION")

    def test_interruption_leaves_pending_and_restart_latches(self):
        with self.assertRaises(KeyboardInterrupt):
            self.cycle(Mock(side_effect=KeyboardInterrupt))
        with WatchdogLedger(self.root) as ledger:
            self.assertEqual(ledger.view(), (1,None))
        self.assertEqual(self.cycle().incident, "INTERRUPTED_OR_COMPETING_WATCH")

    def test_bad_receipt_latches(self):
        self.assertEqual(self.cycle(lambda: replace(flat(), may_trade=True)).incident, "UNVERIFIED")

    def test_bracket_is_attention_not_authority(self):
        result = self.cycle(lambda: replace(flat(),stage="BRACKET_MATCHED_ONE_OBSERVATION",
            position_count=1,open_order_count=2,observed_bracket=True,needs_operator=True))
        self.assertEqual(result.outcome,"BRACKET_OBSERVED")
        self.assertTrue(result.needs_operator)
        self.assertFalse(result.may_trade)
        self.assertFalse(result.may_close)

    def observed_cycle(self, mutate):
        # Exercise the actual observer and durable ledger, with only the
        # public transport and trading-journal/evidence dependencies mocked.
        from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
        from testnet_paper_review.test_testnet_readonly_emergency_watch import Journal, Evidence
        from testnet_paper_review.test_testnet_post_ack_public_reconciliation import FakeReads
        from testnet_paper_review.test_offline_bracket_reconciliation import proof
        from testnet_paper_review.test_offline_signer_boundary import valid
        from testnet_paper_review.offline_client_order_bundle import build_offline_client_order_bundle
        from testnet_paper_review.one_shot_protection_evidence import EvidenceReceipt
        case=proof()
        inputs=valid()
        self.assertEqual(inputs["plan"],case["plan"])
        bundle=build_offline_client_order_bundle(**inputs)
        record=EvidenceReceipt(plan=case["plan"],bundle=bundle,
                               response=case["response"],ack_present=True)
        claim=(bundle.request_id,bundle.plan_hash,bundle.code_sha,"RESPONSE_SEEN")
        case["positions"][0]["position"].update(
            unrealizedPnl="0.01",positionValue="19.75",returnOnEquity="0.0005")
        reader=FakeReads(case,mutate=mutate)
        def entry(path,*,read_only):
            self.assertIs(read_only,True)
            return Journal({"frozen":True,"claim":claim})
        def rescue(path,*,read_only):
            self.assertIs(read_only,True)
            return Journal(None)
        result=self.cycle(lambda:inspect_one_shot_exposure(
            reader=reader,journal_factory=entry,emergency_factory=rescue,
            evidence_factory=lambda:Evidence(record),
            evidence_root=self.root,clock=lambda:case["now_s"]))
        self.assertEqual(reader.calls,["clearinghouseState","openOrders","frontendOpenOrders"]*2)
        return result

    def test_changing_mark_is_bracket_observed_not_read_failed(self):
        def mutate(kind,value):
            if kind=="clearinghouseState":
                value["assetPositions"][0]["position"].update(
                    unrealizedPnl="0.02",positionValue="19.76",returnOnEquity="0.001")
            return value
        result=self.observed_cycle(mutate)
        self.assertEqual(result.outcome,"BRACKET_OBSERVED")
        self.assertIsNone(result.incident)
        self.assertTrue(result.needs_operator)
        self.assertFalse(result.may_trade)
        self.assertFalse(result.may_close)
        with WatchdogLedger(self.root) as ledger:
            self.assertEqual(ledger.view(),(0,None))

    def test_changed_size_still_latches_and_survives_restart(self):
        def mutate(kind,value):
            if kind=="clearinghouseState":
                value["assetPositions"][0]["position"]["szi"]="0.01"
            return value
        self.assertEqual(self.observed_cycle(mutate).incident,"UNVERIFIED")
        self.assertEqual(self.cycle().incident,"UNVERIFIED")

    def test_changed_stop_still_latches_and_survives_restart(self):
        def mutate(kind,value):
            if kind in ("openOrders","frontendOpenOrders"):
                return value[:-1]
            return value
        self.assertEqual(self.observed_cycle(mutate).incident,"UNVERIFIED")
        self.assertEqual(self.cycle().incident,"UNVERIFIED")

    def test_disappearing_foreign_exposure_cannot_be_archived_as_transport_failure(self):
        import hashlib
        import sqlite3
        from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
        from testnet_paper_review.test_testnet_readonly_emergency_watch import Journal
        from testnet_paper_review.offline_watchdog_recovery_review import RecoveryHold
        from testnet_paper_review.watchdog_recovery_transaction_review import (
            ACTION, OperatorApproval, archive_read_failure
        )
        reader=Mock(side_effect=[
            {"assetPositions":[{"position":{"coin":"SOL","szi":"0.30"}}]},[],[],
            {"assetPositions":[]},[],[]
        ])
        def entry(path,*,read_only):
            self.assertIs(read_only,True)
            return Journal({"frozen":False,"claim":None})
        def rescue(path,*,read_only):
            self.assertIs(read_only,True)
            return Journal(None)
        result=self.cycle(lambda:inspect_one_shot_exposure(
            reader=reader,journal_factory=entry,emergency_factory=rescue,
            evidence_root=self.root,clock=lambda:100))
        self.assertEqual(result.incident,"UNVERIFIED")
        self.assertEqual(reader.call_count,6)
        for _ in range(2):
            self.assertEqual(self.cycle().incident,"UNVERIFIED")
        path=self.root/"watchdog-incidents.sqlite3"
        backup=path.read_bytes()
        with sqlite3.connect(path) as db:
            revision=db.execute("SELECT MAX(revision) FROM watchdog_events").fetchone()[0]
        approval=OperatorApproval("a"*32,hashlib.sha256(backup).hexdigest(),99,ACTION,revision)
        observe=Mock(side_effect=[flat(),flat()])
        with self.assertRaises(RecoveryHold):
            archive_read_failure(self.root,approval=approval,backup_bytes=backup,
                                 observe=observe,clock=Mock(side_effect=[100,102,104,105]))
        observe.assert_not_called()
        with WatchdogLedger(self.root) as ledger:
            self.assertEqual(ledger.view(),(0,"UNVERIFIED"))

    def test_missing_ledger_prevents_observation(self):
        (self.root / "watchdog-incidents.sqlite3").unlink()
        inspect = Mock()
        with self.assertRaises(WatchdogStateHold):
            self.cycle(inspect)
        inspect.assert_not_called()

    def test_cli_fails_closed(self):
        with patch("testnet_paper_review.testnet_durable_watchdog_cycle.run_cycle") as run:
            with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                self.assertEqual(main([]),2)
                run.assert_not_called()
                run.side_effect = RuntimeError("private diagnostic")
                self.assertEqual(main(["--read-only-cycle"]),2)

if __name__ == "__main__":
    unittest.main()
