"""Offline orchestration regression tests; no network or deployed state."""
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from testnet_paper_review import watchdog_v2_operational_supervisor_review as s
from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt

class SupervisorTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.fd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
        self.addCleanup(os.close,self.fd)
        self.snapshot=b"fixture ledger"
        self.ready=cp.Checkpoint("a"*64,0,"READY",
                                hashlib.sha256(self.snapshot).hexdigest())
        state=root/storage.STATE
        state.write_text(json.dumps(asdict(self.ready)))
        state.chmod(0o600)
        lock=root/storage.LOCK
        lock.touch()
        lock.chmod(0o600)
        self.worker=Mock()
        self.worker.snapshot.return_value=self.snapshot
        self.worker.observe.return_value=CycleReceipt("FLAT",None,False)
        self.verify=Mock()
        p=patch("socket.socket",side_effect=AssertionError("network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def invoke(self,store):
        return s._cycle(store,binding_id=self.ready.binding_id,
                        worker=self.worker,verify_context=self.verify)

    def open(self):
        return storage._lock_directory(self.fd,os.getuid())

    def test_two_cycles_and_correct_persistence_order(self):
        with self.open() as store:
            def observe():
                self.assertEqual(store.load().phase,"PENDING")
                return CycleReceipt("FLAT",None,False)
            def success():
                self.assertEqual(store.load().phase,"READY")
            self.worker.observe.side_effect=observe
            self.worker.success.side_effect=success
            self.assertEqual(self.invoke(store),1)
        with self.open() as store:
            self.assertEqual(store.load().sequence,1)
            self.worker.observe.side_effect=lambda: CycleReceipt("FLAT",None,False)
            self.worker.success.side_effect=None
            self.assertEqual(self.invoke(store),2)
        self.assertEqual(self.worker.success.call_count,2)

    def test_wrong_snapshot_blocks_observation(self):
        self.worker.snapshot.return_value=b"wrong"
        with self.open() as store:
            with self.assertRaises(s.SupervisorHold):
                self.invoke(store)
            self.assertEqual(store.load(),self.ready)
        self.worker.observe.assert_not_called()
        self.worker.success.assert_not_called()

    def test_fault_latches_pending_and_blocks_restart(self):
        self.worker.observe.return_value=CycleReceipt("READ_FAILED","READ_FAILED",True)
        with self.open() as store:
            with self.assertRaises(s.SupervisorHold):
                self.invoke(store)
            self.assertEqual(store.load().phase,"PENDING")
        with self.open() as store:
            with self.assertRaises(s.SupervisorHold):
                self.invoke(store)
        self.worker.observe.assert_called_once()
        self.worker.success.assert_not_called()

    def test_pending_write_failure_blocks_observation(self):
        with self.open() as store:
            with patch.object(store,"advance",side_effect=OSError):
                with self.assertRaises(s.SupervisorHold):
                    self.invoke(store)
        self.worker.observe.assert_not_called()
        self.worker.success.assert_not_called()

    def test_completion_write_failure_blocks_heartbeat(self):
        with self.open() as store:
            original=store.advance
            def advance(before,after):
                if after.phase=="READY":
                    raise OSError("fixture failure")
                original(before,after)
            with patch.object(store,"advance",side_effect=advance):
                with self.assertRaises(s.SupervisorHold):
                    self.invoke(store)
            self.assertEqual(store.load().phase,"PENDING")
        self.worker.success.assert_not_called()

    def test_stale_cycle_never_delivers(self):
        with self.open() as store, patch.object(s.time,"monotonic",side_effect=[0,13]):
            with self.assertRaises(s.SupervisorHold):
                self.invoke(store)
            self.assertEqual(store.load().phase,"PENDING")
        self.worker.success.assert_not_called()

    def test_context_failure_blocks_cycle(self):
        self.verify.side_effect=RuntimeError("invalid approval")
        with self.open() as store:
            with self.assertRaises(s.SupervisorHold):
                self.invoke(store)
        self.worker.observe.assert_not_called()
        self.worker.success.assert_not_called()

    def test_delivery_failure_is_not_retried(self):
        self.worker.success.side_effect=RuntimeError("private fixture")
        with self.open() as store:
            with self.assertRaises(s.SupervisorHold) as err:
                self.invoke(store)
            self.assertNotIn("private fixture",str(err.exception))
        self.worker.success.assert_called_once()

    def test_production_entrypoint_remains_held(self):
        with patch.object(storage,"_root_store") as root:
            with self.assertRaises(s.SupervisorHold):
                s._candidate(binding_id=self.ready.binding_id,
                             worker=self.worker,verify_context=self.verify)
            root.assert_not_called()
        self.assertEqual(s.main(),2)

if __name__=="__main__":
    unittest.main()
