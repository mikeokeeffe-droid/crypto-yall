"""Offline durable checkpoint and supervisor ordering regressions."""
from dataclasses import replace
import unittest
from unittest.mock import patch
from testnet_paper_review import watchdog_v2_supervisor_review as s
from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat

class SupervisorTests(unittest.TestCase):
    def setUp(self):
        p = patch("socket.socket", side_effect=AssertionError("network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def test_repeated_cycles_reload_durable_checkpoint(self):
        result = s.rehearse([flat(), flat(), flat()])
        self.assertEqual((result.completed_cycles, result.checkpoint_phase,
                          result.would_ping_count), (3, "READY", 3))
        self.assertFalse(result.monitoring_authorized)
        self.assertFalse(result.may_send_heartbeat)
        self.assertFalse(result.may_trade)
        self.assertFalse(result.may_close)
        self.assertTrue(result.legacy_incident_unresolved)

    def test_failed_observation_latches_pending_and_stops(self):
        result = s.rehearse([flat(), None, flat()])
        self.assertEqual((result.completed_cycles, result.checkpoint_phase,
                          result.would_ping_count), (1, "PENDING", 1))

    def test_pending_is_persisted_before_observation(self):
        original = s.run_cycle
        def observe(directory, **kwargs):
            self.assertEqual(s._load(directory.parent / "checkpoint.json").phase,
                             "PENDING")
            return original(directory, **kwargs)
        with patch.object(s, "run_cycle", side_effect=observe) as run:
            self.assertEqual(s.rehearse([flat()]).completed_cycles, 1)
            run.assert_called_once()

    def test_pending_save_failure_prevents_observation(self):
        original = s._save
        def save(path, state):
            if state.phase == "PENDING":
                raise OSError("simulated persistence failure")
            original(path, state)
        with patch.object(s, "_save", side_effect=save), patch.object(s, "run_cycle") as run:
            with self.assertRaises(OSError):
                s.rehearse([flat()])
            run.assert_not_called()

    def test_ready_save_failure_prevents_success(self):
        original = s._save
        saved = []
        def save(path, state):
            if state.sequence == 1 and state.phase == "READY":
                self.assertEqual(s._load(path).phase, "PENDING")
                raise OSError("simulated persistence failure")
            original(path, state)
            saved.append(state.phase)
        with patch.object(s, "_save", side_effect=save):
            with self.assertRaises(OSError):
                s.rehearse([flat()])
        self.assertEqual(saved, ["READY", "PENDING"])

    def test_authority_or_foreign_exposure_does_not_succeed(self):
        for receipt in (replace(flat(), may_trade=True),
                        replace(flat(), stage="UNOWNED_EXPOSURE",
                                position_count=1, needs_operator=True)):
            result = s.rehearse([receipt, flat()])
            self.assertEqual(result.completed_cycles, 0)
            self.assertEqual(result.checkpoint_phase, "PENDING")

    def test_offline_boundary_and_entrypoint(self):
        with patch.object(s, "TemporaryDirectory") as directory:
            for bad in ([], [{}], [flat()]*101):
                with self.assertRaises(ValueError):
                    s.rehearse(bad)
            with patch.object(s, "REVIEW_HOLD", False):
                with self.assertRaises(RuntimeError):
                    s.rehearse([flat()])
            directory.assert_not_called()
        self.assertEqual(s.main(), 2)

if __name__ == "__main__":
    unittest.main()
