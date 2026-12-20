"""Offline IPC and fixed-launcher review; no systemd service or exchange access."""
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import sys
import time
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage
from testnet_paper_review import watchdog_v2_operational_supervisor_review as supervisor
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as launcher
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt, run_cycle
from testnet_paper_review.test_offline_watchdog_receipt_bridge import flat
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger


FLAT = boundary._encode(CycleReceipt("FLAT", None, False))
ROOT = str(Path(__file__).resolve().parents[1])
FIXTURE_CODE = ("import sys; sys.path.insert(0, " + repr(ROOT) + "); "
    "from testnet_paper_review.watchdog_v2_sandbox_launcher_review import _reply; "
    "sys.stdout.buffer.write(_reply(sys.stdin.buffer.read(), lambda: " + repr(FLAT) + "))")


class SandboxLauncherTests(unittest.TestCase):
    def setUp(self):
        self.challenge = launcher._Challenge("a"*64, "b"*64, 3)
        self.request = launcher._request(self.challenge)
        self.state = cp.Checkpoint("b"*64, 3, "PENDING", "c"*64)
        self.store = Mock()
        self.store.load.return_value = self.state
        self.verify = Mock()
        self.observe = Mock(return_value=FLAT)
        self.launch = Mock(side_effect=lambda request: launcher._reply(request, self.observe))
        p = patch("socket.socket", side_effect=AssertionError("network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def invoke(self):
        return launcher._invoke_bound(self.store, binding_id=self.state.binding_id,
            verify_context=self.verify, launch_once=self.launch)

    def fixture(self, code, *, timeout=2):
        return launcher._capture((sys.executable, "-I", "-B", "-c", code),
                                 self.request, timeout=timeout)

    def test_exact_request_and_one_bound_reply(self):
        response = launcher._reply(self.request, self.observe)
        self.assertEqual(launcher._accept(self.challenge, response), FLAT)
        self.observe.assert_called_once()
        doc = json.loads(response)
        self.assertEqual(set(doc), launcher.REPLY_FIELDS)
        self.assertNotIn("account", doc["receipt"])

    def test_real_private_pipe_fixture(self):
        response = self.fixture(FIXTURE_CODE)
        self.assertEqual(launcher._accept(self.challenge, response), FLAT)

    def test_nonzero_child_rejects_even_valid_reply(self):
        with self.assertRaises(launcher.LauncherHold):
            self.fixture(FIXTURE_CODE + "; raise SystemExit(3)")

    def test_oversized_stdout_rejected(self):
        with self.assertRaises(launcher.LauncherHold):
            self.fixture("import sys; sys.stdin.buffer.read(); sys.stdout.buffer.write(b'x'*4096)")

    def test_timeout_is_bounded(self):
        start = time.monotonic()
        with self.assertRaises(launcher.LauncherHold):
            self.fixture("import sys,time; sys.stdin.buffer.read(); time.sleep(10)", timeout=0.1)
        self.assertLess(time.monotonic()-start, 3)

    def test_empty_reply_rejected(self):
        with self.assertRaises(launcher.LauncherHold):
            self.fixture("import sys; sys.stdin.buffer.read()")

    def test_stale_nonce_binding_or_sequence_rejected(self):
        valid = json.loads(launcher._reply(self.request, self.observe))
        for fields in ({"nonce": "f"*64}, {"binding_id": "f"*64}, {"sequence": 4},
                       {"version": True}, {"sequence": True}, {"extra": "secret"}):
            with self.subTest(fields=fields), self.assertRaises(launcher.LauncherHold):
                launcher._accept(self.challenge, launcher._dump(dict(valid, **fields)))

    def test_invalid_request_never_invokes_observer(self):
        good = json.loads(self.request)
        for bad in (b'{"version":1,"version":1}', b"x"*257,
                    launcher._dump(dict(good, sequence=-1)),
                    launcher._dump(dict(good, nonce="x")),
                    launcher._dump(dict(good, receipt={})),
                    launcher._dump(dict(good, version=True))):
            with self.subTest(bad=bad), self.assertRaises(launcher.LauncherHold):
                launcher._reply(bad, self.observe)
        self.observe.assert_not_called()

    def test_forbidden_receipt_and_private_error_rejected(self):
        data = json.loads(launcher._reply(self.request, self.observe))
        data["receipt"]["may_trade"] = True
        with self.assertRaises(launcher.LauncherHold):
            launcher._accept(self.challenge, launcher._dump(data))
        self.observe.side_effect = RuntimeError("private token")
        with self.assertRaises(launcher.LauncherHold) as err:
            launcher._reply(self.request, self.observe)
        self.assertNotIn("private token", str(err.exception))

    def test_bound_launch_checks_context_before_after_and_once(self):
        self.assertEqual(self.invoke(), FLAT)
        self.assertEqual(self.verify.call_count, 2)
        self.launch.assert_called_once()
        self.observe.assert_called_once()
        first = json.loads(self.launch.call_args.args[0])["nonce"]
        # A distinct supervisor sequence represents a distinct invocation.
        self.store.load.return_value = replace(self.state, sequence=4)
        self.assertEqual(self.invoke(), FLAT)
        second = json.loads(self.launch.call_args.args[0])["nonce"]
        self.assertNotEqual(first, second)

    def test_no_launch_without_matching_pending(self):
        for state in (replace(self.state, phase="READY"), replace(self.state, binding_id="c"*64)):
            self.store.load.return_value = state
            with self.assertRaises(launcher.LauncherHold):
                launcher._invoke_bound(self.store, binding_id="b"*64,
                    verify_context=self.verify, launch_once=self.launch)
        self.launch.assert_not_called()

    def test_changed_context_and_checkpoint_reject_reply(self):
        self.verify.side_effect = [None, RuntimeError("approval expired")]
        with self.assertRaises(launcher.LauncherHold):
            self.invoke()
        self.launch.assert_called_once()
        self.verify.side_effect = None
        self.store.load.side_effect = [self.state, replace(self.state, sequence=4)]
        with self.assertRaises(launcher.LauncherHold):
            self.invoke()
        self.assertEqual(self.launch.call_count, 2)

    def test_real_checkpoint_worker_replay_cannot_deliver_second_heartbeat(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ledger = root / "ledger"
            anchor = root / "anchor"
            ledger.mkdir(mode=0o700)
            anchor.mkdir(mode=0o700)
            with WatchdogLedger(ledger, initialize=True):
                pass
            initial = cp.Checkpoint("b"*64, 0, "READY",
                hashlib.sha256((ledger / boundary.LEDGER).read_bytes()).hexdigest())
            (anchor / storage.STATE).write_text(json.dumps(asdict(initial)))
            (anchor / storage.STATE).chmod(0o600)
            (anchor / storage.LOCK).touch(mode=0o600)
            delivery = Mock()
            observations = Mock(side_effect=lambda: boundary._encode(run_cycle(
                ledger, inspect=flat, clock=lambda: 0)))
            prior_reply = []
            def launch(request):
                if prior_reply:
                    return prior_reply[0]  # Deliberately stale response.
                result = launcher._reply(request, observations)
                prior_reply.append(result)
                return result
            fd = os.open(anchor, os.O_RDONLY | os.O_DIRECTORY)
            try:
                with storage._lock_directory(fd, os.getuid()) as store:
                    def observe_once():
                        return launcher._invoke_bound(store, binding_id=initial.binding_id,
                            verify_context=self.verify, launch_once=launch)
                    def cycle():
                        return boundary._review_cycle(store, binding_id=initial.binding_id,
                            directory=ledger, owner=os.getuid(), observe_once=observe_once,
                            deliver_once=delivery, verify_context=self.verify)
                    self.assertEqual(cycle(), 1)
                    with self.assertRaises(supervisor.SupervisorHold):
                        cycle()
                    self.assertEqual(store.load().phase, "PENDING")
                    self.assertEqual(store.load().sequence, 1)
                    with self.assertRaises(supervisor.SupervisorHold):
                        cycle()
                delivery.assert_called_once()
                observations.assert_called_once()
            finally:
                os.close(fd)

    def test_fixed_argv_has_no_signer_or_heartbeat_credential(self):
        unit = launcher.UNIT_PREFIX + "a"*32 + ".service"
        args = launcher._argv(unit)
        self.assertEqual(args[0], launcher.SYSTEMD_RUN)
        self.assertEqual(args[-6:], ("--", launcher.PYTHON, "-I", "-B", "-c", launcher.WORKER_CODE))
        for option in ("User=testadmin", "ProtectHome=tmpfs", "ProtectSystem=strict",
                       "PrivateNetwork=yes", "IPAddressDeny=any", "RestrictAddressFamilies=AF_UNIX",
                       "BindReadOnlyPaths="+launcher.TRADING_STATE,
                       "ReadWritePaths="+launcher.V2_STATE, "TimeoutStartSec=8s", "KillMode=control-group"):
            self.assertIn(option, args)
        self.assertFalse(any("LoadCredential" in x for x in args))
        self.assertFalse(any("crypto-yall-watchdog-state" in x for x in args))
        with self.assertRaises(launcher.LauncherHold):
            launcher._argv("testnet-readonly-watchdog.service")

    def test_every_production_entrypoint_remains_held(self):
        with patch.object(launcher.subprocess, "Popen") as popen, \
             patch.object(boundary, "_held_observer") as reader:
            with self.assertRaises(launcher.LauncherHold):
                launcher._held_launch(self.store, binding_id="b"*64, verify_context=self.verify)
            with self.assertRaises(launcher.LauncherHold):
                launcher._held_supervised_cycle(self.store, binding_id="b"*64,
                    verify_context=self.verify, deliver_once=Mock())
            self.assertEqual(launcher._held_worker_entry(), 2)
            self.assertEqual(launcher.main(), 2)
            popen.assert_not_called()
            reader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
