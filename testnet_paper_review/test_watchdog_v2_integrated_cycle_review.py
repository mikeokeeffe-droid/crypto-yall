"""Offline two-process integration with real ledger/anchor and fake public data."""
from dataclasses import asdict, replace
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_authenticated_delivery_review as d
from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage
from testnet_paper_review import watchdog_v2_host_context_review as host
from testnet_paper_review import watchdog_v2_integrated_cycle_review as integrated
from testnet_paper_review import watchdog_v2_relay_review as relay
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review import watchdog_v2_operational_supervisor_review as supervisor
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger

URL = "https://hc-ping.com/11111111-2222-3333-4444-555555555555"
LEGACY = "https://hc-ping.com/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
PREFIX = """
import sys, socket, ssl
socket.socket = lambda *a, **k: (_ for _ in ()).throw(AssertionError('network forbidden'))
from testnet_paper_review import watchdog_v2_relay_review as relay
from testnet_paper_review import watchdog_v2_read_broker_review as broker
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
from contextlib import nullcontext
from types import SimpleNamespace
from pathlib import Path
i,o=sys.stdin.buffer,sys.stdout.buffer
"""
OBSERVER = """
def observe(c,i,o):
    reader=broker._BrokerReader(c,exchange=lambda q:broker._pipe_exchange(i,o,q))
    journal=lambda *a,**k:nullcontext(SimpleNamespace(view=lambda:{'frozen':False,'claim':None}))
    rescue=lambda *a,**k:nullcontext(SimpleNamespace(view=lambda:None))
    result=run_cycle(Path(sys.argv[1]), inspect=lambda:inspect_one_shot_exposure(
        reader=reader,journal_factory=journal, emergency_factory=rescue,
        clock=lambda:0,evidence_root=Path(sys.argv[2])),clock=lambda:0)
    if reader.index!=6 or reader.failed:
        raise RuntimeError('incomplete')
    return boundary._encode(result)
relay._observer_protocol(i,o,observe)
"""
BROKER = """
def fetch(kind,deadline):
    return {'assetPositions':[],'marginSummary':{'accountValue':'1'}} if kind=='clearinghouseState' else []
relay._broker_protocol(i,o,lambda c:broker._BrokerSession(c,fetch=fetch))
"""


