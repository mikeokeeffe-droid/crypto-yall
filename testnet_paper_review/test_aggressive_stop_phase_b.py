"""Offline recovery authorization tests; no account requests or real alerts."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import closing
import sqlite3

from testnet_paper_review import test_aggressive_sol_recovery_review as fixtures
from testnet_paper_review import aggressive_sol_recovery_review as r
from testnet_paper_review import aggressive_sol_signed_transport_review as t
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review.test_aggressive_sol_execution_review import wire
from testnet_paper_review.deployment import aggressive_stop_ack_phase_b as ack
from testnet_paper_review.deployment import aggressive_stop_bind_phase_b as bind


class PhaseBTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.RecoveryTests();self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.rec=self.f.candidate()
        self.auth=dict(scope=ack.SCOPE,phase_a_commit=ack.PHASE_A,sender_sha256='a'*64,monitor_sha256='b'*64,
                       terminal_head=self.rec['terminal_head'],fault=self.rec['fault'],observed_at_s=self.rec['observed_at_s'],authorized_at_s=self.f.now)

    def ack(self,auth):
        return ack.acknowledge_exact(self.f.j,self.f.ledger,self.f.transport,auth,now=self.f.now,
                                     sender_sha='a'*64,monitor_sha='b'*64,wire_factory=wire)

    def test_exact_authorization_and_recovery_binding(self):
        before=copy.deepcopy(self.f.j._events);faults=r._faults(self.f.ledger.db)
        digest=self.ack(self.auth)
        self.assertEqual(digest,trial._digest(self.rec))
        actual=json.loads(self.f.ledger.db.execute('SELECT body FROM operator_recovery').fetchone()[0])
        bind.validate_record(actual,self.auth)
        s,m=bind.bind_assignments({'monitor_assignment_sha256':'b'*64},self.f.assignment,digest)
        self.assertEqual(json.loads(s)['monitor_assignment_sha256'],hashlib.sha256(m).hexdigest())
        self.assertEqual(r._faults(self.f.ledger.db),faults)
        self.assertEqual(self.f.j._events,before)
        with self.assertRaises(t.TransportHold):self.f.gate(json.loads(m))
        self.f.now+=1;self.f.cycle('FLAT_VERIFIED',now=self.f.now,delivery='SUCCESS_REPORTED')
        self.assertEqual(self.f.gate(json.loads(m)).outcome,'FLAT_VERIFIED')
        with self.assertRaises(r.RecoveryHold):self.ack(self.auth)

    def test_wrong_or_stale_authorization_preserves_incident(self):
        before=self.f.ledger.view()
        for key,value in [('scope','wrong'),('phase_a_commit','wrong'),('sender_sha256','c'*64),
                          ('monitor_sha256','c'*64),('terminal_head','c'*64),('fault',[2,0,r.REASON]),
                          ('observed_at_s',self.f.now-1),('authorized_at_s',self.f.now-46),('authorized_at_s',self.f.now+1)]:
            with self.subTest(key=key):
                with self.assertRaises(r.RecoveryHold):self.ack(dict(self.auth,**{key:value}))
                self.assertEqual(self.f.ledger.view(),before)
                self.assertFalse(r._has_recovery(self.f.ledger.db))

    def test_bind_rejects_different_record_or_prior_binding(self):
        for changed in [dict(self.rec,kind='wrong'),dict(self.rec,recovered_at_s=self.f.now+46),
                        dict(self.rec,observed_at_s=self.f.now-2),dict(self.rec,fault=[2,0,r.REASON])]:
            with self.assertRaises(RuntimeError):bind.validate_record(changed,self.auth)
        with self.assertRaises(RuntimeError):bind.bind_assignments({},self.f.assignment,'x')
        with self.assertRaises(RuntimeError):bind.bind_assignments({},dict(self.f.assignment,recovery_sha256='b'*64),'a'*64)

    def test_readonly_snapshot_and_verified_terminal(self):
        e=bind.read_terminal(self.f.path,self.f.path.stat().st_uid)
        self.assertEqual(e,self.f.j._events[-1])
        fault,row,record=bind.monitor_snapshot(self.f.mp/'monitor.sqlite3')
        self.assertEqual(fault,self.rec['fault'])
        self.assertEqual(row,self.f.ledger.view())
        self.assertIsNone(record)
        path=self.f.transport.root/'transport.sqlite3'
        original=path.read_bytes()
        with tempfile.TemporaryDirectory() as tmp:
            dst=Path(tmp)/'transport.sqlite3';ack.backup_transport(path,dst)
            with closing(sqlite3.connect(dst)) as conn:
                self.assertEqual(conn.execute('SELECT * FROM attempts').fetchall(),
                                 self.f.transport.db.execute('SELECT * FROM attempts').fetchall())
        self.assertEqual(path.read_bytes(),original)

if __name__=='__main__':unittest.main()
