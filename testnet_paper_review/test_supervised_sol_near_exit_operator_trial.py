"""Offline-only checks; never call signer, exchange, or actual host evidence."""
from contextlib import ExitStack, nullcontext
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import json
import os
import sys
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import supervised_sol_near_exit_operator_trial as op
from testnet_paper_review import supervised_sol_near_exit_trial as near
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


class NearOperatorTests(unittest.TestCase):
    def setUp(self):
        self.kw=dict(mid="56.865",decimals=2,asset=0,manifest="a"*64,now=100,request_id="b"*32)
        self.plan=near.build_plan(**self.kw)
        self.action=wire(self.plan)
        self.wallet=SimpleNamespace(address=trial.AGENT_ADDRESS)
        self.response={"status":"ok","response":{"type":"order","data":{"statuses":[]}}}

    def test_exact_closer_plan_and_fresh_market(self):
        p=self.plan
        op._validate(p,100)
        op._fresh(p,("56.865",2,0),100)
        for changed in (trial.build_plan(**self.kw),replace(p,take="999"),
                        replace(p,endpoint="https://api.hyperliquid.xyz"),
                        replace(p,quantity="1"),replace(p,expires=True)):
            with self.assertRaises(trial.TrialHold):op._validate(changed,100)
        with self.assertRaises(trial.TrialHold):op._validate(p,p.expires)
        for snapshot in (("60",2,0),("56.865",3,0),("56.865",2,1),
                         ("NaN",2,0),(p.stop,2,0),(p.take,2,0)):
            with self.assertRaises(trial.TrialHold):op._fresh(p,snapshot,100)

    def test_source_is_held_even_if_called_directly(self):
        self.assertIs(op.REVIEW_HOLD,True)
        self.assertIs(near.REVIEW_HOLD,True)
        self.assertIs(op.automatic.REVIEW_HOLD,True)
        self.assertNotIn(op.TRIAL_DIR,(trial.TRIAL_DIR,op.automatic.TRIAL_DIR))
        sign=Mock();post=Mock()
        with self.assertRaises(trial.TrialHold):
            op._submit(plan=self.plan,action=self.action,wallet=self.wallet,
                       sign=sign,post=post,clock=lambda:100)
        sign.assert_not_called();post.assert_not_called()
        with patch.object(op.os,"getuid",return_value=1000), \
             patch.object(op.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)), \
             patch.object(op,"_prior_proofs") as proof,patch.object(trial,"load_local_agent") as key:
            self.assertEqual(op.main(["--supervised-execute"]),2)
            proof.assert_not_called();key.assert_not_called()

    def test_hold_checks_and_proofs(self):
        with patch.object(op.os.path,"lexists",return_value=False), \
             patch.object(op.automatic,"_original_senders_held") as held:
            op._check_holds();held.assert_called_once()
            for mod in (op.automatic,near):
                with patch.object(mod,"REVIEW_HOLD",False),self.assertRaises(trial.TrialHold):
                    op._check_holds()
        first={"v":1};second={"v":2};proofs=(trial._digest(first),trial._digest(second))
        cleanup=exits.ExitReview(exits.CLEANUP_RESULT,"0.34")
        with patch.object(op.automatic,"_prior_verified",return_value=proofs[0]), \
             patch.object(op.automatic,"_read_this_attempt",return_value=second) as saved, \
             patch.object(near,"review_prior_cleanup",return_value=cleanup), \
             patch.object(exits,"read_prior_trial",return_value=first):
            self.assertEqual(op._prior_proofs(),(proofs,cleanup))
            op._check_prior_digests(proofs)
            saved.return_value={"v":3}
            with self.assertRaises(trial.TrialHold):op._check_prior_digests(proofs)
            saved.side_effect=[second,{"v":3}]
            with self.assertRaises(trial.TrialHold):op._prior_proofs()

    def test_single_fake_post_and_durable_claim(self):
        with TemporaryDirectory() as tmp,patch.object(op,"TRIAL_DIR",Path(tmp)/"third"), \
             patch.object(op,"REVIEW_HOLD",False):
            sign=Mock(return_value={"r":"fake"})
            post=Mock(return_value=self.response)
            kwargs=dict(plan=self.plan,action=self.action,wallet=self.wallet,
                        sign=sign,post=post,clock=lambda:100)
            result=op._submit(**kwargs)
            self.assertEqual(result,self.response)
            sign.assert_called_once();post.assert_called_once()
            self.assertIs(sign.call_args.args[-1],False)
            self.assertEqual(post.call_args.args[0]["vaultAddress"],None)
            self.assertEqual(post.call_args.args[0]["action"],self.action)
            attempt,response=op._read_this_attempt()
            self.assertEqual(attempt["approval_sha256"],trial._digest(asdict(self.plan)))
            self.assertEqual(response,self.response)
            exits._prepared(attempt)
            with self.assertRaises(FileExistsError):op._submit(**kwargs)
            sign.assert_called_once();post.assert_called_once()

    def test_unknown_fake_post_is_consumed_and_cannot_retry(self):
        with TemporaryDirectory() as tmp,patch.object(op,"TRIAL_DIR",Path(tmp)/"third"), \
             patch.object(op,"REVIEW_HOLD",False):
            sign=Mock(return_value={})
            post=Mock(side_effect=TimeoutError)
            kwargs=dict(plan=self.plan,action=self.action,wallet=self.wallet,
                        sign=sign,post=post,clock=lambda:100)
            with self.assertRaises(TimeoutError):op._submit(**kwargs)
            self.assertTrue((op.TRIAL_DIR/"attempt.json").is_file())
            self.assertFalse((op.TRIAL_DIR/"response.json").exists())
            with self.assertRaises(FileExistsError):op._submit(**kwargs)
            sign.assert_called_once();post.assert_called_once()

    def test_wrong_signer_and_bad_wire_never_claim(self):
        with TemporaryDirectory() as tmp,patch.object(op,"TRIAL_DIR",Path(tmp)/"third"), \
             patch.object(op,"REVIEW_HOLD",False):
            sign=Mock();post=Mock()
            kw=dict(plan=self.plan,action=self.action,wallet=self.wallet,sign=sign,post=post,clock=lambda:100)
            for changed in ({"wallet":SimpleNamespace(address="0x"+"0"*40)}, {"action":{}},
                            {"plan":replace(self.plan,stop="1")}, {"clock":lambda:160}):
                with self.assertRaises(trial.TrialHold):op._submit(**(kw|changed))
                self.assertFalse(op.TRIAL_DIR.exists())
            sign.assert_not_called();post.assert_not_called()

    def test_fake_interactive_success_then_no_reuse(self):
        uid=os.getuid()
        if uid==0:self.skipTest("nonroot fixture required")
        p=self.plan
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);target=root/"third"
            first=root/"first";second=root/"second"
            first.write_text("first preserved");second.write_text("second preserved")
            sdk=ModuleType("hyperliquid.utils.signing");sdk.sign_l1_action=Mock(return_value={})
            stack.enter_context(patch.dict(sys.modules,{"hyperliquid.utils.signing":sdk}))
            for name,val in (("TRIAL_DIR",target),("REVIEW_HOLD",False)):
                stack.enter_context(patch.object(op,name,val))
            stack.enter_context(patch.object(op.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=uid)))
            stack.enter_context(patch.object(op.sys.stdin,"isatty",return_value=True))
            stack.enter_context(patch.object(op.sys.stdout,"isatty",return_value=True))
            stack.enter_context(patch.object(op.importlib.metadata,"version",return_value=trial.SDK_VERSION_REVIEWED))
            stack.enter_context(patch.object(op.automatic,"_bounded",nullcontext))
            def guard():
                if target.exists():raise trial.TrialHold("fixture consumed")
            stack.enter_context(patch.object(op,"_check_holds",side_effect=guard))
            proof=("first","second");cleanup=exits.ExitReview(exits.CLEANUP_RESULT,"0.34")
            stack.enter_context(patch.object(op,"_prior_proofs",return_value=(proof,cleanup)))
            stack.enter_context(patch.object(op,"_check_prior_digests"))
            stack.enter_context(patch.object(trial,"_measure",return_value=p.manifest))
            stack.enter_context(patch.object(trial,"_snapshot",return_value=(p.reference,p.decimals,p.asset)))
            stack.enter_context(patch.object(op.time,"time",return_value=100))
            stack.enter_context(patch.object(op.secrets,"token_hex",return_value=p.request_id))
            stack.enter_context(patch.object(trial,"_wire",return_value=self.action))
            key=stack.enter_context(patch.object(trial,"load_local_agent",return_value=self.wallet))
            post=stack.enter_context(patch.object(trial,"_post",return_value=self.response))
            monitor=stack.enter_context(patch.object(op.automatic,"monitor",return_value=op.automatic.MonitorResult("TAKE_PROFIT_FILL_VERIFIED",2)))
            answer=stack.enter_context(patch("builtins.input",return_value="NO"))
            stack.enter_context(patch("builtins.print"))
            with patch.object(op.sys.stdin,"isatty",return_value=False):
                self.assertEqual(op.main(["--supervised-execute"]),2)
            self.assertEqual(op.main(["--supervised-execute"]),2)
            self.assertFalse(target.exists());post.assert_not_called();key.assert_not_called()
            answer.return_value="TESTNET NEAR EXIT SOL "+trial._digest(asdict(p))[:12]
            self.assertEqual(op.main(["--supervised-execute"]),0)
            post.assert_called_once();key.assert_called_once();monitor.assert_called_once()
            self.assertEqual(json.loads((target/"observation.json").read_text())["result"],"TAKE_PROFIT_FILL_VERIFIED")
            self.assertEqual(first.read_text(),"first preserved");self.assertEqual(second.read_text(),"second preserved")
            self.assertEqual(op.main(["--supervised-execute"]),2)
            post.assert_called_once();key.assert_called_once()

    def test_review_modes_are_read_only(self):
        with patch.object(op.os,"getuid",return_value=1000), \
             patch.object(op.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)), \
             patch.object(op,"_read_this_attempt",return_value=({},{})), \
             patch.object(op.automatic,"_bounded",nullcontext), \
             patch.object(exits,"review_once",return_value=exits.ExitReview(exits.CLEANUP_RESULT,"0.34")) as review, \
             patch.object(trial,"load_local_agent") as key,patch.object(trial,"_post") as post:
            self.assertEqual(op.main(["--review-consumed-trial"]),0)
            self.assertIs(review.call_args.kwargs["cleanup_only"],False)
            self.assertEqual(op.main(["--review-manual-cleanup"]),0)
            self.assertIs(review.call_args.kwargs["cleanup_only"],True)
            key.assert_not_called();post.assert_not_called()


if __name__=="__main__":unittest.main()
