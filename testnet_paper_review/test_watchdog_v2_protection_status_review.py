"""Offline-only broker status evidence and continuous-watch classification."""
from contextlib import nullcontext
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_read_broker_review as broker
from testnet_paper_review import watchdog_v2_relay_review as relay
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary
from testnet_paper_review.one_shot_protection_evidence import EvidenceReceipt
from testnet_paper_review.test_testnet_post_ack_public_reconciliation import proof, status_records
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle, CycleReceipt
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger


def fixture():
    case=proof()
    case["response"]["response"]["data"]["statuses"][1:]=["waitingForTrigger","waitingForTrigger"]
    records={row["oid"]:record for row,record in zip(case["frontend_open_orders"],
                                                status_records(case).values(),strict=True)}
    return case,records


def account_read(case,kind):
    if kind=="clearinghouseState":
        return {"assetPositions":deepcopy(case["positions"]),"marginSummary":{}}
    if kind=="openOrders":return deepcopy(case["open_orders"])
    if kind=="frontendOpenOrders":return deepcopy(case["frontend_open_orders"])
    raise AssertionError("unexpected account request")


def observe(case,reader,root,*,owns=True):
    bundle=case["bundle"]
    claim=(bundle.request_id,bundle.plan_hash,bundle.code_sha,"RESPONSE_SEEN")
    evidence=EvidenceReceipt(case["plan"],bundle,case["response"],True)
    return inspect_one_shot_exposure(reader=reader,child_status_reader=reader.child_statuses,
        journal_factory=lambda *a,**k:nullcontext(Mock(view=lambda:
            {"frozen":owns,"claim":claim if owns else None})),
        emergency_factory=lambda *a,**k:nullcontext(Mock(view=lambda:None)),
        evidence_factory=lambda:Mock(read_restart_state=lambda:evidence),
        clock=lambda:0,evidence_root=root)


