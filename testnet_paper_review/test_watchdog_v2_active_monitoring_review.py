"""Offline-only active monitoring checkpoint and real private relay review."""
from dataclasses import asdict,replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage
from testnet_paper_review import watchdog_v2_integrated_cycle_review as integrated
from testnet_paper_review import watchdog_v2_operational_supervisor_review as supervisor
from testnet_paper_review import watchdog_v2_relay_review as relay
from testnet_paper_review import watchdog_v2_authenticated_delivery_review as delivery
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger


BRACKET=CycleReceipt("BRACKET_OBSERVED",None,True)
FLAT=CycleReceipt("FLAT",None,False)


class ActiveCheckpointTests(unittest.TestCase):
    def setUp(self):
        self.before=b"before"
        self.after=b"after"
        self.initial=cp.Checkpoint("a"*64,0,"READY",hashlib.sha256(self.before).hexdigest())
        self.bid=self.initial.binding_id

    def prepare(self,state,snapshot,*,active=True):
        return cp.prepare_cycle(state,binding_id=self.bid,expected_sequence=state.sequence,
            snapshot=snapshot,allow_active=active)

    def complete(self,pending,receipt,*,active=True,snapshot=None):
        return cp.complete_cycle(pending,binding_id=self.bid,expected_sequence=pending.sequence,
            snapshot=self.after if snapshot is None else snapshot,receipt=receipt,allow_active=active)

    def test_explicit_active_path_and_repeat(self):
        first=self.prepare(self.initial,self.before)
        self.assertEqual(first.phase,"PENDING")
        watching=self.complete(first,BRACKET)
        self.assertEqual((watching.phase,watching.sequence),("WATCHING",1))
        second=self.prepare(watching,self.after)
        self.assertEqual((second.phase,second.sequence),("WATCHING_PENDING",1))
        latest=self.complete(second,BRACKET,snapshot=b"next")
        self.assertEqual((latest.phase,latest.sequence),("WATCHING",2))
        self.assertEqual(latest.ledger_sha256,hashlib.sha256(b"next").hexdigest())

    def test_legacy_flat_only_path_is_not_implicitly_enabled(self):
        first=self.prepare(self.initial,self.before,active=False)
        with self.assertRaises(cp.ContinuityHold):
            self.complete(first,BRACKET,active=False)
        watching=self.complete(first,BRACKET)
        with self.assertRaises(cp.ContinuityHold):
            self.prepare(watching,self.after,active=False)

    def test_watching_pending_has_no_flat_or_fault_success(self):
        watching=self.complete(self.prepare(self.initial,self.before),BRACKET)
        pending=self.prepare(watching,self.after)
        for receipt in (FLAT,CycleReceipt("UNVERIFIED","UNVERIFIED",True),
                replace(BRACKET,incident="READ_FAILED"),replace(BRACKET,needs_operator=False),
                replace(BRACKET,may_trade=True),replace(BRACKET,may_close=True),
                replace(BRACKET,needs_operator=1),replace(BRACKET,may_trade=0)):
            with self.subTest(receipt=receipt),self.assertRaises(cp.ContinuityHold):
                self.complete(pending,receipt)
        with self.assertRaises(cp.ContinuityHold):
            self.complete(pending,BRACKET,active=False)
        with self.assertRaises(cp.ContinuityHold):
            self.prepare(pending,self.after)

    def test_stale_snapshot_or_impossible_initial_active_phase_rejected(self):
        watching=self.complete(self.prepare(self.initial,self.before),BRACKET)
        with self.assertRaises(cp.ContinuityHold):self.prepare(watching,b"wrong")
        with self.assertRaises(cp.ContinuityHold):
            self.prepare(replace(self.initial,phase="WATCHING"),self.before)

    def test_initial_clean_flat_still_works_in_candidate(self):
        ready=self.complete(self.prepare(self.initial,self.before),FLAT)
        self.assertEqual((ready.phase,ready.sequence),("READY",1))


PREFIX="""
import sys,socket,ssl
socket.socket=lambda *a,**k:(_ for _ in ()).throw(AssertionError('network forbidden'))
from testnet_paper_review.test_watchdog_v2_protection_status_review import *
case,records=fixture()
mode=sys.argv[2]
if mode=='missing':
    case['frontend_open_orders'].pop()
    case['open_orders'].pop()
elif mode=='cancelled':
    records[103]['order']['status']='reduceOnlyCanceled'
elif mode in ('flat','reset_flat'):
    case['positions']=[]
    case['open_orders']=[]
    case['frontend_open_orders']=[]
i,o=sys.stdin.buffer,sys.stdout.buffer
"""
OBSERVER="""
def execute(c,i,o):
    reader=broker._BrokerReader(c,exchange=lambda q:broker._pipe_exchange(i,o,q))
    root=Path(sys.argv[1])
    def inspect():
        got=observe(case,reader,root,owns=mode!='reset_flat')
        # Mirror the held fixed observer's refusal of consumed-flat evidence.
        if got.stage=='ENTRY_CONSUMED_BUT_FLAT':
            raise broker.BrokerHold('closure still requires review')
        return got
    result=run_cycle(root,inspect=inspect,clock=lambda:0)
    if reader.failed or reader.index!=len(broker.KINDS):
        raise RuntimeError('incomplete read')
    return boundary._encode(result)
relay._observer_protocol(i,o,execute)
"""
BROKER="""
relay._broker_protocol(i,o,lambda c:broker._BrokerSession(c,fetch=lambda kind,d:account_read(case,kind),
    status_fetch=lambda oid,d:records[oid]))
"""


class ActiveRelayTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.ledger=self.root/"ledger"
        self.anchor=self.root/"anchor"
        for path in (self.ledger,self.anchor):path.mkdir(mode=0o700)
        with WatchdogLedger(self.ledger,initialize=True):pass
        self.db=self.ledger/"watchdog-incidents.sqlite3"
        self.initial=cp.Checkpoint("a"*64,0,"READY",hashlib.sha256(self.db.read_bytes()).hexdigest())
        (self.anchor/storage.STATE).write_text(json.dumps(asdict(self.initial)))
        (self.anchor/storage.STATE).chmod(0o600)
        (self.anchor/storage.LOCK).touch(mode=0o600)
        self.fd=os.open(self.anchor,os.O_RDONLY|os.O_DIRECTORY)
        self.addCleanup(os.close,self.fd)
        self.ctx=Mock()
        self.credential=Mock(side_effect=AssertionError("active position must not read flat credential"))
        self.delivery=Mock(side_effect=AssertionError("active position must not spawn flat delivery"))
        self.children=[]
        self.pair_count=0
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for p in self.children:relay._cleanup(p)

    def child(self,code,mode):
        prefix="import sys; sys.path.insert(0,"+repr(str(Path(__file__).resolve().parents[1]))+")\n"
        value=subprocess.Popen((sys.executable,"-I","-B","-c",prefix+PREFIX+code,str(self.ledger),mode),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        self.children.append(value)
        return value

    def pair(self,mode):
        self.pair_count+=1
        return self.child(OBSERVER,mode),self.child(BROKER,mode)

    def open(self):
        return storage._lock_directory(self.fd,os.getuid())

    def invoke(self,store,mode="protected",*,active=True,cleanup=None):
        return integrated._review_cycle(store,binding_id=self.initial.binding_id,directory=self.ledger,
            owner=os.getuid(),context=self.ctx,spawn_pair=lambda:self.pair(mode),
            read_credential=self.credential,spawn_delivery=self.delivery,allow_active=active,
            verify_pair_stopped=cleanup or (lambda:None))

    def assert_no_ping(self):
        self.credential.assert_not_called()
        self.delivery.assert_not_called()

    def test_two_real_active_cycles_across_reload_without_any_heartbeat(self):
        for seq in (1,2,3):
            with self.open() as s:
                self.assertEqual(self.invoke(s),seq)
                self.assertEqual((s.load().phase,s.load().sequence),("WATCHING",seq))
        self.assertEqual(self.pair_count,3)
        self.assert_no_ping()
        self.assertTrue(all(x.returncode==0 for x in self.children))
        with WatchdogLedger(self.ledger) as ledger:
            self.assertEqual(ledger.view(),(0,None))
            self.assertEqual(ledger.db.execute("SELECT event FROM watchdog_events ORDER BY revision").fetchall(),
                [("INITIALIZED",)]+[("BRACKET_OBSERVED",)]*3)

    def test_missing_stop_after_verified_bracket_latches_and_blocks_restart(self):
        with self.open() as s:self.assertEqual(self.invoke(s),1)
        with self.open() as s:
            with self.assertRaises(supervisor.SupervisorHold):self.invoke(s,"missing")
            self.assertEqual((s.load().phase,s.load().sequence),("WATCHING_PENDING",1))
        with self.open() as s:
            with self.assertRaises((supervisor.SupervisorHold,delivery.DeliveryHold)):self.invoke(s)
        self.assertEqual(self.pair_count,2)
        self.assert_no_ping()
        with WatchdogLedger(self.ledger) as ledger:self.assertEqual(ledger.view(),(0,"UNVERIFIED"))

    def test_cancelled_order_after_bracket_cannot_complete(self):
        with self.open() as s:self.invoke(s)
        with self.open() as s:
            with self.assertRaises(supervisor.SupervisorHold):self.invoke(s,"cancelled")
            self.assertEqual(s.load().phase,"WATCHING_PENDING")
        self.assert_no_ping()

    def test_consumed_flat_after_active_is_not_an_automatic_exit_proof(self):
        with self.open() as s:self.invoke(s)
        with self.open() as s:
            with self.assertRaises(supervisor.SupervisorHold):self.invoke(s,"flat")
            self.assertEqual(s.load().phase,"WATCHING_PENDING")
        self.assert_no_ping()

    def test_even_clean_flat_receipt_after_watching_cannot_reset_to_ready(self):
        with self.open() as s:self.invoke(s)
        with self.open() as s:
            with self.assertRaises(supervisor.SupervisorHold):self.invoke(s,"reset_flat")
            self.assertEqual(s.load().phase,"WATCHING_PENDING")
        self.assert_no_ping()

    def test_flat_only_mode_still_refuses_first_bracket(self):
        with self.open() as s:
            with self.assertRaises(supervisor.SupervisorHold):self.invoke(s,active=False)
            self.assertEqual(s.load().phase,"PENDING")
        self.assert_no_ping()

    def test_failed_worker_cleanup_does_not_commit_watching(self):
        with self.open() as s:
            with self.assertRaises(supervisor.SupervisorHold):
                self.invoke(s,cleanup=Mock(side_effect=RuntimeError("fixture")))
            self.assertEqual(s.load().phase,"PENDING")
        self.assert_no_ping()

    def test_store_rejects_active_rollback_and_flat_completion(self):
        with self.open() as s:
            self.invoke(s)
            first=s.load()
            pending=replace(first,phase="WATCHING_PENDING")
            with self.assertRaises(storage.StoreHold):
                s.advance(first,replace(first,phase="READY"))
            s.advance(first,pending)
            for wrong in (first,replace(first,phase="READY",sequence=2),
                          replace(first,phase="WATCHING",sequence=3),
                          replace(pending,phase="PENDING")):
                with self.assertRaises(storage.StoreHold):s.advance(pending,wrong)
            self.assertEqual(s.load(),pending)
        self.assert_no_ping()


if __name__=="__main__":
    unittest.main()
