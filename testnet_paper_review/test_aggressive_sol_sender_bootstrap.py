"""Offline release/receipt/credential boundary tests. No network or private key."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import hashlib
import json
import os
import unittest
from unittest.mock import patch

from testnet_paper_review.deployment import aggressive_sol_sender_bootstrap as b
from testnet_paper_review import test_aggressive_sol_execution_review as fixtures
from testnet_paper_review import aggressive_sol_signed_transport_review as signed


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.now=fixtures.fixture.LifecycleTests();self.now.setUp();self.now=self.now.now
        self.buy=fixtures.signal(self.now);self.flat=fixtures.signal(self.now,0,0)
        self.a={"scope":b.SCOPE,"manifest":"a"*64,"commit":"b"*40,"model_uid":os.getuid(),
                "signal_identity":[1,2],"journal_identity":[1,3],
                "transport_identity":[1,4],"transport_db_identity":[1,5],
                "monitor_assignment_sha256":"c"*64,"handoff_sha256":"d"*64,"nonce_floor":100}

    def test_exact_assignment_and_approval(self):
        raw=json.dumps(self.a).encode("ascii")
        self.assertEqual(b.parse_release(raw,manifest="a"*64,model_uid=os.getuid(),
                                        signal_identity=[1,2]),self.a)
        b.validate_approval(raw,hashlib.sha256(raw).hexdigest().encode("ascii"))
        for bad in (b"",b"0"*64,hashlib.sha256(raw+b" ").hexdigest().encode()):
            with self.assertRaises(b.ReleaseHold):b.validate_approval(raw,bad)
        for k,v in (("scope","MAINNET"),("model_uid",-1),("signal_identity",[1,6]),
                    ("transport_db_identity",None),("monitor_assignment_sha256","x"),("handoff_sha256","x"),("nonce_floor",-1),("nonce_floor",True)):
            with self.assertRaises(b.ReleaseHold):
                b.parse_release(json.dumps(self.a|{k:v}).encode(),manifest="a"*64,
                                model_uid=os.getuid(),signal_identity=[1,2])

    def test_atomic_fresh_model_handoff_and_stale_receipt_rejected(self):
        with TemporaryDirectory() as tmp,patch.object(b.pwd,"getpwnam",return_value=SimpleNamespace(pw_gid=os.getgid())):
            p=Path(tmp);p.chmod(0o750);s=p.stat()
            a=self.a|{"signal_identity":[s.st_dev,s.st_ino]}
            b.write_signal(a,self.buy,self.now,path=p)
            signal,observed=b.read_signal(a,path=p,clock=lambda:self.now)
            self.assertEqual((signal,observed),(self.buy,self.now))
            with self.assertRaises(b.SignalUnavailable):
                b.read_signal(a,path=p,clock=lambda:self.now+16)
            b.write_signal(a,self.flat,self.now,path=p)
            self.assertEqual(b.read_signal(a,path=p,clock=lambda:self.now)[0],self.flat)
            self.assertEqual(set(x.name for x in p.iterdir()),{b.SIGNAL_NAME})

    def test_wrong_receipt_manifest_mode_or_model_identity_never_admits(self):
        with TemporaryDirectory() as tmp,patch.object(b.pwd,"getpwnam",return_value=SimpleNamespace(pw_gid=os.getgid())):
            p=Path(tmp);p.chmod(0o750);s=p.stat()
            a=self.a|{"signal_identity":[s.st_dev,s.st_ino]}
            b.write_signal(a,self.buy,self.now,path=p)
            for changed in (a|{"manifest":"d"*64},a|{"signal_identity":[1,2]},a|{"model_uid":os.getuid()+1}):
                with self.assertRaises(b.SignalUnavailable):b.read_signal(changed,path=p,clock=lambda:self.now)
            (p/b.SIGNAL_NAME).chmod(0o644)
            with self.assertRaises(b.SignalUnavailable):b.read_signal(a,path=p,clock=lambda:self.now)
            (p/b.SIGNAL_NAME).unlink()
            (p/b.SIGNAL_NAME).symlink_to("/dev/null")
            with self.assertRaises(b.SignalUnavailable):b.read_signal(a,path=p,clock=lambda:self.now)

    def test_service_mount_required_before_any_key_or_dispatch(self):
        with patch.object(b,"_verify_release",side_effect=b.ReleaseHold),patch.object(signed,"load_service_agent") as key,patch.object(signed,"_send_claimed") as send:
            with self.assertRaises(b.ReleaseHold):b.run_sender()
            key.assert_not_called();send.assert_not_called()
        with patch.dict(os.environ,{"CREDENTIALS_DIRECTORY":"/run/credentials/wrong.service"}):
            with self.assertRaises(b.ReleaseHold):b._credential(b.SENDER_UNIT,"approval")

    def test_unit_isolation_and_existing_holds(self):
        p=Path(b.__file__).parent
        model=(p/b.MODEL_UNIT).read_text();sender=(p/b.SENDER_UNIT).read_text()
        self.assertIn("User=crypto-yall-model",model)
        self.assertNotIn("testnet-agent-key",model)
        self.assertIn("ProtectHome=tmpfs",model)
        self.assertIn("OnSuccess="+b.SENDER_UNIT,model)
        self.assertIn("ConditionPathExists=/etc/crypto-yall/aggressive-execution-sender/approval",sender)
        self.assertIn("LoadCredential=testnet-agent-key:",sender)
        self.assertIn("ProtectHome=tmpfs",sender)
        self.assertIn("BindReadOnlyPaths=/var/lib/crypto-yall-aggressive-execution-monitor",sender)
        self.assertTrue(signed.REVIEW_HOLD)


    def test_prior_nonce_floor_rejects_before_claim(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)/signed.STATE_NAME;root.mkdir(mode=0o700)
            with signed.TransportLedger(root,initialize=True,nonce_floor=100) as ledger:
                for n in (99,100):
                    c=signed.WireClaim("a"*64,"ENTRY","b"*64,"c"*64,n,n+10)
                    with self.assertRaises(signed.TransportHold):ledger.claim(c)
                self.assertEqual(ledger.db.execute("SELECT COUNT(*) FROM attempts").fetchone(),(0,))
                ledger.claim(signed.WireClaim("a"*64,"ENTRY","b"*64,"c"*64,101,110))
                self.assertEqual(ledger.db.execute("SELECT nonce FROM attempts").fetchone(),(101,))

    def test_all_daily_units_must_be_masked(self):
        with patch.object(b.Path,"is_symlink",return_value=True),patch.object(b.os,"readlink",return_value="/dev/null") as link:
            b.validate_exclusive_fence()
            self.assertEqual(link.call_count,6)
            link.return_value="/not-a-mask"
            with self.assertRaises(b.ReleaseHold):b.validate_exclusive_fence()

if __name__=="__main__":unittest.main()
