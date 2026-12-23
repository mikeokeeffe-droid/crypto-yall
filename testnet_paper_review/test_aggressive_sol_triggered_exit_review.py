"""Regression of the observed Testnet filled-trigger representation.
Synthetic identifiers/quotes; no private key, real orders, or network.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import copy
import unittest

from testnet_paper_review import aggressive_sol_close_evidence_review as close
from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review.test_aggressive_sol_execution_review import signal
from testnet_paper_review import test_daily_sol_lifecycle_review as fixtures


class TriggeredExitTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LifecycleTests();self.f.setUp()
        self.a={"plan":vars(self.f.p),"action":self.f.action,"scope":"SUPERVISED_TESTNET_ONLY_NO_RETRY",
                "approval_sha256":trial._digest(vars(self.f.p))}
        self.end=self.f.now*1000+120000

    def evidence(self,kind="sl"):
        v=self.f.fixtures();v.pop("now")
        i=1 if kind=="sl" else 0
        n=1-i
        other=v["children"][n]["order"]
        other["status"]="siblingFilledCanceled"
        other["order"]["sz"]=self.f.p.quantity
        closed=v["children"][i]["order"]
        closed["status"]="filled"
        closed["order"].update(isTrigger=False,triggerPx="0.0",sz="0.0",
             timestamp=self.end-500,triggerCondition="Triggered",tif="Gtc",
             isPositionTpsl=False,children=[],limitPx="50")
        v["fills"][1].update(oid=102+i,px=self.f.p.stop if i==1 else self.f.p.take)
        return v

    def test_exact_filled_stop_shape_and_prior_strict_proof_unchanged(self):
        v=self.evidence()
        with self.assertRaises(exits.ExitHold):
            exits.reconcile_daily_protective(self.a,self.f.ack,**v)
        proof=close.reconcile_protective(self.a,self.f.ack,**v)
        self.assertEqual(proof.result,"STOP_LOSS_FILL_VERIFIED")
        self.assertEqual(proof.exit_quantity,self.f.p.quantity)
        self.assertEqual((proof.positions,proof.open_orders),(0,0))
        self.assertFalse(proof.may_trade or proof.may_close)

    def test_exact_filled_take_shape_and_original_fixture(self):
        self.assertEqual(close.reconcile_protective(self.a,self.f.ack,**self.evidence("tp")).result,
                         "TAKE_PROFIT_FILL_VERIFIED")
        v=self.f.fixtures();v.pop("now")
        self.assertEqual(close.reconcile_protective(self.a,self.f.ack,**v).result,"TAKE_PROFIT_FILL_VERIFIED")

    def test_changed_identity_or_terminal_shape_rejected(self):
        for key,value in (("cloid","0x"+"e"*32),("oid",999),("coin","BTC"),("side","B"),
           ("reduceOnly",False),("isTrigger",True),("orderType","Limit"),("origSz","0.1"),
           ("triggerPx","1"),("sz","0.01"),("triggerCondition","Other"),("tif","Ioc"),
           ("isPositionTpsl",True),("children",[1]),("limitPx","0"),("limitPx","10000")):
            v=self.evidence();v["children"][1]["order"]["order"][key]=value
            with self.subTest(key=key),self.assertRaises(exits.ExitHold):
                close.reconcile_protective(self.a,self.f.ack,**v)
        for status in ("triggered","open","reduceOnlyCanceled"):
            v=self.evidence();v["children"][1]["order"]["status"]=status
            with self.assertRaises(exits.ExitHold):close.reconcile_protective(self.a,self.f.ack,**v)

    def test_matched_ack_oid_and_original_approved_floor_are_required(self):
        v=self.evidence();ack=copy.deepcopy(self.f.ack)
        ack["response"]["data"]["statuses"][2]={"resting":{"oid":999}}
        with self.assertRaises(exits.ExitHold):close.reconcile_protective(self.a,ack,**v)
        v["fills"][1]["px"]="50" # acceptable only to rewritten floor, violates original plan
        with self.assertRaises(exits.ExitHold):close.reconcile_protective(self.a,self.f.ack,**v)

    def test_reject_manual_partial_nonflat_or_unretired_sibling(self):
        for key,value in (("oid",999),("sz","0.01"),("startPosition","0"),("coin","BTC")):
            v=self.evidence();v["fills"][1][key]=value
            with self.subTest(key=key),self.assertRaises(exits.ExitHold):
                close.reconcile_protective(self.a,self.f.ack,**v)
        v=self.evidence();v["after"]=({"assetPositions":[{}]},[],[])
        with self.assertRaises(exits.ExitHold):close.reconcile_protective(self.a,self.f.ack,**v)
        v=self.evidence();v["children"][0]["order"]["status"]="open"
        with self.assertRaises(exits.ExitHold):close.reconcile_protective(self.a,self.f.ack,**v)

    def test_crosschecked_replay_preserves_raw_rewritten_evidence(self):
        now=self.f.now
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/lifecycle.STATE_NAME
            with lifecycle.ReviewJournal(path,create=True) as j:
                j.claim_entry_review(signal=signal(now),observed_at=now,now=now,plan=self.f.p,
                  action=self.f.action,flat_check=lambda:True)
                j.record_entry_ack_review(self.f.ack)
                v=self.evidence()
                e=v|{"timed_history":copy.deepcopy(v["fills"]),"recent_history":copy.deepcopy(v["fills"])}
                p=close.reconcile_protective(j.attempt,j.response,**v)
                self.assertEqual(j.reconcile_terminal_live_review(clock=lambda:self.end/1000,
                        collect=lambda *a,**kw:(p,e)),p)
                self.assertEqual(j.state,"IDLE")
            with lifecycle.ReviewJournal(path) as j:
                self.assertEqual(j.state,"IDLE")
                self.assertEqual(j._events[-1]["payload"]["evidence"]["children"][1]["order"]["order"]["triggerPx"],"0.0")
                self.assertEqual(j._events[-1]["payload"]["proof"]["result"],"STOP_LOSS_FILL_VERIFIED")

    def test_crosschecked_history_disagreement_still_holds(self):
        v=self.evidence()
        e=v|{"timed_history":copy.deepcopy(v["fills"]),"recent_history":copy.deepcopy(v["fills"])}
        e["recent_history"][1]["oid"]=999
        with self.assertRaises(close.CloseHold):
            lifecycle.ReviewJournal._verify_crosschecked(self.a,self.f.ack,e,self.end)

if __name__=="__main__":unittest.main()
