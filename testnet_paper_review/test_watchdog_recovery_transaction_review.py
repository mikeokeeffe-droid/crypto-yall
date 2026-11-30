"""Offline recovery transaction tests; disposable SQLite state only."""
from dataclasses import replace
import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger
from testnet_paper_review.offline_watchdog_recovery_review import RecoveryHold
from testnet_paper_review.watchdog_recovery_transaction_review import (
    ACTION, OperatorApproval, archive_read_failure,
)

class RecoveryTransactionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "watchdog-incidents.sqlite3"
        with WatchdogLedger(self.root, initialize=True) as ledger:
            ledger.begin()
            ledger.finish("READ_FAILED")
        self.backup = self.path.read_bytes()
        self.approval = OperatorApproval("a"*32,
            hashlib.sha256(self.backup).hexdigest(), 99, ACTION, 2)

    def recover(self, **changes):
        args = dict(approval=self.approval, backup_bytes=self.backup,
                    observe=Mock(side_effect=[flat(), flat()]),
                    clock=Mock(side_effect=[100,102,104,105]))
        args.update(changes)
        return archive_read_failure(self.root, **args)

    def state(self):
        with WatchdogLedger(self.root) as ledger:
            return ledger.view()

    def history(self):
        with sqlite3.connect(self.path) as db:
            if not db.execute("SELECT name FROM sqlite_master WHERE "
                              "type='table' AND name='recovery_history'").fetchall():
                return []
            return db.execute("SELECT * FROM recovery_history").fetchall()

    def assert_latched(self):
        self.assertEqual(self.state(), (0,"READ_FAILED"))
        self.assertEqual(self.history(), [])

    def test_success_archives_and_preserves_backup(self):
        self.assertEqual(self.recover(),
                         "WATCHDOG_INCIDENT_ARCHIVED_NO_TRADING_AUTHORITY")
        self.assertEqual(self.state(), (0,None))
        self.assertEqual(self.history(), [("a"*32,"READ_FAILED",
            self.approval.backup_sha256,99,102,104,105,2)])
        with sqlite3.connect(":memory:") as db:
            db.deserialize(self.backup)
            self.assertEqual(db.execute("SELECT pending,incident FROM watchdog").fetchall(),
                             [(0,"READ_FAILED")])

    def test_wrong_action_or_digest_never_observes(self):
        for changes in (dict(action="TRADE"),dict(backup_sha256="b"*64),
                        dict(approval_id=""),dict(approved_at_s=True)):
            observe = Mock()
            with self.subTest(changes=changes), self.assertRaises(RecoveryHold):
                self.recover(approval=replace(self.approval,**changes),observe=observe)
            observe.assert_not_called()
            self.assert_latched()

    def test_backup_state_mismatch_never_observes(self):
        with WatchdogLedger(self.root) as ledger:
            ledger.begin()
        observe = Mock()
        with self.assertRaises(RecoveryHold):
            self.recover(observe=observe)
        observe.assert_not_called()
        self.assertEqual(self.state(),(1,"READ_FAILED"))
        self.assertEqual(self.history(),[])

    def test_expired_approval_never_observes(self):
        observe = Mock()
        with self.assertRaises(RecoveryHold):
            self.recover(clock=Mock(return_value=130),observe=observe)
        observe.assert_not_called()
        self.assert_latched()

    def test_bad_second_read_rolls_back(self):
        for bad in (None,replace(flat(),position_count=1),
                    replace(flat(),open_order_count=1),
                    replace(flat(),stage="ENTRY_CONSUMED_BUT_FLAT")):
            with self.subTest(bad=bad), self.assertRaises(RecoveryHold):
                self.recover(observe=Mock(side_effect=[flat(),bad]))
            self.assert_latched()

    def test_exception_and_interruption_roll_back(self):
        for error in (TimeoutError,KeyboardInterrupt):
            with self.subTest(error=error),self.assertRaises(error):
                self.recover(observe=Mock(side_effect=[flat(),error]))
            self.assert_latched()

    def test_expired_or_replayed_observation_rolls_back(self):
        for times in ([100,102,104,131],[100,102,102,105],[100,98,104,105]):
            with self.subTest(times=times),self.assertRaises(RecoveryHold):
                self.recover(clock=Mock(side_effect=times))
            self.assert_latched()

    def test_repeated_recovery_does_not_clear_new_incident(self):
        self.recover()
        archived = self.history()
        with WatchdogLedger(self.root) as ledger:
            ledger.begin()
            ledger.finish("READ_FAILED")
        with self.assertRaises(RecoveryHold):
            self.recover()
        self.assertEqual(self.state(), (0,"READ_FAILED"))
        self.assertEqual(self.history(),archived)
        new_backup = self.path.read_bytes()
        new_approval = replace(self.approval,
            backup_sha256=hashlib.sha256(new_backup).hexdigest(),incident_revision=4)
        with self.assertRaises(sqlite3.IntegrityError):
            self.recover(approval=new_approval,backup_bytes=new_backup)
        self.assertEqual(self.state(), (0,"READ_FAILED"))
        self.assertEqual(self.history(),archived)

    def test_revision_mismatch_blocks_before_read(self):
        for revision in (1,3,True):
            observe = Mock()
            with self.subTest(revision=revision),self.assertRaises(RecoveryHold):
                self.recover(approval=replace(self.approval,incident_revision=revision),
                             observe=observe)
            observe.assert_not_called()
            self.assert_latched()

    def test_intervening_read_failure_invalidates_old_backup(self):
        with WatchdogLedger(self.root) as ledger:
            ledger.begin()
            ledger.finish("READ_FAILED")
        observe = Mock()
        with self.assertRaises(RecoveryHold):
            self.recover(observe=observe)
        observe.assert_not_called()
        self.assert_latched()

    def test_other_fault_preserved_and_blocks_even_with_current_backup(self):
        for fault in ("UNKNOWN_ACK","MISSING_STOP","BRACKET_OBSERVED"):
            with self.subTest(fault=fault):
                with WatchdogLedger(self.root) as ledger:
                    ledger.begin()
                    ledger.finish(fault)
                    self.assertEqual(ledger.view(),(0,"READ_FAILED"))
                with sqlite3.connect(self.path) as db:
                    events=db.execute("SELECT revision,event FROM watchdog_events ORDER BY revision").fetchall()
                self.assertEqual(events[-1][1],fault)
                backup=self.path.read_bytes()
                approval=replace(self.approval,incident_revision=events[-1][0],
                                 backup_sha256=hashlib.sha256(backup).hexdigest())
                observe=Mock()
                with self.assertRaises(RecoveryHold):
                    self.recover(approval=approval,backup_bytes=backup,observe=observe)
                observe.assert_not_called()
                self.assert_latched()

    def test_legacy_history_cannot_be_recovered(self):
        with sqlite3.connect(self.path) as db:
            db.execute("DROP TABLE watchdog_events")
        backup=self.path.read_bytes()
        approval=replace(self.approval,backup_sha256=hashlib.sha256(backup).hexdigest())
        observe=Mock()
        with self.assertRaises(RecoveryHold):
            self.recover(approval=approval,backup_bytes=backup,observe=observe)
        observe.assert_not_called()
        self.assert_latched()

if __name__ == "__main__":
    unittest.main()
