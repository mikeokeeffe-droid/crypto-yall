"""Offline genuine first-start preparation and authenticated publication fixtures."""
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_genesis_review as genesis
from testnet_paper_review import watchdog_v2_checkpoint_store_review as store
from testnet_paper_review import watchdog_v2_host_context_review as host
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary


class GenesisTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.legacy=self.root/"legacy"
        self.trust=self.root/"trust"
        self.anchor=self.root/"anchor"
        self.v2=self.root/"v2"
        for path in (self.legacy,self.trust,self.anchor,self.v2):
            path.mkdir(mode=0o700)
        self.old=self.legacy/boundary.LEDGER
        with sqlite3.connect(self.old) as db:
            db.execute("CREATE TABLE watchdog(id INTEGER PRIMARY KEY,pending INTEGER,incident TEXT)")
            db.execute("INSERT INTO watchdog VALUES(1,0,'READ_FAILED')")
        self.old.chmod(0o600)
        self.before=self.old.read_bytes()
        self.uid=os.getuid()
        self.gid=os.getgid()
        self.manifest="a"*64
        self.commit="b"*40
        self.policy=None
        self.verify=Mock()
        self.backup=Mock(side_effect=lambda:genesis._legacy_backup_bytes(self.legacy,owner=self.uid))
        p=patch("socket.socket",side_effect=AssertionError("real network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def staged(self):
        return genesis._stage(trust_dir=self.trust,anchor_dir=self.anchor,v2_dir=self.v2,
            admin_uid=self.uid,v2_uid=self.uid,reviewed_commit=self.commit,
            manifest_sha256=self.manifest,backup_once=self.backup)

    def approved(self):
        record=self.staged()
        binding_id=json.loads((self.anchor/genesis.STAGED).read_text())["binding_id"]
        self.policy={k:"fixture" for k in host.POLICY_FIELDS}
        self.policy.update(binding_id=binding_id,reviewed_commit=self.commit,
            manifest_sha256=self.manifest,legacy_backup_sha256=record["legacy_backup_sha256"])
        path=self.trust/host.POLICY
        raw=host._canonical(self.policy)
        path.write_bytes(raw)
        path.chmod(0o600)
        self.scope=host._VerifiedScope(host._digest(raw),"c"*64,binding_id,9999)
        self.verify.return_value=self.scope

    def publish(self):
        return genesis._publish(trust_dir=self.trust,anchor_dir=self.anchor,v2_dir=self.v2,
            admin_uid=self.uid,v2_uid=self.uid,v2_gid=self.gid,verify_bundle=self.verify)

    def test_backup_copies_unresolved_incident_without_modifying_original(self):
        raw=self.backup()
        dest=self.root/"copy.sqlite3"
        dest.write_bytes(raw)
        with sqlite3.connect(dest.as_uri()+"?mode=ro",uri=True) as db:
            self.assertEqual(db.execute("SELECT * FROM watchdog").fetchall(),[(1,0,"READ_FAILED")])
        self.assertEqual(self.old.read_bytes(),self.before)

    def test_initial_stage_has_no_v2_ledger_or_checkpoint(self):
        record=self.staged()
        self.assertEqual(record["scope"],"TESTNET_MONITORING_ONLY")
        self.assertEqual(list(self.v2.iterdir()),[])
        self.assertFalse((self.anchor/store.STATE).exists())
        self.assertEqual(set(os.listdir(self.anchor)),{genesis.STARTED,genesis.STAGED})
        self.assertEqual(hashlib.sha256((self.trust/host.LEGACY_BACKUP).read_bytes()).hexdigest(),record["legacy_backup_sha256"])
        self.assertEqual(self.old.read_bytes(),self.before)

    def test_publish_requires_signed_scope_and_creates_exact_initial_anchor(self):
        self.approved()
        checkpoint=self.publish()
        self.assertEqual((checkpoint.sequence,checkpoint.phase),(0,"READY"))
        self.assertEqual(self.verify.call_count,2)
        data,identity=boundary._snapshot(self.v2,owner=self.uid)
        self.assertEqual(data,(self.trust/genesis.STAGED_LEDGER).read_bytes())
        self.assertEqual(hashlib.sha256(data).hexdigest(),checkpoint.ledger_sha256)
        fd=os.open(self.anchor,os.O_RDONLY|os.O_DIRECTORY)
        try:
            with store._lock_directory(fd,self.uid) as locked:
                store._require_genesis(fd,self.uid,locked.load())
                self.assertEqual(locked.load(),checkpoint)
        finally:
            os.close(fd)
        self.assertEqual(self.old.read_bytes(),self.before)
        with sqlite3.connect((self.v2/boundary.LEDGER).as_uri()+"?mode=ro",uri=True) as db:
            self.assertEqual(db.execute("SELECT * FROM watchdog").fetchall(),[(1,0,None)])
            self.assertEqual(db.execute("SELECT * FROM watchdog_events").fetchall(),[(1,"INITIALIZED")])

    def test_missing_approval_does_not_publish(self):
        self.staged()
        self.verify.side_effect=host.ContextHold("fixture missing approval")
        with self.assertRaises(genesis.GenesisHold):
            self.publish()
        self.assertEqual(list(self.v2.iterdir()),[])
        self.assertFalse((self.anchor/store.STATE).exists())

    def test_mismatched_policy_digest_rejected(self):
        self.approved()
        self.verify.return_value=replace(self.scope,policy_sha256="d"*64)
        with self.assertRaises(genesis.GenesisHold):
            self.publish()
        self.assertEqual(list(self.v2.iterdir()),[])

    def test_existing_v2_file_never_overwritten(self):
        marker=self.v2/boundary.LEDGER
        marker.write_bytes(b"existing fixture")
        with self.assertRaises(genesis.GenesisHold):
            self.staged()
        self.backup.assert_not_called()
        self.assertEqual(marker.read_bytes(),b"existing fixture")

    def test_partial_stage_never_retried(self):
        self.backup.side_effect=TimeoutError("fixture")
        for _ in range(2):
            with self.assertRaises(genesis.GenesisHold):
                self.staged()
        self.backup.assert_called_once()
        self.assertTrue((self.anchor/genesis.STARTED).exists())

    def test_existing_stage_never_replaced(self):
        self.staged()
        original=(self.trust/host.LEGACY_BACKUP).read_bytes()
        with self.assertRaises(genesis.GenesisHold):
            self.staged()
        self.backup.assert_called_once()
        self.assertEqual((self.trust/host.LEGACY_BACKUP).read_bytes(),original)

    def test_tampered_staged_ledger_denied(self):
        self.approved()
        (self.trust/genesis.STAGED_LEDGER).write_bytes(b"altered")
        with self.assertRaises(genesis.GenesisHold):
            self.publish()
        self.verify.assert_not_called()
        self.assertEqual(list(self.v2.iterdir()),[])

    def test_approval_change_latches_partial_publish_no_checkpoint(self):
        self.approved()
        self.verify.side_effect=[self.scope,replace(self.scope,signed_approval_sha256="e"*64)]
        with self.assertRaises(genesis.GenesisHold):
            self.publish()
        self.assertTrue((self.anchor/genesis.INSTALLING).exists())
        self.assertFalse((self.anchor/store.STATE).exists())
        with self.assertRaises(genesis.GenesisHold):
            self.publish()
        self.assertEqual(self.verify.call_count,2)

    def test_runtime_requires_last_marker(self):
        self.approved()
        state=self.publish()
        (self.anchor/store.GENESIS_COMPLETE).unlink()  # disposable fixture only
        fd=os.open(self.anchor,os.O_RDONLY|os.O_DIRECTORY)
        try:
            with self.assertRaises(store.StoreHold):
                store._require_genesis(fd,self.uid,state)
        finally:
            os.close(fd)

    def test_second_publish_denied_without_mutation(self):
        self.approved()
        self.publish()
        before=(self.anchor/store.STATE).read_bytes()
        with self.assertRaises(genesis.GenesisHold):
            self.publish()
        self.assertEqual((self.anchor/store.STATE).read_bytes(),before)
        self.assertEqual(self.verify.call_count,2)

    def test_backup_rejects_unlatched_original(self):
        with sqlite3.connect(self.old) as db:
            db.execute("UPDATE watchdog SET incident=NULL")
        with self.assertRaises(genesis.GenesisHold):
            self.backup()

    def test_fixed_snapshot_argv_no_network_and_never_legacy_service(self):
        from testnet_paper_review import watchdog_v2_service_launcher_review as svc
        unit=svc.PREFIX+"legacy-snapshot-"+"a"*24+".service"
        argv=genesis._backup_argv(unit)
        for prop in ("User=testadmin","BindReadOnlyPaths="+str(genesis.LEGACY),
                     "PrivateNetwork=yes","IPAddressDeny=any","RestrictAddressFamilies=AF_UNIX"):
            self.assertIn(prop,argv)
        with self.assertRaises(svc.ServiceHold):
            genesis._backup_argv("testnet-readonly-watchdog.service")

    def test_snapshot_capture_real_local_process(self):
        data=self.backup()
        child=subprocess.Popen((sys.executable,"-I","-B","-c","import sys;sys.stdout.buffer.write(bytes.fromhex(sys.argv[1]))",data.hex()),
            stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        try:
            self.assertEqual(genesis._capture_snapshot(child),data)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            child.stdout.close()

    def test_held_entrypoints(self):
        self.assertEqual(genesis.main(),2)
        self.assertEqual(genesis._held_backup_entry(),2)
        with self.assertRaises(genesis.GenesisHold):
            genesis._held_prepare(self.commit)
        with self.assertRaises(genesis.GenesisHold):
            genesis._held_publish()


if __name__=="__main__":
    unittest.main()
