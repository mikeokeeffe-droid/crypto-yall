"""Offline candidate adapter checks. No exchange access or real host state."""
from contextlib import closing, redirect_stderr
from io import StringIO
from pathlib import Path
import os
import hashlib
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from testnet_paper_review import watchdog_v2_monitoring_adapter as adapter
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger
from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat

class MonitoringAdapterTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.state=self.root/"v2"
        self.state.mkdir(mode=0o700)
        self.path=self.state/"watchdog-incidents.sqlite3"
        p=patch.object(adapter,"STATE_DIRECTORY",self.state)
        p.start()
        self.addCleanup(p.stop)
        p=patch.object(adapter,"inspect_one_shot_exposure",return_value=flat())
        self.observer=p.start()
        self.addCleanup(p.stop)

    def initialize(self):
        with WatchdogLedger(self.state,initialize=True):
            pass
        self.deployment = {"reviewed_commit": "a" * 40, "manifest_sha256": "b" * 64,
                           "legacy_backup_sha256": "c" * 64}
        self.record = dict(self.deployment, scope=adapter.binding.SCOPE,
                           initial_ledger_sha256=hashlib.sha256(self.path.read_bytes()).hexdigest())

    def test_candidate_holds_without_reading_state(self):
        with patch.object(adapter,"_verify_existing_ledger") as verify:
            with self.assertRaises(adapter.MonitoringHold):
                adapter._candidate_cycle()
            verify.assert_not_called()
        self.observer.assert_not_called()

    def test_cli_remains_inert_even_if_internal_flag_changed(self):
        with patch.object(adapter,"COMMISSIONING_HOLD",False),patch.object(adapter,"_candidate_cycle") as run:
            with redirect_stderr(StringIO()):
                self.assertEqual(adapter.main(["--activate"]),2)
            run.assert_not_called()
        self.observer.assert_not_called()

    def test_missing_ledger_never_recreated(self):
        with patch.object(adapter,"COMMISSIONING_HOLD",False):
            with self.assertRaises(adapter.MonitoringHold):
                adapter._candidate_cycle()
        self.assertFalse(self.path.exists())
        self.observer.assert_not_called()

    def test_valid_history_is_read_only_during_validation(self):
        self.initialize()
        before=self.path.read_bytes()
        adapter._verify_existing_ledger()
        self.assertEqual(self.path.read_bytes(),before)
        self.observer.assert_not_called()

    def test_legacy_or_noncontiguous_history_rejected(self):
        self.initialize()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO watchdog_events VALUES(3,'READ_FAILED')")
        with self.assertRaises(adapter.MonitoringHold):
            adapter._verify_existing_ledger()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DROP TABLE watchdog_events")
        with self.assertRaises(adapter.MonitoringHold):
            adapter._verify_existing_ledger()
        self.observer.assert_not_called()

    def test_wrong_permissions_and_links_rejected(self):
        self.initialize()
        self.path.chmod(0o644)
        with self.assertRaises(adapter.MonitoringHold):
            adapter._verify_existing_ledger()
        self.path.chmod(0o600)
        other=self.root/"other"
        os.link(self.path,other)
        with self.assertRaises(adapter.MonitoringHold):
            adapter._verify_existing_ledger()
        self.path.unlink()
        self.path.symlink_to(other)
        with self.assertRaises(adapter.MonitoringHold):
            adapter._verify_existing_ledger()
        self.observer.assert_not_called()

    def test_missing_or_wrong_binding_blocks_observation(self):
        self.initialize()
        with patch.object(adapter,"COMMISSIONING_HOLD",False):
            with self.assertRaises(adapter.MonitoringHold):
                adapter._candidate_cycle()
            self.record["initial_ledger_sha256"] = "d" * 64
            with self.assertRaises(adapter.MonitoringHold):
                adapter._candidate_cycle(binding_record=self.record, deployment=self.deployment)
        self.observer.assert_not_called()

    def test_noninitial_state_rejected_even_with_matching_hash(self):
        self.initialize()
        with WatchdogLedger(self.state) as ledger:
            ledger.begin()
        self.record["initial_ledger_sha256"] = hashlib.sha256(self.path.read_bytes()).hexdigest()
        with patch.object(adapter,"COMMISSIONING_HOLD",False):
            with self.assertRaises(adapter.MonitoringHold):
                adapter._candidate_cycle(binding_record=self.record, deployment=self.deployment)
        self.observer.assert_not_called()

    def test_integration_only_with_mocked_observation(self):
        self.initialize()
        with patch.object(adapter,"COMMISSIONING_HOLD",False),patch("socket.socket",side_effect=AssertionError("network forbidden")):
            receipt=adapter._candidate_cycle(binding_record=self.record, deployment=self.deployment)
        self.observer.assert_called_once_with()
        self.assertEqual(receipt.outcome,"FLAT")
        self.assertFalse(receipt.may_trade)
        self.assertFalse(receipt.may_close)

if __name__=="__main__":
    unittest.main()
