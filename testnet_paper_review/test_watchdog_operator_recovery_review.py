"""Offline tests of the held operator adapter; no host recovery or API calls."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from contextlib import redirect_stdout, redirect_stderr
from io import StringIO

from testnet_paper_review import watchdog_operator_recovery_review as adapter
from testnet_paper_review.watchdog_recovery_transaction_review import ACTION

class OperatorRecoveryTests(unittest.TestCase):
    def call(self,args):
        with redirect_stdout(StringIO()),redirect_stderr(StringIO()):
            return adapter.main(args)

    def test_release_hold_prevents_any_access(self):
        with patch.object(adapter,"_read_credential") as read, patch.object(adapter,"archive_read_failure") as recover:
            self.assertTrue(adapter.REVIEW_HOLD)
            self.assertEqual(self.call(["--operator-recovery"]),2)
            read.assert_not_called()
            recover.assert_not_called()

    def test_explicit_flag_required(self):
        with patch.object(adapter,"REVIEW_HOLD",False),patch.object(adapter,"_read_credential") as read:
            self.assertEqual(self.call([]),2)
            read.assert_not_called()

    def test_context_rejected_before_credentials(self):
        for uid,directory,key_readable in ((0,str(adapter.CREDENTIALS),False),
                (1000,"/tmp",False),(1000,str(adapter.CREDENTIALS),True)):
            with self.subTest(uid=uid,directory=directory,key=key_readable), patch.object(adapter,"REVIEW_HOLD",False),patch.object(adapter.os,"getuid",return_value=uid),patch.dict(adapter.os.environ,{"CREDENTIALS_DIRECTORY":directory}),patch.object(adapter.os,"access",return_value=key_readable),patch.object(adapter,"_read_credential") as read:
                self.assertEqual(self.call(["--operator-recovery"]),2)
                read.assert_not_called()

    def test_invalid_approval_schema(self):
        for raw in (b"{}",b"[]",b'{"approval_id":"a","approval_id":"b"}',
                    b'{"approval_id":"a","backup_sha256":"b","approved_at_s":1,"action":"c","extra":0}'):
            with self.subTest(raw=raw),self.assertRaises(ValueError):
                adapter._approval(raw)

    def test_valid_approval_shape(self):
        doc=dict(approval_id="a"*32,backup_sha256="b"*64,approved_at_s=100,action=ACTION,incident_revision=2)
        self.assertEqual(adapter._approval(json.dumps(doc).encode()).action,ACTION)
        self.assertEqual(adapter._approval(json.dumps(doc).encode()).incident_revision,2)
        del doc["incident_revision"]
        with self.assertRaises(ValueError):
            adapter._approval(json.dumps(doc).encode())

    def test_bounded_credentials_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(adapter,"CREDENTIALS",Path(tmp)):
            p=Path(tmp)/"approval.json"
            p.write_bytes(b"abc")
            self.assertEqual(adapter._read_credential("approval.json",3),b"abc")
            with self.assertRaises(ValueError):
                adapter._read_credential("approval.json",2)
            (Path(tmp)/"link").symlink_to(p)
            with self.assertRaises(OSError):
                adapter._read_credential("link",3)

    def test_unit_remains_held_and_isolated(self):
        unit=(Path(adapter.__file__).parent/"deployment"/adapter.EXPECTED_UNIT).read_text()
        for line in ("RefuseManualStart=yes","User=testadmin","ProtectSystem=strict",
                "ProtectHome=tmpfs","LoadCredential=approval.json:",
                "LoadCredential=incident.sqlite3:","Restart=no",
                "InaccessiblePaths=/home/testadmin/crypto-yall-testnet-state/testnet-agent.key /proc",
                "BindReadOnlyPaths=/home/testadmin/crypto-yall-testnet-state"):
            self.assertIn(line,unit)
        active=[s for s in unit.splitlines() if s and not s.startswith("#")]
        self.assertNotIn("[Install]",active)
        self.assertFalse(any(s.startswith("OnSuccess=") for s in active))

if __name__=="__main__":
    unittest.main()
