"""Offline real-ledger/real-checkpoint tests for the held worker boundary."""
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage
from testnet_paper_review import watchdog_v2_operational_supervisor_review as supervisor
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt, run_cycle
from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger


class WorkerBoundaryTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = self.root / "ledger"
        self.ledger.mkdir(mode=0o700)
        with WatchdogLedger(self.ledger, initialize=True):
            pass
        self.db = self.ledger / boundary.LEDGER
        self.legacy = self.root / "legacy.sqlite3"
        self.legacy.write_bytes(b"historical incident fixture")
        self.anchor = self.root / "anchor"
        self.anchor.mkdir(mode=0o700)
        self.fd = os.open(self.anchor, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.ready = cp.Checkpoint("a"*64, 0, "READY",
                                   hashlib.sha256(self.db.read_bytes()).hexdigest())
        (self.anchor / storage.STATE).write_text(json.dumps(asdict(self.ready)))
        (self.anchor / storage.STATE).chmod(0o600)
        (self.anchor / storage.LOCK).touch(mode=0o600)
        self.delivery = Mock()
        self.verify = Mock()
        self.observe = Mock(side_effect=self.observe_flat)
        p = patch("socket.socket", side_effect=AssertionError("network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def observe_flat(self):
        return boundary._encode(run_cycle(self.ledger, inspect=flat, clock=lambda: 0))

    def opened(self):
        return storage._lock_directory(self.fd, os.getuid())

    def worker(self, store):
        return boundary._WorkerBoundary(store=store, binding_id=self.ready.binding_id,
            directory=self.ledger, owner=os.getuid(), observe_once=self.observe,
            deliver_once=self.delivery)

    def cycle(self, store):
        return boundary._review_cycle(store, binding_id=self.ready.binding_id,
            directory=self.ledger, owner=os.getuid(), observe_once=self.observe,
            deliver_once=self.delivery, verify_context=self.verify)

    def test_real_two_cycles_and_preserved_legacy(self):
        with self.opened() as store:
            def observe():
                self.assertEqual(store.load().phase, "PENDING")
                return self.observe_flat()
            self.observe.side_effect = observe
            self.delivery.side_effect = lambda: self.assertEqual(store.load().phase, "READY")
            self.assertEqual(self.cycle(store), 1)
            self.assertEqual(self.cycle(store), 2)
        self.assertEqual(self.delivery.call_count, 2)
        self.assertEqual(self.observe.call_count, 2)
        self.assertEqual(self.legacy.read_bytes(), b"historical incident fixture")
        with WatchdogLedger(self.ledger) as ledger:
            self.assertEqual(ledger.view(), (0, None))

    def test_read_failed_never_delivers_and_pending_latches(self):
        self.observe.side_effect = lambda: boundary._encode(run_cycle(
            self.ledger, inspect=lambda: None, clock=lambda: 0))
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold):
                self.cycle(store)
            self.assertEqual(store.load().phase, "PENDING")
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold):
                self.cycle(store)
        self.observe.assert_called_once()
        self.delivery.assert_not_called()

    def test_malformed_receipt_latches_pending(self):
        self.observe.side_effect = None
        self.observe.return_value = b'{"outcome":"FLAT","outcome":"FLAT"}'
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold):
                self.cycle(store)
            self.assertEqual(store.load().phase, "PENDING")
        self.delivery.assert_not_called()

    def test_strict_wire_schema(self):
        raw = boundary._encode(CycleReceipt("FLAT", None, False))
        self.assertEqual(boundary._decode(raw), CycleReceipt("FLAT", None, False))
        good = json.loads(raw)
        for bad in (dict(good, may_trade=True), dict(good, may_close=0),
                    dict(good, needs_operator=0), dict(good, needs_operator=True),
                    dict(good, token="secret"), dict(good, incident="private"),
                    dict(good, outcome=[]), dict(good, outcome="READ_FAILED")):
            with self.subTest(bad=bad), self.assertRaises(boundary.BoundaryHold):
                boundary._decode(json.dumps(bad).encode())
        for bad in (b"a"*513, b"[]", b"\xff", b"", raw.decode()):
            with self.subTest(bad=bad), self.assertRaises(boundary.BoundaryHold):
                boundary._decode(bad)

    def test_sidecar_blocks_cycle_before_observation(self):
        (self.ledger / (boundary.LEDGER + "-wal")).touch()
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold):
                self.cycle(store)
            self.assertEqual(store.load(), self.ready)
        self.observe.assert_not_called()
        self.delivery.assert_not_called()

    def test_symlink_and_hardlink_rejected(self):
        other = self.root / "backup"
        os.link(self.db, other)
        with self.assertRaises(boundary.BoundaryHold):
            boundary._snapshot(self.ledger, owner=os.getuid())
        self.db.unlink()
        self.db.symlink_to(other)
        with self.assertRaises(boundary.BoundaryHold):
            boundary._snapshot(self.ledger, owner=os.getuid())

    def test_byte_identical_replacement_within_cycle_rejected(self):
        # Preserve the old inode so the replacement cannot reuse it.
        def observe():
            raw = self.observe_flat()
            old = self.ledger / "old.sqlite3"
            self.db.rename(old)
            shutil.copyfile(old, self.db)
            self.db.chmod(0o600)
            return raw
        self.observe.side_effect = observe
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold):
                self.cycle(store)
            self.assertEqual(store.load().phase, "PENDING")
        self.delivery.assert_not_called()

    def test_no_observation_until_durable_pending(self):
        with self.opened() as store:
            worker = self.worker(store)
            worker.snapshot()
            with self.assertRaises(boundary.BoundaryHold):
                worker.observe()
        self.observe.assert_not_called()

    def test_no_delivery_before_durable_ready_and_no_retry(self):
        with self.opened() as store:
            worker = self.worker(store)
            worker.snapshot()
            pending = replace(self.ready, phase="PENDING")
            store.advance(self.ready, pending)
            worker.observe()
            worker.snapshot()
            with self.assertRaises(boundary.BoundaryHold):
                worker.success()
            with self.assertRaises(boundary.BoundaryHold):
                worker.success()
        self.delivery.assert_not_called()

    def test_delivery_failure_never_retries(self):
        self.delivery.side_effect = RuntimeError("private path")
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold) as err:
                self.cycle(store)
            self.assertNotIn("private path", str(err.exception))
        self.delivery.assert_called_once()

    def test_held_observer_does_not_read_state_or_network(self):
        with patch.object(boundary.monitor, "_verify_existing_ledger") as ledger, \
                patch.object(boundary, "inspect_one_shot_exposure") as inspect:
            with self.assertRaises(boundary.BoundaryHold):
                boundary._held_observer()
            ledger.assert_not_called()
            inspect.assert_not_called()
        self.assertEqual(boundary.main(), 2)


if __name__ == "__main__":
    unittest.main()
