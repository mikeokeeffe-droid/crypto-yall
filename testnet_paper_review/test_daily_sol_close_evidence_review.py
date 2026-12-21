"""Fake server and public evidence fixtures; never loads a key or sends."""
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import copy
import importlib.metadata
import json
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import daily_sol_close_evidence_review as c
from testnet_paper_review import daily_sol_lifecycle_review as lifecycle
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import test_daily_sol_lifecycle_review as lifecycle_fixtures


class CloseTests(unittest.TestCase):
    def setUp(self):
        # Share the previous entry/ACK fixture, not test methods.
        self.fixture=lifecycle_fixtures.LifecycleTests();self.fixture.setUp()
        self.now=self.fixture.now;self.p=self.fixture.p
        self.attempt={"plan":trial.asdict(self.p),"action":self.fixture.action,
            "approval_sha256":trial._digest(trial.asdict(self.p)),"scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY"}
        self.response=self.fixture.ack
        self.bar="2026-12-22";self.close_now=self.now+2*86400
        self.intent=c.build_close(self.p,bar_utc=self.bar,reference="58.123",
             decimals=self.p.decimals,asset=self.p.asset,now_ms=self.close_now*1000)
        self.action=c.close_wire(self.p,self.intent)
        self.close_ack={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":104,"avgPx":"58.1","totalSz":self.p.quantity,"cloid":self.intent.cloid}}]}}}
        end=self.intent.nonce_ms+2000
        self.status={"status":"order","order":{"status":"filled","statusTimestamp":end-500,
            "order":{"oid":104,"cloid":self.intent.cloid,"coin":"SOL","side":"A","reduceOnly":True,
                "isTrigger":False,"limitPx":self.intent.limit_floor,"origSz":self.p.quantity,"sz":"0",
                "timestamp":self.intent.nonce_ms+500}}}
        f=self.fixture.fixtures()
        f["end_ms"]=end;f["now"]=end//1000
        f["fills"][1].update(oid=104,time=end-500,px="58.1")
        for child in f["children"]:
            child["order"]["status"]="reduceOnlyCanceled"
            child["order"]["statusTimestamp"]=end-500
        self.evidence={k:v for k,v in f.items() if k!="now"}
        self.evidence["close_status"]=self.status

    def prove(self,**kwargs):
        args={"intent":self.intent,"action":self.action,"close_response":self.close_ack,**self.evidence}
        return c.reconcile_model_close(self.attempt,self.response,**(args|kwargs))

    def test_exact_model_wire_only_reduce_only_ioc_and_fresh_quote(self):
        a=self.action["orders"][0]
        self.assertIs(a["r"],True);self.assertIs(a["b"],False)
        self.assertEqual(a["t"],{"limit":{"tif":"Ioc"}})
        self.assertEqual(Decimal(a["s"]),Decimal(self.p.quantity))
        self.assertLess(Decimal(a["p"]),Decimal(self.intent.reference))
        self.assertNotEqual(Decimal(a["p"]),Decimal(self.p.stop_limit))
        self.assertEqual(self.intent.expires_ms-self.intent.nonce_ms,10000)
        for key,val in (("r",False),("b",True),("a",True),("s","0.01"),("p","1"),("t",{"limit":{"tif":"Gtc"}}),
                        ("c","0x"+"1"*32)):
            changed=copy.deepcopy(self.action);changed["orders"][0][key]=val
            with self.subTest(key=key),self.assertRaises(c.CloseHold):
                c.validate_close_wire(self.p,self.intent,changed)
        for values in ({"endpoint":"https://api.hyperliquid.xyz"},{"expires_ms":self.intent.expires_ms+1},
                       {"quantity":"0.01"},{"bar_utc":"2026-12-21"}):
            with self.assertRaises(c.CloseHold):
                c.close_wire(self.p,replace(self.intent,**values))

    def test_exact_actual_sdk_wire_if_available(self):
        try:version=importlib.metadata.version("hyperliquid-python-sdk")
        except importlib.metadata.PackageNotFoundError:self.skipTest("local SDK absent; dedicated host check required")
        self.assertEqual(version,trial.SDK_VERSION_REVIEWED)
        from hyperliquid.utils.signing import order_request_to_order_wire,order_wires_to_order_action
        from hyperliquid.utils.types import Cloid
        i=self.intent
        row={"coin":"SOL","is_buy":False,"sz":float(i.quantity),"limit_px":float(i.limit_floor),
             "reduce_only":True,"order_type":{"limit":{"tif":"Ioc"}},"cloid":Cloid.from_str(i.cloid)}
        wire=order_wires_to_order_action([order_request_to_order_wire(row,i.asset)],grouping="na")
        self.assertEqual(wire,self.action)

    def test_exact_multi_day_model_close_proof_not_manual(self):
        proof=self.prove()
        self.assertEqual(proof.result,c.MODEL_RESULT)
        self.assertFalse(proof.may_trade or proof.may_close)
        self.assertEqual(proof.exit_quantity,self.p.quantity)
        self.assertEqual((proof.positions,proof.open_orders),(0,0))
        f=copy.deepcopy(self.evidence["fills"]);f[1]["oid"]=999
        with self.assertRaises(c.CloseHold):self.prove(fills=f)

    def test_partial_wrong_ack_status_or_fill_hold(self):
        for key,value in (("totalSz","0.01"),("avgPx","1"),("cloid","0x"+"2"*32)):
            altered=copy.deepcopy(self.close_ack)
            altered["response"]["data"]["statuses"][0]["filled"][key]=value
            with self.assertRaises(c.CloseHold):self.prove(close_response=altered)
        for key,value in (("reduceOnly",False),("isTrigger",True),("side","B"),
                          ("cloid","0x"+"3"*32),("sz","0.01"),("timestamp",self.intent.expires_ms+1)):
            altered=copy.deepcopy(self.status);altered["order"]["order"][key]=value
            with self.assertRaises((c.CloseHold,exits.ExitHold)):self.prove(close_status=altered)
        f=copy.deepcopy(self.evidence["fills"]);f[1]["time"]=self.intent.nonce_ms-1
        with self.assertRaises(c.CloseHold):self.prove(fills=f)

    def test_unsatisfied_protection_and_wrong_position_chain_hold(self):
        ch=copy.deepcopy(self.evidence["children"]);ch[0]["order"]["status"]="open"
        with self.assertRaises(exits.ExitHold):self.prove(children=ch)
        f=copy.deepcopy(self.evidence["fills"]);f[1]["startPosition"]="0.01"
        with self.assertRaises(exits.ExitHold):self.prove(fills=f)
        with self.assertRaises(exits.ExitHold):self.prove(after=({"assetPositions":[{}]},[],[]))

    def test_fill_views_crosschecked_and_time_bounds(self):
        fills=self.evidence["fills"];start=self.now*1000;end=self.evidence["end_ms"]
        old={"tid":999,"time":start-1}
        self.assertEqual(c.corroborate_history(start,end,fills,[old,*reversed(fills)]),fills)
        for a,b in ((fills,fills[:1]),(fills,[*fills,{"tid":777,"time":end+1}]),
                    ([*fills,fills[0]],fills),(fills,[*fills,fills[1]]),
                    ([{}]*2000,fills),(fills,[{}]*2000),([],[])):
            with self.subTest(n=(len(a),len(b))),self.assertRaises(c.CloseHold):
                c.corroborate_history(start,end,a,b)

    def test_read_only_http_queries_have_fixed_testnet_account_and_no_aggregation(self):
        for recent in (True,False):
            conn=Mock();res=conn.getresponse.return_value;res.status=200;res.read.return_value=b'[]'
            with patch.object(c.http.client,"HTTPSConnection",return_value=conn) as connect:
                self.assertEqual(c.fetch_history(self.now*1000,self.evidence["end_ms"],recent=recent),[])
                self.assertEqual(connect.call_args.args[0],"api.hyperliquid-testnet.xyz")
                self.assertEqual(conn.request.call_args.args,("POST","/info"))
                body=json.loads(conn.request.call_args.kwargs["body"])
                self.assertEqual(body["user"],trial.TESTNET_ACCOUNT)
                self.assertIs(body["aggregateByTime"],False)
                self.assertEqual(body["type"],"userFills" if recent else "userFillsByTime")
                self.assertEqual("startTime" in body,not recent)
                conn.close.assert_called_once()

    def collector(self,**kwargs):
        flat=self.evidence["before"]
        account=Mock(side_effect=list(flat)*2)
        statuses=Mock(side_effect=[*self.evidence["children"],self.status])
        fills=self.evidence["fills"]
        history=Mock(side_effect=[fills,list(reversed(fills))])
        args=dict(intent=self.intent,action=self.action,close_response=self.close_ack,
                  fetch_account=account,fetch_status=statuses,history=history,
                  clock=lambda:self.evidence["end_ms"]/1000,mono=lambda:0,budget=nullcontext)
        result=c.collect_terminal(self.attempt,self.response,**(args|kwargs))
        return result,account,statuses,history

    def test_collector_two_flat_views_and_exact_child_and_close_ids(self):
        (proof,evidence),account,statuses,history=self.collector()
        self.assertEqual(proof.result,c.MODEL_RESULT)
        self.assertEqual(account.call_count,6)
        self.assertEqual(statuses.call_count,3)
        self.assertEqual(statuses.call_args.args,(self.intent.cloid,))
        self.assertEqual([x.kwargs["recent"] for x in history.call_args_list],[False,True])
        self.assertEqual(evidence["fills"],self.evidence["fills"])

    def test_protective_collection_distinct_no_model_close_status(self):
        f=self.fixture.fixtures()
        flat=f["before"];fills=f["fills"]
        statuses=Mock(side_effect=f["children"])
        proof,evidence=c.collect_terminal(self.attempt,self.response,
            fetch_account=Mock(side_effect=list(flat)*2),fetch_status=statuses,
            history=Mock(side_effect=[fills,list(reversed(fills))]),
            clock=lambda:f["end_ms"]/1000,mono=lambda:0,budget=nullcontext)
        self.assertEqual(proof.result,"TAKE_PROFIT_FILL_VERIFIED")
        self.assertEqual(statuses.call_count,2);self.assertNotIn("close_status",evidence)

    def test_capped_or_failed_public_history_never_returns_evidence(self):
        for status,data in ((429,b'[]'),(200,b'{}'),(200,json.dumps([{}]*2000).encode())):
            conn=Mock();res=conn.getresponse.return_value;res.status=status;res.read.return_value=data
            with self.assertRaises(c.CloseHold):
                c.fetch_history(self.now*1000,self.evidence["end_ms"],recent=False,connection_factory=lambda:conn)
            conn.close.assert_called_once()

    def test_collector_holds_if_history_misses_fill(self):
        with self.assertRaises(c.CloseHold):
            self.collector(history=Mock(side_effect=[self.evidence["fills"],self.evidence["fills"][:1]]))

    def test_journal_model_close_claim_ack_restart_and_exact_retirement(self):
        fixture=self.fixture
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/lifecycle.STATE_NAME
            with lifecycle.ReviewJournal(path,create=True) as j:
                fixture.claim(j);j.record_entry_ack_review(self.response)
                signal=replace(fixture.sell,daily_bar_utc=self.bar)
                observer=lambda *_:"PROTECTED_BRACKET_OBSERVED"
                j.claim_model_exit_review(signal=signal,observed_at=self.close_now,now=self.close_now,observer=observer)
                i,a=j.prepare_model_close_review(clock=lambda:self.close_now,observer=observer,
                        quote=lambda:(self.intent.reference,self.p.decimals,self.p.asset),budget=nullcontext)
                self.assertEqual((i,a),(self.intent,self.action))
                self.assertEqual(j.state,"MODEL_WIRE_CLAIMED")
            with lifecycle.ReviewJournal(path) as j:
                self.assertEqual(j.state,"MODEL_WIRE_CLAIMED")
                with self.assertRaises(lifecycle.LifecycleHold):
                    j.prepare_model_close_review(clock=lambda:self.close_now,observer=observer)
                with self.assertRaises(lifecycle.LifecycleHold):
                    j.reconcile_terminal_live_review(collect=Mock())
                j.record_model_close_ack_review(self.close_ack)
                self.assertEqual(j.state,"MODEL_CLOSE_ACK_OBSERVED")
            with lifecycle.ReviewJournal(path) as j:
                proof,evidence=self.collector()[0]
                out=j.reconcile_terminal_live_review(clock=lambda:self.evidence["end_ms"]/1000,
                    collect=lambda *a,**kw:(proof,evidence))
                self.assertEqual(out.result,c.MODEL_RESULT);self.assertEqual(j.state,"IDLE")
            with lifecycle.ReviewJournal(path) as j:
                self.assertEqual(j.state,"IDLE");self.assertEqual(j.last_bar,self.bar)

    def test_no_model_wire_when_quote_or_exposure_uncertain_or_stale(self):
        fixture=self.fixture
        with TemporaryDirectory() as tmp,lifecycle.ReviewJournal(Path(tmp)/lifecycle.STATE_NAME,create=True) as j:
            fixture.claim(j);j.record_entry_ack_review(self.response)
            signal=replace(fixture.sell,daily_bar_utc=self.bar)
            j.claim_model_exit_review(signal=signal,observed_at=self.close_now,now=self.close_now,
                observer=lambda *_:"PROTECTED_BRACKET_OBSERVED")
            with self.assertRaises(lifecycle.LifecycleHold):
                j.prepare_model_close_review(clock=lambda:self.close_now,observer=lambda *_:"FLAT_RECONCILE")
            with self.assertRaises(lifecycle.LifecycleHold):
                j.prepare_model_close_review(clock=lambda:self.close_now+16,observer=lambda *_:"PROTECTED_BRACKET_OBSERVED")
            self.assertEqual(j.state,"EXIT_CLAIMED")

if __name__=="__main__":unittest.main()