def digest(value):
    return hashlib.sha256(value.encode("ascii")).hexdigest()


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ledger = self.root / "ledger"
        self.anchor = self.root / "anchor"
        self.evidence = self.root / "evidence"
        for item in (self.ledger, self.anchor, self.evidence):
            item.mkdir(mode=0o700)
        with WatchdogLedger(self.ledger, initialize=True):
            pass
        self.initial = cp.Checkpoint("a"*64, 0, "READY", hashlib.sha256(
            (self.ledger / "watchdog-incidents.sqlite3").read_bytes()).hexdigest())
        (self.anchor / storage.STATE).write_text(json.dumps(asdict(self.initial)))
        (self.anchor / storage.STATE).chmod(0o600)
        (self.anchor / storage.LOCK).touch(mode=0o600)
        self.fd = os.open(self.anchor, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, self.fd)
        self.policy = {k: "fixture" for k in host.POLICY_FIELDS}
        self.policy.update(binding_id=self.initial.binding_id, legacy_destination_sha256=digest(LEGACY),
                           v2_destination_sha256=digest(URL))
        self.raw = host._canonical(self.policy)
        self.scope = host._VerifiedScope(host._digest(self.raw), "b"*64, self.initial.binding_id, 200)
        self.context = host._InvocationContext(check=lambda now:self.scope, wall=lambda:100,monotonic=lambda:0)
        self.send = Mock()
        self.credential = Mock(side_effect=lambda scope:d._credential(self.raw, URL.encode(), scope))
        self.legacy = self.root / "legacy.sqlite3"
        self.legacy.write_bytes(b"READ_FAILED fixture")
        self.children = []
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for child in self.children:
            relay._cleanup(child)

    def child(self, code):
        source = "import sys; sys.path.insert(0," + repr(str(Path(__file__).resolve().parents[1])) + ")\n" + PREFIX + code
        child = subprocess.Popen((sys.executable,"-I","-B","-c",source,str(self.ledger),str(self.evidence)),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        self.children.append(child)
        return child

    def pair(self, observer=OBSERVER, reader=BROKER):
        return self.child(observer),self.child(reader)

    def delivery_child(self):
        self.send()
        return self.child("""
from testnet_paper_review import watchdog_v2_authenticated_delivery_review as d
def send(url,legacy):
    assert url=="https://hc-ping.com/11111111-2222-3333-4444-555555555555"
    assert legacy==__import__('hashlib').sha256(b'https://hc-ping.com/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee').hexdigest()
d._delivery_protocol(i,o,send)
""")

    def run_cycle(self, store, observer=OBSERVER, reader=BROKER):
        return integrated._review_cycle(store,binding_id=self.initial.binding_id,directory=self.ledger,
            owner=os.getuid(),context=self.context,spawn_pair=lambda:self.pair(observer,reader),
            read_credential=self.credential,spawn_delivery=self.delivery_child)

    def opened(self):
        return storage._lock_directory(self.fd,os.getuid())

    def test_end_to_end_two_children_flat_and_durable_ready(self):
        with self.opened() as store:
            def check():
                self.assertEqual((store.load().phase,store.load().sequence),("READY",1))
            self.send.side_effect=check
            self.assertEqual(self.run_cycle(store),1)
        self.send.assert_called_once()
        self.assertEqual(self.legacy.read_bytes(),b"READ_FAILED fixture")
        self.assertTrue(all(c.returncode==0 for c in self.children))

    def test_unit_cleanup_failure_prevents_ready_and_delivery(self):
        with self.opened() as store:
            with self.assertRaises(supervisor.SupervisorHold):
                integrated._review_cycle(store,binding_id=self.initial.binding_id,directory=self.ledger,
                    owner=os.getuid(),context=self.context,spawn_pair=self.pair,
                    read_credential=self.credential,spawn_delivery=self.delivery_child,
                    verify_pair_stopped=Mock(side_effect=RuntimeError("fixture cleanup failure")))
            self.assertEqual(store.load().phase,"PENDING")
        self.send.assert_not_called()

    def test_failed_broker_preserves_pending_and_no_delivery(self):
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store,reader="raise SystemExit(2)")
            self.assertEqual(store.load().phase,"PENDING")
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store)
        self.send.assert_not_called()
        self.assertEqual(len(self.children),2)

    def test_trailing_observer_frame_rejected(self):
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store,observer=OBSERVER+"\no.write(b'extra\\n');o.flush()")
            self.assertEqual(store.load().phase,"PENDING")
        self.send.assert_not_called()

    def test_broker_nonzero_exit_after_six_rejected(self):
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store,reader=BROKER+"\nraise SystemExit(7)")
        self.send.assert_not_called()

    def test_seventh_request_rejected(self):
        extra=OBSERVER.replace("return boundary._encode(result)","broker._pipe_exchange(i,o,ipc._dump(broker._request(c,0)))\n    return boundary._encode(result)")
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store,observer=extra)
        self.send.assert_not_called()

    def test_wrong_nonce_rejected(self):
        wrong=OBSERVER.replace("reader=broker._BrokerReader(c,", "reader=broker._BrokerReader(ipc._Challenge('f'*64,c.binding_id,c.sequence),")
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store,observer=wrong)
        self.send.assert_not_called()

    def test_partial_frame_timeout_terminates_children(self):
        a,b=self.pair(observer="import time; o.write(b'{');o.flush();time.sleep(20)")
        request=ipc._request(ipc._Challenge("b"*64,self.initial.binding_id,0))
        with self.assertRaises(relay.RelayHold):
            relay._relay(request,a,b,timeout=.25)
        self.assertIsNotNone(a.poll())
        self.assertIsNotNone(b.poll())

    def test_oversized_frame_rejected(self):
        a,b=self.pair(observer="o.write(b'x'*100000);o.flush()")
        with self.assertRaises(relay.RelayHold):
            relay._relay(ipc._request(ipc._Challenge("b"*64,self.initial.binding_id,0)),a,b)
        self.assertIsNotNone(a.poll())

    def test_foreign_exposure_does_not_deliver(self):
        foreign=BROKER.replace("'assetPositions':[]","'assetPositions':[{'position':{'coin':'SOL','szi':'1'}}]")
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store,reader=foreign)
            self.assertEqual(store.load().phase,"PENDING")
        self.send.assert_not_called()

    def test_credential_mismatch_preserves_ready_but_never_delivers(self):
        self.credential.side_effect=lambda scope:d._credential(self.raw,LEGACY.encode(),scope)
        with self.opened() as store:
            with self.assertRaises((supervisor.SupervisorHold,d.DeliveryHold)):
                self.run_cycle(store)
            self.assertEqual((store.load().phase,store.load().sequence),("READY",1))
        self.send.assert_not_called()

    def test_url_must_match_enrolled_policy_and_not_legacy(self):
        self.assertEqual(d._credential(self.raw,(URL+"\n").encode(),self.scope),(URL,digest(LEGACY)))
        for raw in (b"https://example.org",LEGACY.encode(),(URL+" ").encode(),
                    (URL+"\n\n").encode(),URL.replace("11111111","99999999").encode()):
            with self.subTest(raw=raw),self.assertRaises(d.DeliveryHold):
                d._credential(self.raw,raw,self.scope)
        with self.assertRaises(d.DeliveryHold):
            d._credential(self.raw+b" ",URL.encode(),self.scope)

    def test_delivery_attempt_consumed_before_transport_failure(self):
        store=Mock()
        store.load.return_value=replace(self.initial,sequence=1)
        self.send.side_effect=TimeoutError("secret fixture")
        session=d._Delivery(store,self.initial,context=self.context,read_credential=self.credential,deliver=self.send)
        for _ in range(2):
            with self.assertRaises(d.DeliveryHold) as exc:
                session()
            self.assertNotIn("secret",str(exc.exception))
        self.send.assert_called_once()

    def test_no_delivery_for_wrong_sequence_or_context_change(self):
        for sequence in (0,2):
            store=Mock()
            store.load.return_value=replace(self.initial,sequence=sequence)
            session=d._Delivery(store,self.initial,context=self.context,read_credential=self.credential,deliver=self.send)
            with self.assertRaises(d.DeliveryHold):
                session()
        self.send.assert_not_called()
        store.load.side_effect=[replace(self.initial,sequence=1),replace(self.initial,sequence=2)]
        session=d._Delivery(store,self.initial,context=self.context,read_credential=self.credential,deliver=self.send)
        with self.assertRaises(d.DeliveryHold):
            session()
        self.send.assert_not_called()


    def test_bad_delivery_ack_and_trailing_output_fail_closed(self):
        state=replace(self.initial,sequence=1)
        for code in ("i.readline();o.write(b'{}\\n');o.flush()", """
from testnet_paper_review import watchdog_v2_authenticated_delivery_review as d
d._delivery_protocol(i,o,lambda *a:None)
o.write(b'extra\\n');o.flush()
"""):
            with self.assertRaises(d.DeliveryHold):
                d._deliver_child(self.child(code),state,URL,digest(LEGACY))

    def test_delivery_nonzero_exit_after_ack_rejected(self):
        state=replace(self.initial,sequence=1)
        code="""
from testnet_paper_review import watchdog_v2_authenticated_delivery_review as d
d._delivery_protocol(i,o,lambda *a:None)
raise SystemExit(4)
"""
        with self.assertRaises(d.DeliveryHold):
            d._deliver_child(self.child(code),state,URL,digest(LEGACY))

    def test_delivery_timeout_kills_worker(self):
        child=self.child("import time; i.readline();time.sleep(20)")
        with self.assertRaises(d.DeliveryHold):
            d._deliver_child(child,replace(self.initial,sequence=1),URL,digest(LEGACY),timeout=.25)
        self.assertIsNotNone(child.poll())

    def test_no_live_entrypoints(self):
        self.assertEqual(d._held_delivery_entry(),2)
        self.assertEqual(relay._held_broker_entry(),2)
        self.assertEqual(relay._held_observer_entry(),2)
        with self.assertRaises(d.DeliveryHold):
            d._held_credential(self.scope)
        for module in (relay,d,integrated):
            self.assertEqual(module.main(),2)


if __name__=="__main__":
    unittest.main()
