"""Fake clock/SDK/network, no actual exchange or signing key."""
from contextlib import ExitStack, nullcontext
from dataclasses import asdict,replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import copy
import importlib.metadata
import os
import sys
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import supervised_sol_timed_roundtrip as timed
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


def close_wire(p,policy):
    return {"type":"order","orders":[{"a":p.asset,"b":False,"p":policy["limit_floor"],
        "s":p.quantity,"r":True,"t":{"limit":{"tif":"Ioc"}},"c":policy["close_cloid"]}],"grouping":"na"}


class Clock:
    def __init__(self):self.t=101.2
    def __call__(self):return self.t
    def sleep(self,s):self.t+=s


class RoundTripTests(unittest.TestCase):
    def setUp(self):
        self.p=trial.build_plan(mid="59.8",decimals=2,asset=0,manifest="a"*64,now=100,request_id="b"*32)
        self.policy=timed._policy(self.p);self.identity=timed._approval(self.p,self.policy)
        self.entry=wire(self.p);self.close=close_wire(self.p,self.policy)
        self.bundle=trial._bundle(self.p)
        self.wallet=SimpleNamespace(address=trial.AGENT_ADDRESS)
        self.response={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":101,"totalSz":self.p.quantity,"avgPx":"59.77","cloid":self.bundle.orders[0]["cloid"]}},
            "waitingForTrigger","waitingForTrigger"]}}}
        self.close_response={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":104,"totalSz":self.p.quantity,"avgPx":"59.78","cloid":self.policy["close_cloid"]}}]}}}
        self.attempt={"scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY","plan":asdict(self.p),
                      "approval_sha256":trial._digest(asdict(self.p)),"action":self.entry}
        self.received=121000;self.nonce=181000;self.expiry=191000;self.end=185000
        self.close_attempt={"approval_sha256":self.identity,"action":self.close,
                            "nonce_ms":self.nonce,"expires_ms":self.expiry}
        self.flat=({"assetPositions":[]},[],[])

    def test_exact_policy_and_wire_no_direction_or_size_change(self):
        self.assertEqual(self.policy["delay_seconds"],60)
        self.assertEqual(self.policy["limit_floor"],self.p.stop_limit)
        self.assertEqual(self.policy["quantity"],self.p.quantity)
        timed._validate_close_wire(self.p,self.policy,self.close)
        for k,v in (("r",False),("b",True),("p","1"),("s","1"),("a",1),("c","0x"+"0"*32),
                    ("t",{"limit":{"tif":"Gtc"}})):
            changed=copy.deepcopy(self.close);changed["orders"][0][k]=v
            with self.subTest(k=k),self.assertRaises(trial.TrialHold):
                timed._validate_close_wire(self.p,self.policy,changed)
        for v in (0,59,61):
            with self.assertRaises(trial.TrialHold):timed._approval(self.p,self.policy|{"delay_seconds":v})
        self.assertNotIn(self.policy["close_cloid"],[o["cloid"] for o in self.bundle.orders])

    def test_actual_pinned_sdk_wire_when_installed(self):
        try:
            version=importlib.metadata.version("hyperliquid-python-sdk")
        except importlib.metadata.PackageNotFoundError:
            self.skipTest("local SDK absent; mandatory on dedicated host")
        self.assertEqual(version,trial.SDK_VERSION_REVIEWED)
        trial._validate_wire(self.p,trial._wire(self.p))
        timed._validate_close_wire(self.p,self.policy,timed._close_wire(self.p,self.policy))

    def test_preview_uses_no_key_or_order_transport(self):
        with patch.object(timed.os,"getuid",return_value=1000), \
             patch.object(timed.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)), \
             patch.object(timed,"_check_holds"), \
             patch.object(timed.importlib.metadata,"version",return_value=trial.SDK_VERSION_REVIEWED), \
             patch.object(timed.automatic,"_bounded",nullcontext), \
             patch.object(trial,"_measure",return_value=self.p.manifest), \
             patch.object(timed.near_operator,"_prior_proofs",return_value=(("a","b"),exits.ExitReview(exits.CLEANUP_RESULT,"0.34"))), \
             patch.object(trial,"_snapshot",return_value=(self.p.reference,self.p.decimals,self.p.asset)), \
             patch.object(trial,"_wire",return_value=self.entry), \
             patch.object(timed,"_close_wire",return_value=self.close), \
             patch.object(trial,"load_local_agent") as key,patch.object(trial,"_post") as post, \
             patch.object(timed.time,"time",return_value=100),patch.object(timed.secrets,"token_hex",return_value=self.p.request_id), \
             patch("builtins.print"):
            self.assertEqual(timed.main(["--preview"]),0)
            key.assert_not_called();post.assert_not_called()

    def test_proof_of_close_requires_exact_canceled_children_and_ack(self):
        c,f,s=self._fixtures()
        c[0]["order"]["status"]="open"
        with self.assertRaises(exits.ExitHold):self._reconcile(children=c)
        close=copy.deepcopy(self.close_response)
        close["response"]["data"]["statuses"][0]["filled"]["totalSz"]="0.01"
        with self.assertRaises(trial.TrialHold):self._reconcile(close_response=close)

    def test_held_direct_entry_and_close_cannot_send(self):
        self.assertIs(timed.REVIEW_HOLD,True)
        self.assertTrue(timed.near_operator.REVIEW_HOLD and timed.near.REVIEW_HOLD
                        and timed.automatic.REVIEW_HOLD and trial.REVIEW_HOLD
                        and trial.old_entry.ACTIVATION_HOLD and trial.old_rescue.ACTIVATION_HOLD)
        sign=Mock();post=Mock()
        with patch.object(timed,"REVIEW_HOLD",True):
            with self.assertRaises(trial.TrialHold):
                timed._entry_submit(plan=self.p,policy=self.policy,identity=self.identity,action=self.entry,
                    close_action=self.close,wallet=self.wallet,sign=sign,post=post,clock=lambda:101)
            with self.assertRaises(trial.TrialHold):
                timed._close_submit(plan=self.p,policy=self.policy,action=self.close,wallet=self.wallet,
                                    sign=sign,post=post,clock=lambda:181)
            with patch.object(timed.os,"getuid",return_value=1000), \
                 patch.object(timed.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)), \
                 patch.object(trial,"load_local_agent") as key:
                self.assertEqual(timed.main(["--supervised-execute"]),2)
                key.assert_not_called()
        sign.assert_not_called();post.assert_not_called()

    def test_released_requires_interactive_exact_approval_and_fake_round_trip(self):
        uid=os.getuid()
        if uid==0:self.skipTest("nonroot fixture required")
        p=self.p
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            target=Path(tmp)/"timed"
            sdk=ModuleType("hyperliquid.utils.signing");sdk.sign_l1_action=Mock(return_value={})
            stack.enter_context(patch.dict(sys.modules,{"hyperliquid.utils.signing":sdk}))
            stack.enter_context(patch.object(timed,"TRIAL_DIR",target))
            stack.enter_context(patch.object(timed,"REVIEW_HOLD",False))
            stack.enter_context(patch.object(timed.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=uid)))
            stack.enter_context(patch.object(timed.sys.stdin,"isatty",return_value=True))
            stack.enter_context(patch.object(timed.sys.stdout,"isatty",return_value=True))
            stack.enter_context(patch.object(timed.importlib.metadata,"version",return_value=trial.SDK_VERSION_REVIEWED))
            stack.enter_context(patch.object(timed.automatic,"_bounded",nullcontext))
            def guard(*,consumed=False):
                if target.exists() and not consumed:raise trial.TrialHold("fixture consumed")
            stack.enter_context(patch.object(timed,"_check_holds",side_effect=guard))
            proof=("first","second");cleanup=exits.ExitReview(exits.CLEANUP_RESULT,"0.34")
            stack.enter_context(patch.object(timed.near_operator,"_prior_proofs",return_value=(proof,cleanup)))
            stack.enter_context(patch.object(timed.near_operator,"_check_prior_digests"))
            stack.enter_context(patch.object(trial,"_measure",return_value=p.manifest))
            stack.enter_context(patch.object(trial,"_snapshot",return_value=(p.reference,p.decimals,p.asset)))
            clock=Clock();clock.t=100
            stack.enter_context(patch.object(timed.time,"time",clock))
            stack.enter_context(patch.object(timed.time,"monotonic",clock))
            stack.enter_context(patch.object(timed.secrets,"token_hex",return_value=p.request_id))
            stack.enter_context(patch.object(trial,"_wire",return_value=self.entry))
            stack.enter_context(patch.object(timed,"_close_wire",return_value=self.close))
            stack.enter_context(patch.object(timed.automatic,"observe_once",return_value="PROTECTED_BRACKET_OBSERVED"))
            key=stack.enter_context(patch.object(trial,"load_local_agent",return_value=self.wallet))
            post=stack.enter_context(patch.object(trial,"_post",side_effect=[self.response,self.close_response]))
            def monitor(**kw):
                clock.t+=60
                return kw["close"]()
            stack.enter_context(patch.object(timed,"monitor",side_effect=monitor))
            stack.enter_context(patch.object(timed,"_verify_terminal",return_value=exits.ExitReview(timed.TIMED_RESULT,"0.33")))
            answer=stack.enter_context(patch("builtins.input",return_value="NO"))
            stack.enter_context(patch("builtins.print"))
            with patch.object(timed.sys.stdin,"isatty",return_value=False):
                self.assertEqual(timed.main(["--supervised-execute"]),2)
            self.assertEqual(timed.main(["--supervised-execute"]),2)
            self.assertFalse(target.exists());post.assert_not_called();key.assert_not_called()
            answer.return_value="TESTNET TIMED ROUNDTRIP SOL "+self.identity[:12]
            self.assertEqual(timed.main(["--supervised-execute"]),0)
            self.assertEqual(post.call_count,2);key.assert_called_once()
            self.assertEqual(sdk.sign_l1_action.call_count,2)
            self.assertTrue(all(c.args[-1] is False for c in sdk.sign_l1_action.call_args_list))
            self.assertTrue((target/"observation.json").is_file())
            self.assertEqual(timed.main(["--supervised-execute"]),2)
            self.assertEqual(post.call_count,2);key.assert_called_once()

    def test_monitor_timed_automatic_close_exactly_once(self):
        clock=Clock();close=Mock(return_value=True)
        def observe(*_):return "PROTECTED_BRACKET_OBSERVED"
        self.assertTrue(timed.monitor(bundle=self.bundle,response=self.response,received_ms=101200,ack_mono=101.2,
            close=close,observe=observe,mono=clock,clock=clock,sleep=clock.sleep,budget=nullcontext,report=Mock()))
        close.assert_called_once();self.assertTrue(161.2<=clock.t<=161.31)

    def test_protective_exit_first_never_sends_extra_close(self):
        clock=Clock();close=Mock()
        result=timed.monitor(bundle=self.bundle,response=self.response,received_ms=101200,ack_mono=101.2,
           close=close,observe=Mock(side_effect=["PROTECTED_BRACKET_OBSERVED","FLAT_RECONCILE"]),
           mono=clock,clock=clock,sleep=clock.sleep,budget=nullcontext,report=Mock())
        self.assertFalse(result);close.assert_not_called()

    def test_monitor_missing_protection_or_clock_jump_never_closes(self):
        clock=Clock();close=Mock()
        with self.assertRaises(trial.TrialHold):
            timed.monitor(bundle=self.bundle,response=self.response,received_ms=101200,ack_mono=101.2,
                close=close,observe=lambda *_:"UNKNOWN",mono=clock,clock=clock,sleep=clock.sleep,budget=nullcontext,report=Mock())
        with self.assertRaises(trial.TrialHold):
            timed.monitor(bundle=self.bundle,response=self.response,received_ms=101200,ack_mono=101.2,
                close=close,observe=Mock(),mono=clock,clock=lambda:120,sleep=clock.sleep,budget=nullcontext,report=Mock())
        close.assert_not_called()

    def test_fake_entry_and_close_persist_before_sign_and_never_repeat(self):
        with TemporaryDirectory() as tmp,patch.object(timed,"TRIAL_DIR",Path(tmp)/"timed"), \
             patch.object(timed,"REVIEW_HOLD",False),patch.object(timed,"_check_holds"), \
             patch.object(timed.automatic,"_bounded",nullcontext), \
             patch.object(timed.automatic,"observe_once",return_value="PROTECTED_BRACKET_OBSERVED"):
            def sign(*args):
                self.assertIs(args[-1],False)
                self.assertIsNone(args[2])
                file="close-attempt.json" if args[1]["grouping"]=="na" else "timed-policy.json"
                self.assertTrue((timed.TRIAL_DIR/file).is_file())
                return {}
            signer=Mock(side_effect=sign);post=Mock(side_effect=[self.response,self.close_response])
            entry=dict(plan=self.p,policy=self.policy,identity=self.identity,action=self.entry,
                       close_action=self.close,wallet=self.wallet,sign=signer,post=post,clock=lambda:101)
            self.assertEqual(timed._entry_submit(**entry),(self.response,101000))
            with self.assertRaises(FileExistsError):timed._entry_submit(**entry)
            close=dict(plan=self.p,policy=self.policy,action=self.close,
                       wallet=self.wallet,sign=signer,post=post,clock=lambda:161)
            with self.assertRaises(trial.TrialHold):timed._close_submit(**(close|{"clock":lambda:160}))
            self.assertTrue(timed._close_submit(**close))
            with self.assertRaises(FileExistsError):timed._close_submit(**close)
            self.assertEqual(post.call_count,2);self.assertEqual(signer.call_count,2)

    def test_flat_race_before_close_claim_no_submission(self):
        with TemporaryDirectory() as tmp,patch.object(timed,"TRIAL_DIR",Path(tmp)/"timed"), \
             patch.object(timed,"REVIEW_HOLD",False),patch.object(timed,"_check_holds"), \
             patch.object(timed.automatic,"_bounded",nullcontext), \
             patch.object(timed.automatic,"observe_once",return_value="FLAT_RECONCILE"), \
             patch.object(timed,"_entry_evidence",return_value=(self.p,self.policy,self.attempt,self.response,101000)):
            sign=Mock();post=Mock()
            self.assertFalse(timed._close_submit(plan=self.p,policy=self.policy,action=self.close,
                           wallet=self.wallet,sign=sign,post=post,clock=lambda:161))
            sign.assert_not_called();post.assert_not_called()

    def test_unknown_close_outcome_claimed_no_second_close(self):
        with TemporaryDirectory() as tmp,patch.object(timed,"TRIAL_DIR",Path(tmp)), \
             patch.object(timed,"REVIEW_HOLD",False),patch.object(timed,"_check_holds"), \
             patch.object(timed.automatic,"_bounded",nullcontext), \
             patch.object(timed.automatic,"observe_once",return_value="PROTECTED_BRACKET_OBSERVED"), \
             patch.object(timed,"_entry_evidence",return_value=(self.p,self.policy,self.attempt,self.response,101000)):
            sign=Mock(return_value={});post=Mock(side_effect=TimeoutError)
            kw=dict(plan=self.p,policy=self.policy,action=self.close,wallet=self.wallet,
                    sign=sign,post=post,clock=lambda:161)
            with self.assertRaises(TimeoutError):timed._close_submit(**kw)
            self.assertTrue((timed.TRIAL_DIR/"close-attempt.json").is_file())
            with self.assertRaises(FileExistsError):timed._close_submit(**kw)
            post.assert_called_once();sign.assert_called_once()

    def _fixtures(self):
        children=[]
        for i,s in enumerate(self.bundle.orders[1:]):
            children.append({"status":"order","order":{"status":"reduceOnlyCanceled","statusTimestamp":182000,
                "order":{"coin":"SOL","side":"A","oid":102+i,"cloid":s["cloid"],"timestamp":120000,
                "sz":s["sz"],"origSz":s["sz"],"limitPx":s["limit_px"],
                "triggerPx":s["order_type"]["trigger"]["triggerPx"],"isTrigger":True,
                "reduceOnly":True,"orderType":"Take Profit Market" if i==0 else "Stop Market"}}})
        fills=[{"coin":"SOL","oid":101,"tid":1,"side":"B","sz":self.p.quantity,"px":"59.77",
                "time":120000,"startPosition":"0.0","dir":"Open Long"},
               {"coin":"SOL","oid":104,"tid":2,"side":"A","sz":self.p.quantity,"px":"59.78",
                "time":182000,"startPosition":self.p.quantity,"dir":"Close Long"}]
        close_status={"status":"order","order":{"status":"filled","statusTimestamp":182000,
            "order":{"oid":104,"cloid":self.policy["close_cloid"],"coin":"SOL","side":"A","reduceOnly":True,
                     "isTrigger":False,"origSz":self.p.quantity,"limitPx":self.policy["limit_floor"],"timestamp":181500}}}
        return children,fills,close_status

    def _reconcile(self,*,children=None,fills=None,close_status=None,close_response=None,claim=None,after=None):
        c,f,s=self._fixtures()
        return timed.reconcile_timed(self.p,self.policy,self.attempt,self.response,
            claim or self.close_attempt,close_response or self.close_response,close_status or s,
            children or c,fills or f,self.flat,after or self.flat,received_ms=self.received,end_ms=self.end)

    def test_timed_fill_identity_and_flatness_verified_not_manual(self):
        result=self._reconcile()
        self.assertEqual(result.result,timed.TIMED_RESULT)
        self.assertFalse(result.may_trade or result.may_close)
        self.assertEqual((result.positions,result.open_orders),(0,0))

    def test_manual_wrong_partial_or_early_fill_cannot_prove_timed_exit(self):
        c,f,s=self._fixtures()
        for change in ({"oid":987},{"sz":"0.1"},{"time":180000},{"px":"1"}):
            _,f,_=self._fixtures();f[1].update(change)
            with self.subTest(change=change),self.assertRaises((trial.TrialHold,exits.ExitHold)):
                self._reconcile(fills=f)
        _,_,s=self._fixtures();s["order"]["order"]["cloid"]="0x"+"0"*32
        with self.assertRaises(trial.TrialHold):self._reconcile(close_status=s)
        with self.assertRaises(trial.TrialHold):self._reconcile(claim=self.close_attempt|{"nonce_ms":180999})
        with self.assertRaises(exits.ExitHold):
            self._reconcile(after=({"assetPositions":[{}]},[],[]))
        with self.assertRaises(trial.TrialHold):
            self._reconcile(close_response={"status":"err"})

    def test_terminal_read_rechecks_only(self):
        clock=Clock();review=Mock(side_effect=[trial.TrialHold(),exits.ExitReview(timed.TIMED_RESULT,"0.33")])
        r=timed._verify_terminal(sent_close=True,received_ms=101200,ack_mono=101.2,
            review=review,clock=clock,mono=clock,sleep=clock.sleep)
        self.assertEqual(r.result,timed.TIMED_RESULT);self.assertEqual(review.call_count,2)
        clock.t=230;review.reset_mock()
        with self.assertRaises(trial.TrialHold):
            timed._verify_terminal(sent_close=True,received_ms=101200,ack_mono=101.2,
                review=review,clock=clock,mono=clock,sleep=clock.sleep)
        review.assert_not_called()


if __name__=="__main__":unittest.main()
