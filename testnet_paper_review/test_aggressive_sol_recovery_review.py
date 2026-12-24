"""Offline audit/acknowledgement regression, all orders and alerts mocked."""
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import nullcontext
from types import SimpleNamespace
import copy
import unittest
from testnet_paper_review import aggressive_sol_recovery_review as r
from testnet_paper_review import aggressive_sol_lifecycle_review as l
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_signed_transport_review as t
from testnet_paper_review import aggressive_sol_close_evidence_review as c
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review.test_aggressive_sol_execution_review import signal,wire
from testnet_paper_review import test_aggressive_sol_triggered_exit_review as fixtures

class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.TriggeredExitTests();self.f.setUp()
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.path=root/l.STATE_NAME
        self.mp=root/m.MONITOR.name;self.mp.mkdir(mode=0o700)
        tp=root/t.STATE_NAME;tp.mkdir(mode=0o700)
        self.transport=t.TransportLedger(tp,initialize=True);self.addCleanup(self.transport.__exit__,None,None,None)
        self.j=l.ReviewJournal(self.path,create=True);self.addCleanup(self.j.__exit__,None,None,None)
        now=self.f.f.now;head=m._head(self.j)
        self.j.claim_entry_review(signal=signal(now),observed_at=now,now=now,plan=self.f.f.p,
            action=self.f.f.action,flat_check=lambda:True)
        receipt=m.MonitorReceipt("FLAT_VERIFIED",None,now,head,"IDLE")
        t._send_claimed(self.j,self.transport,receipt,wallet_loader=lambda:SimpleNamespace(address=trial.AGENT_ADDRESS),
            sign=lambda *a:{},post=lambda *a:self.f.f.ack,clock=lambda:now,wire=wire,budget=nullcontext)
        self.ledger=m.MonitorLedger(self.mp,initialize=True);self.addCleanup(self.ledger.__exit__,None,None,None)
        self.now=self.f.end//1000
        self.cycle(r.REASON,now=self.now,delivery="FAILURE_REPORTED")
        ev=self.f.evidence();e=ev|{"timed_history":copy.deepcopy(ev["fills"]),"recent_history":copy.deepcopy(ev["fills"])}
        proof=c.reconcile_protective(self.j.attempt,self.j.response,**ev)
        self.j.reconcile_terminal_live_review(clock=lambda:self.now,collect=lambda *a,**kw:(proof,e))
        self.now+=1;self.cycle("FLAT_VERIFIED",now=self.now,delivery="FAILURE_REPORTED")
        self.assignment={"scope":"AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1","monitor_only":True,
            "journal_identity":m._identity(self.path,directory=True),"monitor_identity":m._identity(self.mp,directory=True),
            "database_identity":m._identity(self.mp/"monitor.sqlite3",directory=False)}

    def cycle(self,outcome,*,now,delivery):
        self.ledger.begin(now);receipt=self.ledger.finish(m.Observation(outcome,m._head(self.j),self.j.state),now)
        self.ledger.delivered(receipt,delivery,now)

    def candidate(self,now=None):
        return r.candidate(self.j,self.ledger,self.transport,now=self.now if now is None else now,wire_factory=wire)

    def acknowledge(self,digest=None):
        return r.acknowledge(self.j,self.ledger,self.transport,now=self.now,
            approved_digest=trial._digest(self.candidate()) if digest is None else digest,wire_factory=wire)

    def gate(self,assignment=None):
        return t.read_monitor_gate(self.j,now=self.now,path=self.mp,assignment=self.assignment if assignment is None else assignment)

    def test_exact_recovery_preserves_fault_and_requires_root_binding_and_new_success(self):
        before=r._faults(self.ledger.db);history=copy.deepcopy(self.j._events)
        with self.assertRaises(t.TransportHold):self.gate()
        receipt=self.acknowledge();assignment=self.assignment|{"recovery_sha256":receipt}
        self.assertEqual(r._faults(self.ledger.db),before);self.assertEqual(self.j._events,history)
        self.assertEqual(self.ledger.view()[1],None)
        with self.assertRaises(t.TransportHold):self.gate(assignment)
        self.now+=1;self.cycle("FLAT_VERIFIED",now=self.now,delivery="SUCCESS_REPORTED")
        self.assertEqual(self.gate(assignment).outcome,"FLAT_VERIFIED")
        for a in (self.assignment,self.assignment|{"recovery_sha256":"a"*64}):
            with self.assertRaises(t.TransportHold):self.gate(a)
        with self.assertRaises(r.RecoveryHold):self.acknowledge(receipt)

    def test_new_fault_is_never_covered_by_prior_ack(self):
        digest=self.acknowledge();self.now+=1
        self.cycle("READ_FAILED",now=self.now,delivery="FAILURE_REPORTED")
        self.assertEqual(len(r._faults(self.ledger.db)),2)
        with self.assertRaises(t.TransportHold):self.gate(self.assignment|{"recovery_sha256":digest})

    def test_wrong_approval_does_not_change_anything(self):
        before=self.ledger.view();faults=r._faults(self.ledger.db)
        with self.assertRaises(r.RecoveryHold):self.acknowledge("a"*64)
        self.assertEqual(self.ledger.view(),before);self.assertEqual(r._faults(self.ledger.db),faults)
        self.assertFalse(r._has_recovery(self.ledger.db))

    def test_stale_or_pending_monitor_holds(self):
        with self.assertRaises(r.RecoveryHold):self.candidate(self.now+46)
        self.ledger.begin(self.now)
        with self.assertRaises(r.RecoveryHold):self.candidate()

    def test_transport_must_match_exact_settled_wire_and_ack(self):
        row=self.transport.db.execute("SELECT wire,response FROM attempts").fetchone()
        for sql,args in [("UPDATE attempts SET acknowledged=0",()),("UPDATE attempts SET wire=?",("a"*64,)),("UPDATE attempts SET response=?",(b"{}",))]:
            self.transport.db.execute(sql,args)
            with self.assertRaises(r.RecoveryHold):self.candidate()
            self.transport.db.execute("UPDATE attempts SET acknowledged=1,wire=?,response=?",row)

    def test_earlier_fault_or_unrelated_reason_cannot_be_acknowledged(self):
        self.ledger.db.execute("UPDATE faults SET when_s=?",(self.now-500,))
        with self.assertRaises(r.RecoveryHold):self.candidate()
        self.ledger.db.execute("UPDATE faults SET when_s=?,reason='READ_FAILED'",(self.now-1,))
        with self.assertRaises(r.RecoveryHold):self.candidate()

    def test_tampered_receipt_never_passes_gate(self):
        digest=self.acknowledge();self.now+=1;self.cycle("FLAT_VERIFIED",now=self.now,delivery="SUCCESS_REPORTED")
        self.ledger.db.execute("UPDATE operator_recovery SET body='{}'")
        with self.assertRaises(t.TransportHold):self.gate(self.assignment|{"recovery_sha256":digest})

if __name__=="__main__":unittest.main()