class ProtectionStatusTests(unittest.TestCase):
    def setUp(self):
        self.case,self.records=fixture()
        self.c=ipc._Challenge("a"*64,"b"*64,1)
        self.calls=[]
        self.status=Mock(side_effect=lambda oid,deadline:self.records[oid])
        self.tmp=TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        p=patch("socket.socket",side_effect=AssertionError("network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def session(self):
        def read(kind,deadline):
            self.calls.append(kind)
            return account_read(self.case,kind)
        def status(oid,deadline):
            self.calls.append(oid)
            return self.status(oid,deadline)
        session=broker._BrokerSession(self.c,fetch=read,status_fetch=status,clock=lambda:0)
        reader=broker._BrokerReader(self.c,exchange=session.handle)
        return session,reader

    def test_exact_statuses_between_snapshots_and_literal_ack_matches(self):
        # The frontend list is not required to be in role order.
        self.case["frontend_open_orders"].reverse()
        session,reader=self.session()
        with self.assertRaises(broker.BrokerHold):
            reader.child_statuses()
        got=observe(self.case,reader,self.root)
        self.assertEqual(self.calls,["clearinghouseState","openOrders","frontendOpenOrders",
            102,103,"clearinghouseState","openOrders","frontendOpenOrders"])
        self.assertTrue(session.complete)
        self.assertEqual(reader.index,6)
        self.assertTrue(got.observed_bracket)
        self.assertTrue(got.needs_operator)
        self.assertFalse(got.may_trade or got.may_close)
        self.assertEqual(reader.child_statuses(),(self.records[102],self.records[103]))
        self.assertEqual(self.status.call_count,2)

    def test_no_status_queries_for_flat_foreign_wrong_or_unpaired_orders(self):
        original=deepcopy(self.case)
        for mutation in ("flat","missing","extra","foreign","wrong_side","not_reduce_only","duplicate"):
            self.case=deepcopy(original)
            rows=self.case["frontend_open_orders"]
            if mutation=="flat":rows.clear()
            elif mutation=="missing":rows.pop()
            elif mutation=="extra":rows.append(dict(rows[0],oid=104))
            elif mutation=="foreign":rows[0]["coin"]="BTC"
            elif mutation=="wrong_side":rows[0]["side"]="B"
            elif mutation=="not_reduce_only":rows[0]["reduceOnly"]=False
            elif mutation=="duplicate":rows[1]["oid"]=rows[0]["oid"]
            with self.subTest(mutation=mutation):
                session,reader=self.session()
                for kind in broker.KINDS:reader(kind)
                self.assertTrue(session.complete)
                self.assertEqual(reader.child_statuses(),())
        self.status.assert_not_called()

    def test_request_cannot_supply_status_oid_or_seventh_request(self):
        session,reader=self.session()
        reader("clearinghouseState")
        reader("openOrders")
        raw=ipc._dump(dict(broker._request(self.c,2),oid=123))
        with self.assertRaises(broker.BrokerHold):session.handle(raw)
        self.status.assert_not_called()
        session,reader=self.session()
        for kind in broker.KINDS:reader(kind)
        with self.assertRaises(broker.BrokerHold):reader("orderStatus")
        self.assertEqual(self.status.call_count,2)

    def test_cancelled_unknown_or_wrong_client_order_is_not_observed_protection(self):
        for mutation in ("cancelled","unknown","wrong_cloid","wrong_limit","wrong_trigger"):
            _,self.records=fixture()
            row=self.records[103]
            if mutation=="cancelled":row["order"]["status"]="reduceOnlyCanceled"
            elif mutation=="unknown":self.records[103]={"status":"unknownOid"}
            elif mutation=="wrong_cloid":row["order"]["order"]["cloid"]="0x"+"0"*32
            elif mutation=="wrong_limit":row["order"]["order"]["limitPx"]="1"
            elif mutation=="wrong_trigger":row["order"]["order"]["triggerPx"]="1"
            session,reader=self.session()
            with self.subTest(mutation=mutation):
                result=observe(self.case,reader,self.root)
                self.assertTrue(session.complete)
                self.assertFalse(result.observed_bracket)
                self.assertTrue(result.needs_operator)
                self.assertEqual(result.stage,"UNVERIFIED_PROTECTIVE_ORDERS")

    def test_bad_oid_and_status_timeout_poison_session_no_retry(self):
        session,reader=self.session()
        self.records[102]["order"]["order"]["oid"]=999
        reader("clearinghouseState");reader("openOrders")
        with self.assertRaises(broker.BrokerHold):reader("frontendOpenOrders")
        with self.assertRaises(broker.BrokerHold):reader("frontendOpenOrders")
        self.status.assert_called_once()
        self.status.reset_mock(side_effect=True)
        self.status.side_effect=TimeoutError("fixture")
        session,reader=self.session()
        reader("clearinghouseState");reader("openOrders")
        with self.assertRaises(broker.BrokerHold):reader("frontendOpenOrders")
        self.status.assert_called_once()
        self.assertFalse(session.complete)

    def test_missing_status_callback_does_not_fall_back_to_direct_network(self):
        session=broker._BrokerSession(self.c,fetch=lambda k,d:account_read(self.case,k),clock=lambda:0)
        reader=broker._BrokerReader(self.c,exchange=session.handle)
        result=observe(self.case,reader,self.root)
        self.assertEqual(result.stage,"UNVERIFIED_PROTECTIVE_ORDERS")
        self.assertTrue(session.complete)
        self.status.assert_not_called()

    def test_unowned_bracket_does_not_become_owned_from_public_status(self):
        session,reader=self.session()
        result=observe(self.case,reader,self.root,owns=False)
        self.assertEqual(result.stage,"UNOWNED_EXPOSURE")
        self.assertFalse(result.observed_bracket)

    def test_protected_then_missing_stop_latches_real_ledger(self):
        with WatchdogLedger(self.root,initialize=True):pass
        session,reader=self.session()
        result=run_cycle(self.root,inspect=lambda:observe(self.case,reader,self.root),clock=lambda:0)
        self.assertEqual(result,CycleReceipt("BRACKET_OBSERVED",None,True))
        self.case["frontend_open_orders"].pop()
        self.case["open_orders"].pop()
        session,reader=self.session()
        result=run_cycle(self.root,inspect=lambda:observe(self.case,reader,self.root),clock=lambda:0)
        self.assertEqual(result,CycleReceipt("UNVERIFIED","UNVERIFIED",True))
        with WatchdogLedger(self.root) as ledger:
            self.assertEqual(ledger.view(),(0,"UNVERIFIED"))

    def test_fixed_status_tls_query_uses_numeric_pin_and_pinned_owner(self):
        conn=Mock()
        response=conn.getresponse.return_value
        response.status=200
        response.getheader.return_value=None
        response.read.return_value=ipc._dump(self.records[102])
        with patch.object(broker,"REVIEW_HOLD",False),patch.object(broker,"_PinnedInfoConnection",return_value=conn) as tls:
            result=broker._fixed_order_status(102,8,pin="1.1.1.1")
            self.assertEqual(result,self.records[102])
            tls.assert_called_once_with(8,pin="1.1.1.1")
            self.assertEqual(conn.request.call_args.args,("POST","/info"))
            self.assertEqual(json.loads(conn.request.call_args.kwargs["body"]),
                {"type":"orderStatus","user":broker.public.EXPECTED_ACCOUNT,"oid":102})
            with self.assertRaises(broker.BrokerHold):broker._fixed_order_status("0x"+"a"*32,8,pin="1.1.1.1")
            conn.request.assert_called_once()

    def test_six_frame_private_relay_carries_exact_status_evidence(self):
        with WatchdogLedger(self.root,initialize=True):pass
        prefix="import sys; sys.path.insert(0,"+repr(str(Path(__file__).resolve().parents[1]))+")\n"
        prefix+="""import socket, ssl
socket.socket=lambda *a,**k:(_ for _ in ()).throw(AssertionError('network forbidden'))
from testnet_paper_review.test_watchdog_v2_protection_status_review import *
case,records=fixture()
i,o=sys.stdin.buffer,sys.stdout.buffer
"""
        observer=prefix+"""
def execute(c,i,o):
    reader=broker._BrokerReader(c,exchange=lambda q:broker._pipe_exchange(i,o,q))
    root=Path(sys.argv[1])
    return boundary._encode(run_cycle(root,inspect=lambda:observe(case,reader,root),clock=lambda:0))
relay._observer_protocol(i,o,execute)
"""
        broker_code=prefix+"""
relay._broker_protocol(i,o,lambda c:broker._BrokerSession(c,fetch=lambda kind,d:account_read(case,kind),
    status_fetch=lambda oid,d:records[oid]))
"""
        children=[]
        try:
            for code in (observer,broker_code):
                children.append(subprocess.Popen((sys.executable,"-I","-B","-c",code,str(self.root)),
                    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL))
            receipt=relay._relay(ipc._request(self.c),*children)
            self.assertEqual(boundary._decode(ipc._accept(self.c,receipt)),
                CycleReceipt("BRACKET_OBSERVED",None,True))
            self.assertTrue(all(child.returncode==0 for child in children))
        finally:
            for child in children:relay._cleanup(child)


if __name__=="__main__":
    unittest.main()
