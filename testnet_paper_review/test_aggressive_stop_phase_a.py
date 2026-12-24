"""Offline Phase A release rebinding and terminal-only mutation review."""
from contextlib import nullcontext
import copy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from testnet_paper_review.deployment import aggressive_stop_install_phase_a as install
from testnet_paper_review.deployment import aggressive_stop_reconcile_phase_a as phase
from testnet_paper_review import aggressive_sol_recovery_review as r
from testnet_paper_review import aggressive_sol_close_evidence_review as c
from testnet_paper_review import aggressive_sol_lifecycle_review as l
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_signed_transport_review as t
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review.test_aggressive_sol_execution_review import signal,wire
from testnet_paper_review import test_aggressive_sol_triggered_exit_review as fixtures

class AssignmentTests(unittest.TestCase):
    def test_only_new_manifest_and_commit_are_changed_no_implicit_approval(self):
        a={'manifest':'a'*64,'commit':'a'*40,'monitor_assignment_sha256':'b'*64,'nonce_floor':100,'journal_identity':[1,2]}
        ma={'manifest_sha256':'b'*64,'release_commit':'b'*40,'monitor_only':True,'journal_identity':[1,2],'check_sha256':'c'*64}
        sa,sm=install.new_assignments(a,ma,commit='d'*40,sender_digest='e'*64,monitor_digest='f'*64)
        self.assertEqual(json.loads(sm),ma|{'manifest_sha256':'f'*64,'release_commit':'d'*40})
        self.assertEqual(json.loads(sa),a|{'manifest':'e'*64,'commit':'d'*40,'monitor_assignment_sha256':install.digest(sm)})
        self.assertNotIn('recovery_sha256',json.loads(sm));self.assertEqual(a['commit'],'a'*40)
        for bad in (ma|{'recovery_sha256':'a'*64},):
            with self.assertRaises(RuntimeError):install.new_assignments(a,bad,commit='d'*40,sender_digest='e'*64,monitor_digest='f'*64)

class ReconcileTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TriggeredExitTests();self.f.setUp();tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name);self.j=l.ReviewJournal(root/l.STATE_NAME,create=True);self.addCleanup(self.j.__exit__,None,None,None)
        tp=root/t.STATE_NAME;tp.mkdir(mode=0o700);self.t=t.TransportLedger(tp,initialize=True);self.addCleanup(self.t.__exit__,None,None,None)
        mp=root/m.MONITOR.name;mp.mkdir(mode=0o700);self.m=m.MonitorLedger(mp,initialize=True);self.addCleanup(self.m.__exit__,None,None,None)
        now=self.f.f.now;head=m._head(self.j)
        self.j.claim_entry_review(signal=signal(now),observed_at=now,now=now,plan=self.f.f.p,action=self.f.f.action,flat_check=lambda:True)
        t._send_claimed(self.j,self.t,m.MonitorReceipt('FLAT_VERIFIED',None,now,head,'IDLE'),
            wallet_loader=lambda:SimpleNamespace(address=trial.AGENT_ADDRESS),sign=lambda *a:{},post=lambda *a:self.f.f.ack,clock=lambda:now,wire=wire,budget=nullcontext)
        self.now=self.f.end//1000
        self.m.begin(self.now);rec=self.m.finish(m.Observation(r.REASON,m._head(self.j),'WATCHING'),self.now);self.m.delivered(rec,'FAILURE_REPORTED',self.now)
        e=self.f.evidence();self.proof=c.reconcile_protective(self.j.attempt,self.j.response,**e)
        self.ev=e|{'timed_history':copy.deepcopy(e['fills']),'recent_history':copy.deepcopy(e['fills'])}

    def run_phase(self):
        return phase.reconcile(self.j,self.t,self.m.db,collect=lambda *a,**kw:(self.proof,self.ev),clock=lambda:self.now,wire_factory=wire)

    def test_record_stop_without_monitor_or_transport_change(self):
        old=self.m.view();faults=r._faults(self.m.db);tx=self.t.db.execute('SELECT * FROM attempts').fetchall()
        original=copy.deepcopy(self.j._events);self.assertEqual(self.run_phase(),self.proof)
        self.assertEqual(self.j.state,'IDLE');self.assertEqual(self.j._events[:-1],original)
        self.assertEqual(self.m.view(),old);self.assertEqual(r._faults(self.m.db),faults)
        self.assertEqual(self.t.db.execute('SELECT * FROM attempts').fetchall(),tx)
        with self.assertRaises(r.RecoveryHold):self.run_phase()

    def test_unsettled_or_unrelated_incident_never_appends(self):
        self.t.db.execute('UPDATE attempts SET acknowledged=0')
        with self.assertRaises(r.RecoveryHold):self.run_phase()
        self.t.db.execute('UPDATE attempts SET acknowledged=1');self.m.db.execute('UPDATE faults SET when_s=when_s-500')
        with self.assertRaises(r.RecoveryHold):self.run_phase()
        self.assertEqual(len(self.j._events),3);self.assertEqual(self.j.state,'WATCHING')

if __name__=='__main__':unittest.main()
