"""Offline checks; no host secrets, actual approval, monitoring or network."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, Mock
from testnet_paper_review import watchdog_v2_credential_review as adapter
from testnet_paper_review import watchdog_v2_commissioning_review as approval

URL="https://hc-ping.com/11111111-1111-1111-1111-111111111111"
DIGEST=hashlib.sha256(b"https://hc-ping.com/22222222-2222-2222-2222-222222222222").hexdigest()

class CredentialReviewTests(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.object(adapter,"CREDENTIALS",self.root))
        stack.enter_context(patch("socket.socket",side_effect=AssertionError("network forbidden")))
        self.expected=dict(reviewed_commit="a"*40,manifest_sha256="b"*64,
                           legacy_backup_sha256="c"*64)
        self.record=dict(self.expected,scope=approval.SCOPE,
                         legacy_destination_sha256=DIGEST,
                         v2_destination_sha256=hashlib.sha256(URL.encode()).hexdigest(),
                         operator_reference="fixture",issued_at=900,expires_at=1200,
                         evidence={k:"fixture-"+k for k in approval.REQUIRED_EVIDENCE},
                         authority={k:False for k in approval.FORBIDDEN_AUTHORITY})
        self.write("deployment.json",json.dumps(self.expected))
        self.write("approval.json",json.dumps(self.record))
        self.write("v2-url",URL+"\n")
        self.write("legacy-digest",DIGEST+"\n")

    def write(self,name,value):
        path=self.root/name
        if path.exists():
            path.chmod(0o600)
        path.write_text(value,encoding="ascii")
        path.chmod(0o400)

    def fixture_context(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(adapter,"REVIEW_HOLD",False))
        stack.enter_context(patch.object(adapter,"_review_context"))
        stack.enter_context(patch.object(adapter.manifest,"measure_installed_manifest",return_value=self.expected["manifest_sha256"]))
        stack.enter_context(patch.object(adapter.time,"time",return_value=1000))

    def test_default_hold_blocks_credential_read(self):
        with patch.object(adapter,"_read") as read:
            with self.assertRaises(adapter.CredentialHold):
                adapter._candidate_review()
            read.assert_not_called()

    def test_cli_always_inert(self):
        with patch.object(adapter,"REVIEW_HOLD",False),patch.object(adapter,"_candidate_review") as run:
            self.assertEqual(adapter.main(),2)
            run.assert_not_called()

    def test_valid_fixture_remains_unauthenticated_and_unauthorized(self):
        self.fixture_context()
        result=adapter._candidate_review()
        self.assertTrue(result.structurally_valid)
        self.assertTrue(result.legacy_incident_unresolved)
        for field in ("authenticated","may_monitor","may_send_heartbeat","may_trade","may_close"):
            self.assertIs(getattr(result,field),False)

    def test_duplicate_json_and_mismatched_deployment_rejected(self):
        self.fixture_context()
        self.write("deployment.json",'{"reviewed_commit":"a","reviewed_commit":"b"}')
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()
        self.write("deployment.json",json.dumps(dict(self.expected,reviewed_commit="f"*40)))
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()

    def test_measured_manifest_mismatch_blocks_approval(self):
        self.fixture_context()
        with patch.object(adapter.manifest,"measure_installed_manifest",return_value="f"*64),patch.object(adapter.approval,"validate_record") as validate:
            with self.assertRaises(adapter.CredentialHold):
                adapter._candidate_review()
            validate.assert_not_called()

    def test_unsafe_credential_files_rejected(self):
        self.fixture_context()
        path=self.root/"v2-url"
        path.chmod(0o644)
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()
        path.unlink()
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()
        path.symlink_to(self.root/"legacy-digest")
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()
        path.unlink()
        self.write("v2-url","a"*257)
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()

    def test_legacy_destination_and_expired_approval_rejected(self):
        self.fixture_context()
        self.write("legacy-digest",hashlib.sha256(URL.encode()).hexdigest())
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()
        self.write("legacy-digest",DIGEST)
        self.write("approval.json",json.dumps(dict(self.record,expires_at=1000)))
        with self.assertRaises(adapter.CredentialHold):
            adapter._candidate_review()

    def test_context_requires_nonroot_readonly_mount_and_hidden_secrets(self):
        with ExitStack() as stack:
            uid=stack.enter_context(patch.object(adapter.os,"getuid",return_value=1000))
            stack.enter_context(patch.dict(adapter.os.environ,{"CREDENTIALS_DIRECTORY":str(self.root)}))
            mount=stack.enter_context(patch.object(adapter.os,"statvfs",return_value=Mock(f_flag=adapter.os.ST_RDONLY)))
            access=stack.enter_context(patch.object(adapter.os,"access",return_value=False))
            adapter._review_context()
            for flags in (0,):
                mount.return_value=Mock(f_flag=flags)
                with self.assertRaises(adapter.CredentialHold):
                    adapter._review_context()
            mount.return_value=Mock(f_flag=adapter.os.ST_RDONLY)
            access.return_value=True
            with self.assertRaises(adapter.CredentialHold):
                adapter._review_context()
            access.return_value=False
            uid.return_value=0
            with self.assertRaises(adapter.CredentialHold):
                adapter._review_context()

if __name__=="__main__":
    unittest.main()
