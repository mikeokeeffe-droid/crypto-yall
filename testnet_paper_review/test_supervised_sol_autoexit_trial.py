"""Offline-only separate autoexit candidate tests; no actual SDK signer or network."""
from contextlib import ExitStack, nullcontext
import copy
from dataclasses import asdict,replace
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from types import ModuleType,SimpleNamespace
import unittest
from unittest.mock import MagicMock,Mock,patch

from testnet_paper_review import supervised_sol_autoexit_trial as a
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import test_supervised_trial_exit_review as fixture


class AutoExitTrialTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.ExitReviewTests()
        self.case.setUp()
        self.plan=self.case.plan
        self.bundle=self.case.bundle
        self.attempt=self.case.attempt
        self.response=self.case.response
        self.active=({"position":{"coin":"SOL","szi":self.plan.quantity,"entryPx":"59.77",
            "leverage":{"type":"isolated","value":1}}},)
        self.records=[self.case.child(1,"open"),self.case.child(2,"open")]
        self.rows=[r["order"]["order"] for r in self.records]

    def observe(self,snapshots,records=None):
        with patch.object(a,"fetch_public_info",side_effect=[
            item for pos,rows in snapshots for item in ({"assetPositions":list(pos)},rows,rows)]), \
            patch.object(a.ack_review,"fetch_order_status",side_effect=self.records if records is None else records):
            return a.observe_once(self.bundle,self.response)

    def test_exact_live_bracket_or_terminal_flat(self):
        self.assertEqual(self.observe([(self.active,self.rows),(self.active,self.rows)]),
                         "PROTECTED_BRACKET_OBSERVED")
        self.assertEqual(self.observe([((),[])]),"FLAT_RECONCILE")
        self.assertEqual(self.observe([(self.active,self.rows),((),[])]),"FLAT_RECONCILE")

    def test_position_and_missing_or_bad_protection_fail_closed(self):
        for key,value in (("entryPx","59.79"),("szi","0.1"),("coin","BTC"),("leverage",{"type":"cross","value":1})):
            position=copy.deepcopy(self.active)
            position[0]["position"][key]=value
            with self.subTest(key=key),self.assertRaises(a.AutoExitHold):
                self.observe([(position,self.rows)])
        with self.assertRaises(a.AutoExitHold):self.observe([(self.active,self.rows[:1])])
        for key,value in (("reduceOnly",False),("triggerPx","1"),("limitPx","1"),("cloid","0x"+"1"*32)):
            changed=copy.deepcopy(self.rows);changed[1][key]=value
            with self.subTest(key=key),self.assertRaises(a.AutoExitHold):
                self.observe([(self.active,self.rows),(self.active,changed)])
        c=copy.deepcopy(self.records);c[1]["order"]["status"]="reduceOnlyCanceled"
        with self.assertRaises(a.ack_review.AckHold):self.observe([(self.active,self.rows)],c)

    def test_repeated_observation_then_exact_exit(self):
        for kind in a.EXIT_RESULTS:
            observer=Mock(side_effect=["PROTECTED_BRACKET_OBSERVED","PROTECTED_BRACKET_OBSERVED","FLAT_RECONCILE"])
            verified=Mock(return_value=exits.ExitReview(kind,"0.33"))
            sleep=Mock()
            result=a.monitor(self.attempt,self.response,now=lambda:130,mono=lambda:0,
                             observe=observer,terminal=verified,budget=nullcontext,sleep=sleep,report=Mock())
            self.assertEqual(result,a.MonitorResult(kind,2))
            self.assertEqual(observer.call_count,3);self.assertEqual(sleep.call_count,2)
            verified.assert_called_once_with(self.attempt,self.response,now_ms=130000)
            self.assertFalse(result.may_trade or result.may_close)

    def test_flat_without_active_is_explicitly_zero_cycles(self):
        r=a.monitor(self.attempt,self.response,now=lambda:130,mono=lambda:0,
                    observe=Mock(return_value="FLAT_RECONCILE"),
                    terminal=Mock(return_value=exits.ExitReview(a.PRIOR_RESULT,"0.33")),
                    budget=nullcontext,report=Mock())
        self.assertEqual(r,a.MonitorResult(a.PRIOR_RESULT,0))

    def test_missing_protection_or_unknown_terminal_stops_without_retry(self):
        for obs in (Mock(side_effect=a.AutoExitHold("fixture")),Mock(return_value="UNKNOWN")):
            terminal=Mock();sleep=Mock()
            with self.assertRaises(a.AutoExitHold):
                a.monitor(self.attempt,self.response,now=lambda:130,mono=lambda:0,
                          observe=obs,terminal=terminal,budget=nullcontext,sleep=sleep,report=Mock())
            obs.assert_called_once();terminal.assert_not_called();sleep.assert_not_called()
        for result in (exits.ExitReview("UNKNOWN","0.33"),
                       replace(exits.ExitReview("TAKE_PROFIT_FILL_VERIFIED","0.33"),may_trade=True),
                       replace(exits.ExitReview("STOP_LOSS_FILL_VERIFIED","0.33"),open_orders=1),
                       exits.ExitReview("STOP_LOSS_FILL_VERIFIED","0.1")):
            with self.assertRaises(a.AutoExitHold):
                a.monitor(self.attempt,self.response,now=lambda:130,mono=lambda:0,
                          observe=Mock(return_value="FLAT_RECONCILE"),terminal=Mock(return_value=result),
                          budget=nullcontext,report=Mock())

    def test_deadline_stops_and_never_extends_window(self):
        state={"elapsed":0.0};end=self.case.start/1000+exits.WINDOW_MS/1000
        def sleep(s):state["elapsed"]+=s
        observation=Mock(return_value="PROTECTED_BRACKET_OBSERVED")
        r=a.monitor(self.attempt,self.response,now=lambda:end-5+state["elapsed"],
                    mono=lambda:state["elapsed"],sleep=sleep,budget=nullcontext,report=Mock(),
                    observe=observation,terminal=Mock(side_effect=AssertionError("not flat")))
        self.assertEqual(r,a.MonitorResult("SUPERVISION_DEADLINE_MANUAL_TESTNET_INSPECTION_REQUIRED",0))
        self.assertEqual(state["elapsed"],0)
        observation.assert_not_called()

    def test_wall_clock_rollback_holds(self):
        with self.assertRaises(a.AutoExitHold):
            a.monitor(self.attempt,self.response,now=Mock(side_effect=[130,129]),mono=lambda:0,
                      observe=Mock(),budget=nullcontext,report=Mock())

    def test_actual_local_alarm_constrains_foreground_read(self):
        with self.assertRaises(a.AutoExitHold),a._bounded(0.01):
            time.sleep(0.5)

    def test_held_entrypoint_never_reads_or_signs(self):
        with patch.object(a,"REVIEW_HOLD",True),patch.object(a.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)), \
                patch.object(a.os,"getuid",return_value=1000),patch.object(a,"_prior_verified") as prior, \
                patch.object(trial,"load_local_agent") as key, patch.object(trial,"_submit") as submit:
            self.assertEqual(a.main(["--supervised-execute"]),2)
            prior.assert_not_called();key.assert_not_called();submit.assert_not_called()
        self.assertIs(a.REVIEW_HOLD,True)
        self.assertTrue(trial.REVIEW_HOLD and trial.old_entry.ACTIVATION_HOLD and trial.old_rescue.ACTIVATION_HOLD and a.v2_launcher.REVIEW_HOLD)
        self.assertNotEqual(a.TRIAL_DIR,trial.TRIAL_DIR)

    def test_released_entrypoint_still_requires_interactive_terminal(self):
        with patch.object(a,"REVIEW_HOLD",False),patch.object(a.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=1000)), \
                patch.object(a.os,"getuid",return_value=1000),patch.object(a.sys.stdin,"isatty",return_value=False), \
                patch.object(a,"_prior_verified") as prior,patch.object(trial,"load_local_agent") as key, \
                patch.object(trial,"_submit") as submit:
            self.assertEqual(a.main(["--supervised-execute"]),2)
            prior.assert_not_called();key.assert_not_called();submit.assert_not_called()

    def test_original_journal_and_separate_claim_guards_are_read_only(self):
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp)
            target=root/"new"
            stack.enter_context(patch.object(a,"TRIAL_DIR",target))
            stack.enter_context(patch.object(trial,"ROOT",str(root)))
            entry=MagicMock()
            entry.__enter__.return_value.view.return_value={"frozen":False,"claim":None}
            rescue=MagicMock()
            rescue.__enter__.return_value.view.return_value=None
            ef=stack.enter_context(patch.object(trial,"SingleHostOneShotJournal",return_value=entry))
            rf=stack.enter_context(patch.object(trial,"EmergencyCloseJournal",return_value=rescue))
            a._other_senders_held()
            ef.assert_called_once_with(trial.JOURNAL_PATH,read_only=True)
            rf.assert_called_once_with(read_only=True)
            for mod in (trial,trial.old_entry,trial.old_rescue,a.v2_launcher):
                attr="ACTIVATION_HOLD" if hasattr(mod,"ACTIVATION_HOLD") else "REVIEW_HOLD"
                with patch.object(mod,attr,False),self.assertRaises(a.AutoExitHold):a._other_senders_held()
            (root/trial.PREPARED).touch()
            with self.assertRaises(a.AutoExitHold):a._other_senders_held()
            (root/trial.PREPARED).unlink()
            target.mkdir()
            with self.assertRaises(a.AutoExitHold):a._other_senders_held()

    def test_prior_receipt_must_be_verified_other_close(self):
        old=(self.attempt,self.response)
        with patch.object(exits,"read_prior_trial",return_value=old),patch.object(a,"_bounded",nullcontext):
            with patch.object(exits,"review_once",return_value=exits.ExitReview(a.PRIOR_RESULT,"0.33")):
                self.assertEqual(a._prior_verified(now_ms=300000),trial._digest(old))
            with patch.object(exits,"review_once",return_value=exits.ExitReview("TAKE_PROFIT_FILL_VERIFIED","0.33")):
                with self.assertRaises(a.AutoExitHold):a._prior_verified(now_ms=300000)

    def test_full_fake_distinct_foreground_trial(self):
        uid=os.getuid()
        if uid==0:self.skipTest("non-root fixture required")
        p=self.plan
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);prior=root/"prior";prior.mkdir(mode=0o700)
            evidence=prior/"unchanged.json";evidence.write_text("preserved")
            target=root/"new"
            prior_digest=trial._digest((self.attempt,self.response))
            sdk=ModuleType("hyperliquid.utils.signing");sdk.sign_l1_action=Mock(return_value={})
            stack.enter_context(patch.dict(sys.modules,{"hyperliquid.utils.signing":sdk}))
            for name,val in (("TRIAL_DIR",target),("REVIEW_HOLD",False),("_bounded",nullcontext)):
                stack.enter_context(patch.object(a,name,val))
            stack.enter_context(patch.object(a.pwd,"getpwnam",return_value=SimpleNamespace(pw_uid=uid)))
            stack.enter_context(patch.object(a.sys.stdin,"isatty",return_value=True))
            stack.enter_context(patch.object(a.sys.stdout,"isatty",return_value=True))
            stack.enter_context(patch.object(a.importlib.metadata,"version",return_value=trial.SDK_VERSION_REVIEWED))
            def guard():
                if target.exists():raise a.AutoExitHold("fixture already consumed")
            stack.enter_context(patch.object(a,"_other_senders_held",side_effect=guard))
            stack.enter_context(patch.object(a,"_prior_verified",return_value=prior_digest))
            stack.enter_context(patch.object(exits,"read_prior_trial",return_value=(self.attempt,self.response)))
            stack.enter_context(patch.object(trial,"_measure",return_value=p.manifest))
            stack.enter_context(patch.object(trial,"_snapshot",return_value=(p.reference,p.decimals,p.asset)))
            stack.enter_context(patch.object(a.time,"time",return_value=100))
            stack.enter_context(patch.object(a.secrets,"token_hex",return_value=p.request_id))
            from testnet_paper_review.test_supervised_sol_testnet_trial import wire
            stack.enter_context(patch.object(trial,"_wire",return_value=wire(p)))
            key=stack.enter_context(patch.object(trial,"load_local_agent",return_value=SimpleNamespace(address=trial.AGENT_ADDRESS)))
            post=stack.enter_context(patch.object(trial,"_post",return_value=self.response))
            monitored=stack.enter_context(patch.object(a,"monitor",return_value=a.MonitorResult("STOP_LOSS_FILL_VERIFIED",2)))
            phrase="TESTNET AUTO EXIT SOL "+trial._digest(asdict(p))[:12]
            answer=stack.enter_context(patch("builtins.input",return_value="NO"))
            stack.enter_context(patch("builtins.print"))
            self.assertEqual(a.main(["--preview"]),0)
            key.assert_not_called();post.assert_not_called()
            self.assertEqual(a.main(["--supervised-execute"]),2);self.assertFalse(target.exists())
            key.assert_not_called();post.assert_not_called()
            answer.return_value=phrase
            self.assertEqual(a.main(["--supervised-execute"]),0)
            post.assert_called_once();key.assert_called_once();sdk.sign_l1_action.assert_called_once()
            self.assertIs(sdk.sign_l1_action.call_args.args[-1],False)
            self.assertEqual(json.loads((target/"observation.json").read_text())["result"],"STOP_LOSS_FILL_VERIFIED")
            monitored.assert_called_once()
            self.assertEqual(evidence.read_text(),"preserved")
            self.assertEqual(a.main(["--supervised-execute"]),2)
            self.assertEqual(post.call_count,1);self.assertEqual(key.call_count,1)


if __name__=="__main__":unittest.main()
