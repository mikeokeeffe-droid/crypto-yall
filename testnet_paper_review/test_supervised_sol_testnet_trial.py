"""Offline-only tests: no SDK signing key, external requests or service changes."""
import copy
from contextlib import ExitStack
import sys
from types import ModuleType
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import supervised_sol_testnet_trial as t


def plan():
    return t.build_plan(mid="60.179",decimals=2,asset=5,manifest="a"*64,now=100,request_id="b"*32)


def wire(p):
    return {"type":"order","orders":[{"a":p.asset,"b":o["is_buy"],"p":o["limit_px"],
        "s":o["sz"],"r":o["reduce_only"],"t":copy.deepcopy(o["order_type"]),"c":o["cloid"]}
        for o in t._bundle(p).orders],"grouping":"normalTpsl"}


class TrialTests(unittest.TestCase):
    def test_exact_price_cap_and_long_bracket(self):
        p=plan();self.assertEqual(p.quantity,"0.33");self.assertLessEqual(Decimal(p.entry)*Decimal(p.quantity),20)
        self.assertLess(Decimal(p.stop_limit),Decimal(p.stop));self.assertLess(Decimal(p.stop),Decimal(p.reference))
        self.assertLess(Decimal(p.reference),Decimal(p.take));self.assertLess(Decimal(p.take_limit),Decimal(p.take))
        t._validate_wire(p,wire(p))
        self.assertEqual(len({o["c"] for o in wire(p)["orders"]}),3)

    def test_mutated_plan(self):
        for values in ({"endpoint":"https://api.hyperliquid.xyz"},{"agent":"bad"},
                       {"quantity":"1"},{"entry":"10"},{"stop":"1"}):
            with self.subTest(values=values),self.assertRaises(t.TrialHold):t._validate_plan(replace(plan(),**values),101)

    def test_expired_plan(self):
        with self.assertRaises(t.TrialHold):t._validate_plan(plan(),160)

    def test_drift_and_metadata(self):
        for s in (("65",2,5),("60.179",3,5),("60.179",2,6)):
            with self.subTest(s=s),self.assertRaises(t.TrialHold):t._fresh(plan(),s,101)
        t._fresh(plan(),("60.18",2,5),101)

    def test_invalid_wire(self):
        p=plan()
        for k,v in (("r",True),("b",False),("p","100"),("s","2"),("a",6),("c","0x0")):
            a=wire(p);a["orders"][0][k]=v
            with self.subTest(k=k),self.assertRaises(t.TrialHold):t._validate_wire(p,a)
        for key,value in (("isMarket",False),("tpsl","tp"),("triggerPx","1")):
            a=wire(p);a["orders"][2]["t"]["trigger"][key]=value
            with self.subTest(key=key),self.assertRaises(t.TrialHold):t._validate_wire(p,a)
        a=wire(p);a["orders"].pop()
        with self.assertRaises(t.TrialHold):t._validate_wire(p,a)

    def test_one_attempt_and_testnet_signature(self):
        p=plan();a=wire(p);wallet=SimpleNamespace(address=t.AGENT_ADDRESS)
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/"trial"
            def sign(*args):
                self.assertTrue((d/"attempt.json").is_file());self.assertIs(args[-1],False)
                self.assertIsNone(args[2]);return {"r":"fixture","s":"fixture","v":27}
            signer=Mock(side_effect=sign);post=Mock(return_value={"status":"ok"})
            kw=dict(plan=p,action=a,wallet=wallet,directory=d,sign=signer,post=post,clock=lambda:101)
            t._submit(**kw)
            self.assertTrue((d/"response.json").is_file());self.assertEqual(post.call_count,1)
            with self.assertRaises(FileExistsError):t._submit(**kw)
            self.assertEqual(post.call_count,1);self.assertEqual(signer.call_count,1)

    def test_unknown_ack_no_retry(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/"trial";post=Mock(side_effect=TimeoutError);sign=Mock(return_value={})
            kw=dict(plan=plan(),action=wire(plan()),wallet=SimpleNamespace(address=t.AGENT_ADDRESS),directory=d,sign=sign,post=post,clock=lambda:101)
            with self.assertRaises(TimeoutError):t._submit(**kw)
            self.assertTrue((d/"attempt.json").is_file());self.assertFalse((d/"response.json").exists())
            with self.assertRaises(FileExistsError):t._submit(**kw)
            self.assertEqual(post.call_count,1)

    def test_wrong_signer_and_bad_action_never_claim(self):
        with TemporaryDirectory() as tmp:
            d=Path(tmp)/"trial";post=Mock();sign=Mock()
            kw=dict(plan=plan(),action=wire(plan()),wallet=SimpleNamespace(address="0xwrong"),directory=d,sign=sign,post=post,clock=lambda:101)
            with self.assertRaises(t.TrialHold):t._submit(**kw)
            a=wire(plan());a["grouping"]="na";kw.update(wallet=SimpleNamespace(address=t.AGENT_ADDRESS),action=a)
            with self.assertRaises(t.TrialHold):t._submit(**kw)
            self.assertFalse(d.exists());post.assert_not_called();sign.assert_not_called()

    def test_hold_public_entrypoint(self):
        with patch.object(t,"REVIEW_HOLD",True),patch.object(t.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)),patch.object(t.os,"getuid",return_value=1000),patch.object(t,"_snapshot") as s:
            self.assertEqual(t.main(["--supervised-execute"]),2);s.assert_not_called()
        self.assertTrue(t.old_entry.ACTIVATION_HOLD);self.assertTrue(t.old_rescue.ACTIVATION_HOLD)

    def test_no_interactive_terminal_cannot_execute(self):
        with patch.object(t,"REVIEW_HOLD",False),patch.object(t.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)),patch.object(t.os,"getuid",return_value=1000),patch.object(t.sys.stdin,"isatty",return_value=False),patch.object(t,"_snapshot") as s:
            self.assertEqual(t.main(["--supervised-execute"]),2);s.assert_not_called()

    def test_operator_prompt_and_fresh_snapshot_before_signing(self):
        p=plan(); phrase="TESTNET SOL LONG "+t._digest(t.asdict(p))[:12]
        # Complete command path with mocks only. Nothing here loads a real key.
        for approval,second,expected in (("NO",("60.18",2,5),False),
                                        (phrase,("65",2,5),False),
                                        (phrase,("60.18",2,5),True)):
            with self.subTest(approval=approval,second=second), TemporaryDirectory() as tmp, ExitStack() as stack:
                sdk=ModuleType("hyperliquid.utils.signing");sdk.sign_l1_action=Mock()
                stack.enter_context(patch.dict(sys.modules,{"hyperliquid.utils.signing":sdk}))
                values={"REVIEW_HOLD":False,"TRIAL_DIR":Path(tmp)/"trial"}
                for name,value in values.items():stack.enter_context(patch.object(t,name,value))
                stack.enter_context(patch.object(t.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)))
                stack.enter_context(patch.object(t.os,"getuid",return_value=1000))
                stack.enter_context(patch.object(t.sys.stdin,"isatty",return_value=True));stack.enter_context(patch.object(t.sys.stdout,"isatty",return_value=True))
                stack.enter_context(patch.object(t.importlib.metadata,"version",return_value=t.SDK_VERSION_REVIEWED))
                stack.enter_context(patch.object(t,"_measure",return_value=p.manifest));stack.enter_context(patch.object(t,"_old_state_held"))
                stack.enter_context(patch.object(t,"_snapshot",side_effect=[(p.reference,p.decimals,p.asset),second]))
                stack.enter_context(patch.object(t.time,"time",return_value=100))
                stack.enter_context(patch.object(t.secrets,"token_hex",return_value=p.request_id))
                stack.enter_context(patch.object(t,"_wire",return_value=wire(p)))
                stack.enter_context(patch("builtins.input",return_value=approval))
                key=stack.enter_context(patch.object(t,"load_local_agent",return_value=SimpleNamespace(address=t.AGENT_ADDRESS)))
                submit=stack.enter_context(patch.object(t,"_submit",return_value={"status":"ok"}))
                stack.enter_context(patch.object(t,"_observe",return_value="FLAT_OBSERVED_CHECK_FILL_HISTORY_NO_RETRY"));stack.enter_context(patch.object(t,"_write_once"))
                stack.enter_context(patch("builtins.print"))
                self.assertEqual(t.main(["--supervised-execute"]),0 if expected else 2)
                self.assertEqual(submit.call_count,int(expected));self.assertEqual(key.call_count,int(expected))

    def test_post_has_fixed_endpoint_and_order(self):
        a=wire(plan());payload={"action":a,"signature":{},"nonce":1,"vaultAddress":None,"expiresAfter":2}
        conn=Mock();conn.getresponse.return_value.status=200;conn.getresponse.return_value.read.return_value=b'{"status":"ok"}'
        with patch.object(t.http.client,"HTTPSConnection",return_value=conn) as factory:
            self.assertEqual(t._post(payload),{"status":"ok"})
            self.assertEqual(factory.call_args.args,(t.HOST,443));self.assertEqual(conn.request.call_args.args,("POST","/exchange"))
            self.assertIn(b'"action":{"type":"order","orders":',conn.request.call_args.kwargs["body"])
            self.assertEqual(conn.request.call_count,1)

    def test_flat_not_fill_proof(self):
        with patch.object(t,"fetch_public_info",side_effect=[{"assetPositions":[]},[],[]]):
            self.assertEqual(t._observe(plan(),{}),"FLAT_OBSERVED_CHECK_FILL_HISTORY_NO_RETRY")

    def test_unknown_with_exposure(self):
        with patch.object(t,"fetch_public_info",side_effect=[{"assetPositions":[{}]},[],[]]):
            self.assertEqual(t._observe(plan(),{}),"UNKNOWN_ACK_MANUAL_TESTNET_INSPECTION_REQUIRED")

    def test_exact_live_bracket_observed(self):
        p=plan()
        ack={"status":"ok","response":{"data":{"statuses":[{"filled":{"oid":1,"totalSz":p.quantity,"avgPx":p.reference}},
            "waitingForTrigger","waitingForTrigger"]}}}
        pos={"assetPositions":[{"position":{"coin":"SOL","szi":p.quantity,"leverage":{"type":"isolated","value":1}}}]}
        orders=[{"oid":i,"coin":"SOL","side":"A","sz":p.quantity,"origSz":p.quantity,"reduceOnly":True,"isTrigger":True,
                 "orderType":kind,"triggerPx":price,"limitPx":limit,"cloid":source["cloid"]}
                for i,kind,price,limit,source in ((2,"Take Profit Market",p.take,p.take_limit,t._bundle(p).orders[1]),
                (3,"Stop Market",p.stop,p.stop_limit,t._bundle(p).orders[2]))]
        records=[{"status":"order","order":{"status":"open","order":o}} for o in orders]
        for children in (["waitingForTrigger","waitingForTrigger"],[{"resting":{"oid":2}},{"resting":{"oid":3}}]):
            ack["response"]["data"]["statuses"][1:]=children
            with patch.object(t,"fetch_public_info",side_effect=[pos,orders,orders,pos,orders,orders]),patch.object(t.ack_review,"fetch_order_status",side_effect=records) as status:
                self.assertEqual(t._observe(p,ack),"BRACKET_OBSERVED_MANUALLY_CLOSE_AT_END_OF_TRIAL")
                self.assertEqual([x.args[0] for x in status.call_args_list],[o["cloid"] for o in orders])
        hold="EXPOSURE_UNVERIFIED_MANUAL_TESTNET_CLOSE_REQUIRED"
        with patch.object(t,"fetch_public_info",side_effect=[pos,orders[:1],orders[:1]]):
            self.assertEqual(t._observe(p,ack),hold)
        changed=copy.deepcopy(orders);changed[1]["reduceOnly"]=False
        with patch.object(t,"fetch_public_info",side_effect=[pos,changed,changed]),patch.object(t.ack_review,"fetch_order_status",side_effect=records):
            self.assertEqual(t._observe(p,ack),hold)
        with patch.object(t,"fetch_public_info",side_effect=[pos,orders,orders,{"assetPositions":[]},[],[]]),patch.object(t.ack_review,"fetch_order_status",side_effect=records):
            self.assertEqual(t._observe(p,ack),hold)
        with patch.object(t,"fetch_public_info",side_effect=[pos,orders,orders,pos,orders,orders]),patch.object(t.ack_review,"fetch_order_status",side_effect=records),patch.object(t.time,"monotonic",side_effect=[0,16]):
            self.assertEqual(t._observe(p,ack),hold)
        cancelled=copy.deepcopy(records);cancelled[1]["order"]["status"]="reduceOnlyCanceled"
        with patch.object(t,"fetch_public_info",side_effect=[pos,orders,orders]),patch.object(t.ack_review,"fetch_order_status",side_effect=cancelled):
            self.assertEqual(t._observe(p,ack),hold)


if __name__=="__main__":unittest.main()
