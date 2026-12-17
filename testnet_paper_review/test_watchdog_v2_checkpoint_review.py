"""Pure offline continuity transitions, including restart and rollback fixtures."""
from dataclasses import replace
import hashlib
import unittest
from testnet_paper_review import watchdog_v2_checkpoint_review as c
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt

class CheckpointTests(unittest.TestCase):
    def setUp(self):
        self.before = b"initial"
        self.after = b"updated ledger"
        deployment = {"reviewed_commit": "a"*40, "manifest_sha256": "b"*64,
                      "legacy_backup_sha256": "c"*64}
        binding = dict(deployment, scope="TESTNET_MONITORING_ONLY",
                       initial_ledger_sha256=hashlib.sha256(self.before).hexdigest())
        self.ready = c.initial_checkpoint(binding, deployment=deployment,
                                          snapshot=self.before)
        self.bid = self.ready.binding_id
        self.flat = CycleReceipt("FLAT", None, False)

    def prepare(self, state=None, sequence=0, snapshot=None):
        return c.prepare_cycle(self.ready if state is None else state,
            binding_id=self.bid, expected_sequence=sequence,
            snapshot=self.before if snapshot is None else snapshot)

    def finish(self, state, receipt=None, snapshot=None):
        return c.complete_cycle(state, binding_id=self.bid, expected_sequence=0,
            snapshot=self.after if snapshot is None else snapshot,
            receipt=self.flat if receipt is None else receipt)

    def test_clean_transition_and_restart(self):
        pending = self.prepare()
        self.assertEqual(pending.phase, "PENDING")
        ready = self.finish(pending)
        self.assertEqual((ready.phase, ready.sequence), ("READY", 1))
        self.assertEqual(self.prepare(ready, 1, self.after).phase, "PENDING")

    def test_unchanged_flat_snapshot_still_advances_sequence(self):
        ready = self.finish(self.prepare(), snapshot=self.before)
        self.assertEqual(ready.sequence, 1)
        self.assertEqual(ready.ledger_sha256, self.ready.ledger_sha256)

    def test_interrupted_cycle_cannot_restart(self):
        with self.assertRaises(c.ContinuityHold):
            self.prepare(self.prepare())

    def test_stale_checkpoint_and_old_snapshot_rejected(self):
        ready = self.finish(self.prepare())
        with self.assertRaises(c.ContinuityHold):
            self.prepare(self.ready, 1, self.before)
        with self.assertRaises(c.ContinuityHold):
            self.prepare(ready, 1, self.before)

    def test_foreign_or_malformed_checkpoint_rejected(self):
        for state in (replace(self.ready, binding_id="d"*64),
                      replace(self.ready, sequence=True),
                      replace(self.ready, ledger_sha256="bad"),
                      replace(self.ready, phase="UNKNOWN")):
            with self.assertRaises(c.ContinuityHold):
                self.prepare(state)

    def test_fault_or_authority_never_completes(self):
        pending = self.prepare()
        for receipt in (CycleReceipt("READ_FAILED", "READ_FAILED", True),
                        replace(self.flat, may_trade=True),
                        replace(self.flat, may_close=True),
                        replace(self.flat, needs_operator=True), {}):
            with self.assertRaises(c.ContinuityHold):
                self.finish(pending, receipt)
        self.assertEqual(pending.phase, "PENDING")

    def test_completion_requires_pending(self):
        with self.assertRaises(c.ContinuityHold):
            self.finish(self.ready)

    def test_bad_snapshot_never_prepares_or_completes(self):
        with self.assertRaises(c.ContinuityHold):
            self.prepare(snapshot=b"")
        with self.assertRaises(c.ContinuityHold):
            self.finish(self.prepare(), snapshot=b"")

if __name__ == "__main__":
    unittest.main()
