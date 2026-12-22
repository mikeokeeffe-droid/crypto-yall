"""Offline scheduler integration; real durable journal/transport, fixture wire."""
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import daily_sol_sender_service_review as c
from testnet_paper_review import daily_sol_lifecycle_review as l
from testnet_paper_review import daily_sol_signed_transport_review as t
from testnet_paper_review import daily_sol_monitor_service_review as m
from testnet_paper_review import test_daily_sol_signed_transport_review as fixture
from testnet_paper_review import test_daily_sol_close_evidence_review as close_fixture
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.TransportTests();self.f.setUp()
        self.now=self.f.now;self.signal=self.f.f.buy;self.temp=TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=self.f.f.path(self.temp.name)
        with l.ReviewJournal(self.path,create=True):pass
        self.ledger=t.TransportLedger(self.f.transport_path(self.temp.name),initialize=True)
        self.addCleanup(self.ledger.__exit__,None,None,None)
        self.args=self.f.inputs()
        self.gate=Mock(side_effect=lambda j,now:self.f.receipt(j,now))
        self.snapshot=Mock(side_effect=self.unlocked_snapshot)
        self.dispatch=Mock(side_effect=lambda j,ledger,r:t._send_claimed(j,ledger,r,**self.args))
        self.observer=Mock(return_value="PROTECTED_BRACKET_OBSERVED")
        self.quote=Mock(return_value=("58.123",2,0))

    def unlocked_snapshot(self):
        with l.ReviewJournal(self.path):pass
        return ("59.8",2,0)

    def read_model(self):
        with l.ReviewJournal(self.path):pass
        return self.signal,self.now

    def cycle(self,**changes):
        args=dict(read_model=self.read_model,manifest="a"*64,gate=self.gate,
                  dispatch=self.dispatch,snapshot=self.snapshot,wire=wire,
                  observer=self.observer,quote=self.quote,clock=lambda:self.now,
                  budget=nullcontext,request_id=lambda:"b"*32)
        return c._coordinate(self.path,self.ledger,**(args|changes))

    def test_idle_without_new_buy_no_market_or_key(self):
        for sig in (self.f.f.flat,self.f.f.sell,self.f.f.hold):
            self.signal=sig
            self.assertEqual(self.cycle().outcome,"STAY_FLAT_NO_NEW_BUY")
        self.snapshot.assert_not_called();self.dispatch.assert_not_called()
        self.args["wallet_loader"].assert_not_called()

    def test_real_journal_and_transport_ledger_buy_only_once(self):
        self.assertEqual(self.cycle().outcome,"ENTRY_ACK_OBSERVED_AWAIT_MONITOR")
        self.assertEqual(self.snapshot.call_count,2);self.dispatch.assert_called_once()
        self.args["post"].assert_called_once()
        with l.ReviewJournal(self.path) as j:self.assertEqual(j.state,"WATCHING")
        self.assertEqual(self.cycle().outcome,"KEEP_PROTECTED_LONG")
        self.dispatch.assert_called_once()

    def test_unknown_post_never_retried_after_restart(self):
        self.args=self.f.inputs(post=Mock(side_effect=TimeoutError))
        self.assertEqual(self.cycle().outcome,"HOLD_ENTRY_SEND_OR_ACK_UNKNOWN_NO_RETRY")
        self.assertEqual(self.cycle().outcome,"HOLD_UNKNOWN_NO_RETRY")
        self.args["post"].assert_called_once();self.dispatch.assert_called_once()

    def test_gate_failure_no_claim(self):
        for bad in (lambda j,now:replace(self.f.receipt(j,now),observed_at_s=now-46),
                    lambda j,now:replace(self.f.receipt(j,now),incident="READ_FAILED"),
                    lambda j,now:replace(self.f.receipt(j,now),journal_head="a"*64)):
            with self.assertRaises(c.SchedulerHold):self.cycle(gate=bad)
        with l.ReviewJournal(self.path) as j:self.assertEqual(j.state,"IDLE")
        self.dispatch.assert_not_called()

    def test_state_changes_during_reads_no_send(self):
        def changed():
            with l.ReviewJournal(self.path) as j:
                if j.state=="IDLE":self.f.f.claim(j)
            return ("59.8",2,0)
        with self.assertRaises(c.SchedulerHold):self.cycle(snapshot=changed)
        self.dispatch.assert_not_called()

    def test_signal_expiration_during_preflight_no_claim(self):
        def slow():
            self.now+=8
            return ("59.8",2,0)
        with self.assertRaises(l.LifecycleHold):
            self.cycle(snapshot=slow,read_model=lambda:(self.signal,self.f.now))
        with l.ReviewJournal(self.path) as j:self.assertEqual(j.state,"IDLE")
        self.dispatch.assert_not_called()

    def test_exact_model_exit_wires_reduce_only_and_does_not_repeat(self):
        self.cycle()
        f=close_fixture.CloseTests();f.setUp()
        self.now=f.close_now
        self.signal=replace(self.f.f.sell,daily_bar_utc=f.bar)
        self.args=self.f.inputs(post=Mock(return_value=f.close_ack),clock=lambda:self.now)
        out=self.cycle()
        self.assertEqual(out.outcome,"CLOSE_ACK_OBSERVED_AWAIT_TERMINAL_PROOF")
        order=self.args["post"].call_args.args[0]["action"]["orders"][0]
        self.assertIs(order["r"],True);self.assertIs(order["b"],False)
        self.assertEqual(order["t"],{"limit":{"tif":"Ioc"}})
        self.assertEqual(self.ledger.db.execute("SELECT kind,acknowledged FROM attempts ORDER BY nonce").fetchall(),
                         [("ENTRY",1),("MODEL_CLOSE",1)])
        self.now+=2
        evidence=f.evidence|{"timed_history":f.evidence["fills"],"recent_history":f.evidence["fills"]}
        self.assertEqual(self.cycle(collect=lambda *a,**k:(f.prove(),evidence)).outcome,
                         "DAILY_MODEL_REDUCE_ONLY_CLOSE_FILL_VERIFIED")
        with l.ReviewJournal(self.path) as j:self.assertEqual(j.state,"IDLE")
        self.args["post"].assert_called_once()

    def test_protective_exit_reconciles_without_model_and_no_same_bar_entry(self):
        self.cycle();self.now+=120
        self.observer.return_value="FLAT_RECONCILE"
        e=self.f.f.fixtures();e.pop("now")
        from testnet_paper_review import supervised_trial_exit_review as exits
        def collect(a,r,**kw):
            with l.ReviewJournal(self.path):pass
            proof=exits.reconcile_daily_protective(a,r,**e)
            return proof,e|{"timed_history":e["fills"],"recent_history":e["fills"]}
        read=Mock(side_effect=RuntimeError)
        self.assertEqual(self.cycle(collect=collect,read_model=read).state,"IDLE")
        read.assert_not_called()
        self.assertEqual(self.cycle().outcome,"STAY_FLAT_NO_NEW_BUY")
        self.dispatch.assert_called_once()

    def test_hold_before_state_and_key_access(self):
        with patch.object(t,"TransportLedger") as ledger:
            with self.assertRaises(c.SchedulerHold):
                c.operational_cycle(manifest="a"*64,monitor_assignment={})
            ledger.assert_not_called()


if __name__=="__main__":unittest.main()
