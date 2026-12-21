"""Pure fixture tests of persistent lifecycle decisions. No Testnet calls."""
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import copy
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import daily_sol_lifecycle_review as r
from testnet_paper_review import read_only_original_daily_sol_signal as model
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


class LifecycleTests(unittest.TestCase):
    def setUp(self):
        self.now=int(datetime(2026,12,21,1,30,tzinfo=timezone.utc).timestamp())
        self.bar="2026-12-20"
        self.buy=model.DailySolObservation("SOL-USD",self.bar,"Bull",1,0,"buy","1.5",
            is_new_daily_sol_buy=True,status="NEW_SOL_BUY_REVIEW_ONLY_HOLD")
        self.sell=replace(self.buy,last_signal=0,prior_signal=1,action="sell_exit",
            is_new_daily_sol_buy=False,status="NO_NEW_SOL_DAILY_ENTRY_HOLD",legacy_leverage="0.0")
        self.flat=replace(self.sell,prior_signal=0,action="flat")
        self.hold=replace(self.sell,last_signal=1,action="hold_long",legacy_leverage="1.5")
        self.p=trial.build_plan(mid="59.8",decimals=2,asset=0,manifest="a"*64,
            now=self.now,request_id="b"*32)
        self.action=wire(self.p);self.bundle=trial._bundle(self.p)
        self.ack={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":101,"totalSz":self.p.quantity,"avgPx":"59.77","cloid":self.bundle.orders[0]["cloid"]}},
            "waitingForTrigger","waitingForTrigger"]}}}

    def path(self,tmp):return Path(tmp)/r.STATE_NAME

    def claim(self,j):
        return j.claim_entry_review(signal=self.buy,observed_at=self.now,now=self.now,
            plan=self.p,action=self.action,flat_check=lambda:True)

    def test_idle_only_fresh_buy(self):
        for sig,expected in ((self.buy,"NEW_LONG_REVIEW"),(self.sell,"STAY_FLAT"),
                             (self.flat,"STAY_FLAT"),(self.hold,"STAY_FLAT")):
            out=r.decide(sig,observed_at=self.now,now=self.now,state="IDLE",exposure="FLAT_VERIFIED")
            self.assertEqual(out.action,expected)
            self.assertFalse(out.may_trade or out.may_close)

    def test_active_position_model_exit_and_missed_edge(self):
        for sig,expected in ((self.buy,"KEEP_PROTECTED_LONG"),(self.hold,"KEEP_PROTECTED_LONG"),
                             (self.sell,"MODEL_EXIT_REVIEW"),(self.flat,"MODEL_EXIT_REVIEW")):
            out=r.decide(sig,observed_at=self.now,now=self.now,state="WATCHING",
                         exposure="PROTECTED_BRACKET_OBSERVED")
            self.assertEqual(out.action,expected)
        for exposure,outcome in (("FLAT_RECONCILE","RECONCILE_EXIT_BEFORE_NEW_ENTRY"),
                                 ("OTHER","HOLD_UNEXPECTED_EXPOSURE")):
            self.assertEqual(r.decide(self.buy,observed_at=self.now,now=self.now,
                state="WATCHING",exposure=exposure).action,outcome)

    def test_stale_wrong_coin_wrong_direction_rejected(self):
        for s in (replace(self.buy,ticker="BTC-USD"),replace(self.buy,last_signal=-1),
                  replace(self.buy,original_daily_source_verified=False),replace(self.buy,may_send=True),
                  replace(self.buy,regime="Bear"),replace(self.buy,daily_bar_utc="2026-12-19")):
            with self.subTest(s=s),self.assertRaises(r.LifecycleHold):
                r.decide(s,observed_at=self.now,now=self.now,state="IDLE",exposure="FLAT_VERIFIED")
        with self.assertRaises(r.LifecycleHold):
            r.decide(self.buy,observed_at=self.now-16,now=self.now,state="IDLE",exposure="FLAT_VERIFIED")

    def test_persistent_entry_claim_blocks_replay_and_unknown_ack(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with r.ReviewJournal(p,create=True) as j:
                self.assertEqual(self.claim(j).action,"NEW_LONG_REVIEW")
                self.assertEqual(j.state,"ENTRY_CLAIMED")
            with r.ReviewJournal(p) as j:
                self.assertEqual(j.state,"ENTRY_CLAIMED")
                with self.assertRaises(r.LifecycleHold):self.claim(j)
                with self.assertRaises(Exception):j.record_entry_ack_review({"status":"err"})
                self.assertEqual(j.state,"ENTRY_CLAIMED")
            with r.ReviewJournal(p) as j:self.assertEqual(j.state,"ENTRY_CLAIMED")

    def test_exact_ack_is_not_live_evidence_and_exit_claim_persists(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with r.ReviewJournal(p,create=True) as j:
                self.claim(j);j.record_entry_ack_review(self.ack)
                self.assertEqual(j.state,"WATCHING")
                with self.assertRaises(r.LifecycleHold):j.claim_model_exit_review(
                    signal=self.sell,observed_at=self.now,now=self.now,observer=lambda *_:"FLAT_RECONCILE")
                obs=Mock(return_value="PROTECTED_BRACKET_OBSERVED")
                out=j.claim_model_exit_review(signal=self.sell,observed_at=self.now,now=self.now,observer=obs)
                self.assertEqual(out.action,"MODEL_EXIT_REVIEW")
                obs.assert_called_once_with(j.attempt,j.response)
                self.assertFalse(out.may_trade or out.may_close)
            with r.ReviewJournal(p) as j:
                self.assertEqual(j.state,"EXIT_CLAIMED")
                with self.assertRaises(r.LifecycleHold):j.claim_model_exit_review(
                    signal=self.sell,observed_at=self.now,now=self.now,observer=obs)

    def test_no_claim_when_unflat_or_invalid_wire(self):
        with TemporaryDirectory() as tmp,r.ReviewJournal(self.path(tmp),create=True) as j:
            for a,f in ((self.action,lambda:False),({**self.action,"grouping":"na"},lambda:True)):
                with self.assertRaises(Exception):j.claim_entry_review(signal=self.buy,observed_at=self.now,
                    now=self.now,plan=self.p,action=a,flat_check=f)
                self.assertEqual(j.state,"IDLE")

    def fixtures(self):
        start=self.now*1000; end=start+120000
        children=[]
        for i,s in enumerate(self.bundle.orders[1:]):
            t=s["order_type"]["trigger"]
            children.append({"status":"order","order":{"status":"filled" if i==0 else "siblingFilledCanceled",
                "statusTimestamp":end-500,"order":{"oid":102+i,"cloid":s["cloid"],"timestamp":start+1000,
                "coin":"SOL","side":"A","reduceOnly":True,"isTrigger":True,
                "orderType":"Take Profit Market" if i==0 else "Stop Market","origSz":s["sz"],"sz":"0",
                "triggerPx":t["triggerPx"],"limitPx":s["limit_px"]}}})
        qty=self.p.quantity
        fills=[{"coin":"SOL","oid":101,"tid":1,"time":start+1000,"sz":qty,"px":"59.77",
                "startPosition":"0","side":"B","dir":"Open Long"},
               {"coin":"SOL","oid":102,"tid":2,"time":end-500,"sz":qty,"px":self.p.take,
                "startPosition":qty,"side":"A","dir":"Close Long"}]
        flat=({"assetPositions":[]},[],[])
        return dict(now=end//1000,children=children,fills=fills,before=flat,after=flat,end_ms=end)

    def test_exact_protective_exit_retires_but_same_bar_cannot_reopen(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with r.ReviewJournal(p,create=True) as j:
                self.claim(j);j.record_entry_ack_review(self.ack)
                proof=j.reconcile_protective_exit_review(**self.fixtures())
                self.assertEqual(proof.result,"TAKE_PROFIT_FILL_VERIFIED")
                self.assertEqual(j.state,"IDLE")
            with r.ReviewJournal(p) as j:
                self.assertEqual(j.state,"IDLE")
                with self.assertRaises(r.LifecycleHold):self.claim(j)
                nxt=self.now+86400
                signal=replace(self.buy,daily_bar_utc="2026-12-21")
                plan=trial.build_plan(mid="59.8",decimals=2,asset=0,manifest="a"*64,now=nxt,request_id="c"*32)
                j.claim_entry_review(signal=signal,observed_at=nxt,now=nxt,plan=plan,
                    action=wire(plan),flat_check=lambda:True)
                self.assertEqual(j.state,"ENTRY_CLAIMED")

    def test_unrelated_or_partial_close_cannot_retire(self):
        with TemporaryDirectory() as tmp,r.ReviewJournal(self.path(tmp),create=True) as j:
            self.claim(j);j.record_entry_ack_review(self.ack)
            f=self.fixtures();f["fills"][1]["sz"]="0.01"
            with self.assertRaises(exits.ExitHold):j.reconcile_protective_exit_review(**f)
            self.assertEqual(j.state,"WATCHING")
            f=self.fixtures();f["fills"][1]["oid"]=999
            for child in f["children"]:child["order"]["status"]="reduceOnlyCanceled"
            with self.assertRaises(exits.ExitHold):j.reconcile_protective_exit_review(**f)
            self.assertEqual(j.state,"WATCHING")

    def test_multi_day_protective_evidence_does_not_weaken_supervised_window(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with r.ReviewJournal(p,create=True) as j:
                self.claim(j);j.record_entry_ack_review(self.ack)
                f=self.fixtures();delta=3*86400*1000
                f["end_ms"]+=delta;f["now"]+=delta//1000
                f["fills"][1]["time"]+=delta
                for c in f["children"]:c["order"]["statusTimestamp"]+=delta
                args={k:v for k,v in f.items() if k!="now"}
                with self.assertRaises(exits.ExitHold):
                    exits.reconcile(j.attempt,j.response,**args)
                self.assertEqual(j.reconcile_protective_exit_review(**f).result,"TAKE_PROFIT_FILL_VERIFIED")
            with r.ReviewJournal(p) as j:
                self.assertEqual(j.state,"IDLE")
                self.assertEqual(j.last_bar,"2026-12-23")

    def test_daily_bound_rejects_late_evidence_and_unrelated_close(self):
        with TemporaryDirectory() as tmp,r.ReviewJournal(self.path(tmp),create=True) as j:
            self.claim(j);j.record_entry_ack_review(self.ack)
            f=self.fixtures();delta=8*86400*1000
            f["end_ms"]+=delta;f["now"]+=delta//1000
            f["fills"][1]["time"]+=delta
            for c in f["children"]:c["order"]["statusTimestamp"]+=delta
            with self.assertRaises(exits.ExitHold):j.reconcile_protective_exit_review(**f)
            self.assertEqual(j.state,"WATCHING")

    def test_observer_uses_exact_preserved_bundle_and_ack(self):
        with TemporaryDirectory() as tmp,r.ReviewJournal(self.path(tmp),create=True) as j:
            self.claim(j);j.record_entry_ack_review(self.ack)
            with patch.object(trial,"load_local_agent") as key,patch.object(trial,"_post") as send:
                obs=Mock(return_value="PROTECTED_BRACKET_OBSERVED")
                self.assertEqual(r.observe_owned(j.attempt,j.response,observe=obs,budget=nullcontext),
                                 "PROTECTED_BRACKET_OBSERVED")
                key.assert_not_called();send.assert_not_called();obs.assert_called_once()

    def test_halt_persists_and_no_retry(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with r.ReviewJournal(p,create=True) as j:
                self.claim(j);j.halt("UNKNOWN_ACK")
            with r.ReviewJournal(p) as j:
                self.assertEqual(j.state,"HALTED")
                with self.assertRaises(r.LifecycleHold):self.claim(j)

    def test_no_silent_reinitialize_and_exclusive_lock(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with self.assertRaises(FileNotFoundError):r.ReviewJournal(p)
            with r.ReviewJournal(p,create=True):
                with self.assertRaises(BlockingIOError):r.ReviewJournal(p)
                with self.assertRaises(FileExistsError):r.ReviewJournal(p,create=True)

    def test_corrupted_or_extra_record_holds(self):
        with TemporaryDirectory() as tmp:
            p=self.path(tmp)
            with r.ReviewJournal(p,create=True) as j:self.claim(j)
            record=p/"00000002.json"; original=record.read_bytes()
            record.write_bytes(original.replace(b'ENTRY_REVIEW_CLAIMED',b'ENTRY_ACK_OBSERVED'))
            with self.assertRaises(r.LifecycleHold):r.ReviewJournal(p)
            record.write_bytes(original);(p/"00000004.json").write_text("{}")
            with self.assertRaises(r.LifecycleHold):r.ReviewJournal(p)

if __name__=="__main__":unittest.main()
