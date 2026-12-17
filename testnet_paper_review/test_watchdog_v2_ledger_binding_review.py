"""Offline initial ledger binding fixtures; no production state or credentials."""
import hashlib
import unittest
from testnet_paper_review import watchdog_v2_ledger_binding_review as binding

class LedgerBindingTests(unittest.TestCase):
    def setUp(self):
        self.deployment = {"reviewed_commit": "a" * 40,
                           "manifest_sha256": "b" * 64,
                           "legacy_backup_sha256": "c" * 64}
        self.snapshot = b"synthetic initial ledger bytes"
        self.record = dict(self.deployment, scope=binding.SCOPE,
                           initial_ledger_sha256=hashlib.sha256(self.snapshot).hexdigest())

    def validate(self, snapshot=None):
        return binding.validate_initial_binding(
            self.record, deployment=self.deployment,
            ledger_bytes=self.snapshot if snapshot is None else snapshot)

    def test_match_grants_no_authority(self):
        result = self.validate()
        self.assertTrue(result.matches_binding)
        for field in ("authenticated", "may_monitor", "may_send_heartbeat",
                      "may_trade", "may_close"):
            self.assertIs(getattr(result, field), False)
        self.assertTrue(result.legacy_incident_unresolved)

    def test_different_or_modified_snapshot_rejected(self):
        for snapshot in (b"another ledger", self.snapshot + b"modified"):
            with self.assertRaises(binding.LedgerBindingHold):
                self.validate(snapshot)

    def test_deployment_or_backup_mismatch_rejected(self):
        for field in self.deployment:
            original = self.record[field]
            self.record[field] = "d" * len(original)
            with self.assertRaises(binding.LedgerBindingHold):
                self.validate()
            self.record[field] = original

    def test_scope_and_extra_authority_rejected(self):
        self.record["scope"] = "MAINNET"
        with self.assertRaises(binding.LedgerBindingHold):
            self.validate()
        self.record["scope"] = binding.SCOPE
        self.record["may_trade"] = True
        with self.assertRaises(binding.LedgerBindingHold):
            self.validate()

    def test_missing_and_invalid_digest_rejected(self):
        for digest in (None, "x" * 64, "a" * 63, "A" * 64):
            self.record["initial_ledger_sha256"] = digest
            with self.assertRaises(binding.LedgerBindingHold):
                self.validate()
        del self.record["initial_ledger_sha256"]
        with self.assertRaises(binding.LedgerBindingHold):
            self.validate()

    def test_invalid_snapshot_rejected(self):
        for snapshot in (b"", bytearray(b"x"), b"x" * (binding.MAX_INITIAL_BYTES + 1)):
            with self.assertRaises(binding.LedgerBindingHold):
                self.validate(snapshot)

if __name__ == "__main__":
    unittest.main()
