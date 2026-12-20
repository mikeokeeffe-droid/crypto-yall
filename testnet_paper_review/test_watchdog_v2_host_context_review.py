"""Offline root-policy/Ed25519 verification using disposable fixture keys."""
from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_commissioning_review as commissioning
from testnet_paper_review import watchdog_v2_host_context_review as ctx


class HostContextTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.trust = self.root / "trust"
        self.trust.mkdir(mode=0o700)
        self.fd = os.open(self.trust, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.key = self.root / "fixture-private.pem"
        self.public = self.root / "fixture-public.der"
        self.make_key(self.key, self.public)
        self.pub_bytes = self.public.read_bytes()
        self.backup = b"preserved legacy incident backup fixture"
        self.host = ctx._host_fingerprint(b"1"*32+b"\n")
        self.binding = "b"*64
        self.measurement = {"host_fingerprint": self.host, "manifest_sha256": "c"*64,
                            "executables": {name: "d"*64 for name in ctx.EXECUTABLES}}
        self.measure = Mock(side_effect=lambda: deepcopy(self.measurement))
        self.policy = {"version": ctx.VERSION, "scope": commissioning.SCOPE,
            "host_fingerprint": self.host, "binding_id": self.binding,
            "operator_key_sha256": ctx._digest(self.pub_bytes), "reviewed_commit": "e"*40,
            "manifest_sha256": self.measurement["manifest_sha256"],
            "legacy_backup_sha256": ctx._digest(self.backup),
            "legacy_destination_sha256": "f"*64, "v2_destination_sha256": "a"*64,
            "operator_reference": "fixture-approved-operator",
            "executables": deepcopy(self.measurement["executables"]),
            "endpoint_hosts": {"broker":"api.hyperliquid-testnet.xyz","heartbeat":"hc-ping.com"}}
        self.record = {"scope": commissioning.SCOPE,
            **{k: self.policy[k] for k in ("reviewed_commit", "manifest_sha256",
                 "legacy_backup_sha256", "legacy_destination_sha256", "v2_destination_sha256",
                 "operator_reference")}, "issued_at": 100, "expires_at": 200,
            "evidence": {k: "fixture/"+k for k in commissioning.REQUIRED_EVIDENCE},
            "authority": {k: False for k in commissioning.FORBIDDEN_AUTHORITY}}
        self.write_trust(ctx.PUBLIC_KEY, self.pub_bytes)
        self.write_trust(ctx.LEGACY_BACKUP, self.backup)
        self.write_policy()
        self.envelope = {"version": ctx.VERSION, "scope": commissioning.SCOPE,
            "host_fingerprint": self.host, "binding_id": self.binding,
            "operator_key_sha256": self.policy["operator_key_sha256"],
            "policy_sha256": ctx._digest(ctx._canonical(self.policy)), "approval": self.record}
        self.sign()
        p = patch("socket.socket", side_effect=AssertionError("network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def make_key(private, public):
        # Disposable fixture signing key; never an operational/key enrollment tool.
        subprocess.run((ctx.OPENSSL, "genpkey", "-algorithm", "ED25519", "-out", str(private)),
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        private.chmod(0o600)
        subprocess.run((ctx.OPENSSL, "pkey", "-in", str(private), "-pubout", "-outform", "DER",
                        "-out", str(public)), check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=5)

    def write_trust(self, name, data):
        path = self.trust / name
        path.write_bytes(data)
        path.chmod(0o600)

    def write_policy(self):
        self.write_trust(ctx.POLICY, ctx._canonical(self.policy))

    def sign(self, *, key=None, raw=None):
        self.write_trust(ctx.APPROVAL, ctx._canonical(self.envelope) if raw is None else raw)
        signature = self.root / "fixture.sig"
        subprocess.run((ctx.OPENSSL, "pkeyutl", "-sign", "-inkey", str(key or self.key),
                        "-rawin", "-in", str(self.trust / ctx.APPROVAL), "-out", str(signature)),
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        self.write_trust(ctx.SIGNATURE, signature.read_bytes())

    def check(self, now=150, binding=None):
        return ctx._check_bundle(self.fd, owner=os.getuid(), binding_id=binding or self.binding,
                                 measure_host=self.measure, now=now)

    def test_real_signature_and_enrolled_policy_verified(self):
        result = self.check()
        self.assertEqual(result.binding_id, self.binding)
        self.assertEqual(result.expires_at, 200)
        self.assertEqual(result.policy_sha256, self.envelope["policy_sha256"])
        self.assertEqual(set(result.__dict__), {"policy_sha256", "signed_approval_sha256", "binding_id", "expires_at"})

    def test_endpoint_pin_drift_rejected_by_real_signature(self):
        self.policy["endpoint_hosts"]["broker"]="example.org"
        self.write_policy()
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_signed_nonpublic_pin_still_rejected(self):
        self.policy["endpoint_hosts"]["broker"]="127.0.0.1"
        self.write_policy()
        self.envelope["policy_sha256"]=ctx._digest(ctx._canonical(self.policy))
        self.sign()
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_signed_approval_tampering_rejected(self):
        self.record["expires_at"] = 210
        self.write_trust(ctx.APPROVAL, ctx._canonical(self.envelope))
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_wrong_signing_key_rejected(self):
        other = self.root / "other-private.pem"
        self.make_key(other, self.root / "other-public.der")
        self.sign(key=other)
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_replaced_public_key_not_enrolled(self):
        other = self.root / "other-private.pem"
        pub = self.root / "other-public.der"
        self.make_key(other, pub)
        self.write_trust(ctx.PUBLIC_KEY, pub.read_bytes())
        self.sign(key=other)
        with self.assertRaises(ctx.ContextHold):
            self.check()
        self.measure.assert_not_called()

    def test_correct_signature_wrong_binding_host_or_policy_rejected(self):
        for field in ("binding_id", "host_fingerprint", "policy_sha256", "operator_key_sha256"):
            with self.subTest(field=field):
                original = self.envelope[field]
                self.envelope[field] = "9"*64
                self.sign()
                with self.assertRaises(ctx.ContextHold):
                    self.check()
                self.envelope[field] = original

    def test_valid_signature_cannot_authorize_trading_or_close(self):
        for field in commissioning.FORBIDDEN_AUTHORITY:
            with self.subTest(field=field):
                self.record["authority"][field] = True
                self.sign()
                with self.assertRaises(ctx.ContextHold):
                    self.check()
                self.record["authority"][field] = False

    def test_operator_reference_must_match_root_enrollment(self):
        self.record["operator_reference"] = "different-operator"
        self.sign()
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_approval_expired_or_future(self):
        for now in (99, 200, 201):
            with self.subTest(now=now), self.assertRaises(ctx.ContextHold):
                self.check(now)

    def test_wrong_actual_host_manifest_and_each_binary_rejected(self):
        for field in ("host_fingerprint", "manifest_sha256"):
            original = self.measurement[field]
            self.measurement[field] = "9"*64
            with self.subTest(field=field), self.assertRaises(ctx.ContextHold):
                self.check()
            self.measurement[field] = original
        for name in ctx.EXECUTABLES:
            original = self.measurement["executables"][name]
            self.measurement["executables"][name] = "9"*64
            with self.subTest(name=name), self.assertRaises(ctx.ContextHold):
                self.check()
            self.measurement["executables"][name] = original

    def test_legacy_backup_mismatch_without_modify_original(self):
        original = self.root / "legacy-original"
        original.write_bytes(b"READ_FAILED historical record")
        self.write_trust(ctx.LEGACY_BACKUP, b"other backup")
        with self.assertRaises(ctx.ContextHold):
            self.check()
        self.assertEqual(original.read_bytes(), b"READ_FAILED historical record")

    def test_modified_policy_even_when_signature_is_valid_for_old_policy(self):
        self.policy["v2_destination_sha256"] = "9"*64
        self.write_policy()
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_noncanonical_and_duplicate_approval_rejected_even_if_signed(self):
        canonical = ctx._canonical(self.envelope)
        for raw in (canonical+b"\n", b'{"version":1,"version":1}', b"[]"):
            self.sign(raw=raw)
            with self.assertRaises(ctx.ContextHold):
                self.check()

    def test_legacy_destination_reuse_forbidden_even_when_signed(self):
        self.policy["v2_destination_sha256"] = self.policy["legacy_destination_sha256"]
        self.record["v2_destination_sha256"] = self.policy["v2_destination_sha256"]
        self.write_policy()
        self.envelope["policy_sha256"] = ctx._digest(ctx._canonical(self.policy))
        self.sign()
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_insecure_mode_hardlink_and_symlink_rejected(self):
        p = self.trust / ctx.PUBLIC_KEY
        p.chmod(0o644)
        with self.assertRaises(ctx.ContextHold):
            self.check()
        p.chmod(0o600)
        other = self.root / "linked-key"
        os.link(p, other)
        with self.assertRaises(ctx.ContextHold):
            self.check()
        p.unlink()
        p.symlink_to(other)
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_trust_directory_mode_and_signature_length_rejected(self):
        self.trust.chmod(0o755)
        with self.assertRaises(ctx.ContextHold):
            self.check()
        self.trust.chmod(0o700)
        self.write_trust(ctx.SIGNATURE, b"x"*63)
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_non_ed25519_key_is_never_passed_to_openssl(self):
        with patch.object(ctx.subprocess, "run") as verify:
            with self.assertRaises(ctx.ContextHold):
                ctx._verify_signature(b"x"*44, b"message", b"x"*64)
            verify.assert_not_called()

    def test_wrong_checkpoint_binding_blocks_measurement(self):
        with self.assertRaises(ctx.ContextHold):
            self.check(binding="9"*64)
        self.measure.assert_not_called()

    def test_midcheck_admin_file_change_fails_closed(self):
        def measure():
            self.write_trust(ctx.POLICY, b"changed")
            return deepcopy(self.measurement)
        self.measure.side_effect = measure
        with self.assertRaises(ctx.ContextHold):
            self.check()

    def test_fingerprint_is_keyed_and_never_raw(self):
        self.assertEqual(len(self.host), 64)
        self.assertNotEqual(self.host, ctx._host_fingerprint(b"2"*32))
        self.assertNotEqual(self.host, ctx._digest(b"1"*32))
        for value in (b"0"*32, b"", b"abc", b"X"*32):
            with self.assertRaises(ctx.ContextHold):
                ctx._host_fingerprint(value)

    def test_production_entrypoints_remain_held(self):
        with patch.object(ctx, "_trusted_directory") as trust, \
             patch.object(ctx.launcher, "_held_supervised_cycle") as launch:
            with self.assertRaises(ctx.ContextHold):
                ctx._held_context(Mock(), binding_id=self.binding)
            with self.assertRaises(ctx.ContextHold):
                ctx._held_authenticated_cycle(Mock(), binding_id=self.binding, deliver_once=Mock())
            trust.assert_not_called()
            launch.assert_not_called()
        self.assertEqual(ctx.main(), 2)


class InvocationContextTests(unittest.TestCase):
    def setUp(self):
        self.wall = 150.0
        self.mono = 10.0
        self.scope = ctx._VerifiedScope("a"*64, "b"*64, "c"*64, 160)
        self.check = Mock(return_value=self.scope)
        self.session = ctx._InvocationContext(check=self.check, wall=lambda: self.wall,
                                               monotonic=lambda: self.mono)

    def test_repeated_reverification_pins_same_approval(self):
        self.session.verify()
        self.wall += 2
        self.mono += 2
        self.session.verify()
        self.assertEqual(self.check.call_count, 2)
        self.check.assert_called_with(152)

    def test_approval_replacement_poisoned_not_retried(self):
        self.session.verify()
        self.check.return_value = replace(self.scope, signed_approval_sha256="d"*64)
        with self.assertRaises(ctx.ContextHold):
            self.session.verify()
        self.check.return_value = self.scope
        with self.assertRaises(ctx.ContextHold):
            self.session.verify()
        self.assertEqual(self.check.call_count, 2)

    def test_expiry_during_signature_check_rejected(self):
        def check(now):
            self.wall += 10
            self.mono += 10
            return self.scope
        self.check.side_effect = check
        with self.assertRaises(ctx.ContextHold):
            self.session.verify()

    def test_wall_rollback_cannot_extend_approval(self):
        self.session.verify()
        self.wall += 8
        self.mono += 10  # Modest backward wall drift, but actual elapsed reaches expiry.
        with self.assertRaises(ctx.ContextHold):
            self.session.verify()
        self.check.assert_called_with(160)

    def test_monotonic_regression_and_large_drift_fail(self):
        self.session.verify()
        self.mono -= 1
        with self.assertRaises(ctx.ContextHold):
            self.session.verify()
        self.check.assert_called_once()


if __name__ == "__main__":
    unittest.main()
