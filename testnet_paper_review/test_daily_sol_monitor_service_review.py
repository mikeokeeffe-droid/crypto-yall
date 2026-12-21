"""Offline-only coordinator/monitor tests; no real key, order or alerts."""
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import daily_sol_monitor_service_review as m
from testnet_paper_review import daily_sol_execution_service_review as e
from testnet_paper_review import daily_sol_lifecycle_review as l
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import test_daily_sol_lifecycle_review as fixtures
from testnet_paper_review import test_daily_sol_close_evidence_review as close_fixtures
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LifecycleTests();self.f.setUp()
        self.now=self.f.now
        self.safe=m.Observation("FLAT_VERIFIED","a"*64,"IDLE")
        self.url="https://hc-ping.com/11111111-2222-3333-4444-555555555555"
        self.forbidden=("b"*64,"c"*64)

    def monitor_path(self,tmp):
        p=Path(tmp)/m.MONITOR.name;p.mkdir(mode=0o700);return p

    def init(self,p):
        with m.MonitorLedger(p,initialize=True):pass

    def record(self,p,observation,now=None):
        now=now or self.now
        with m.MonitorLedger(p) as j:
            j.begin(now);r=j.finish(observation,now)
            j.delivered(r,"FAILURE_REPORTED" if r.incident else
                        "SUCCESS_REPORTED" if r.outcome in m.SAFE else "PENDING_NO_HEARTBEAT",now)
            return r

    def test_monitor_cli_release_hold_never_reads_credentials(self):
        with patch.object(m,"_credential") as credential, patch.object(m,"run_once") as run:
            self.assertEqual(m.main(["--monitor-once"]),2)
            credential.assert_not_called();run.assert_not_called()

    def test_successful_run_binds_delivery_to_admission(self):
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp);self.init(p)
            alert=Mock(return_value="SUCCESS_REPORTED")
            receipt=m.run_once(monitor_path=p,observe=lambda _:self.safe,
                alert=alert,clock=lambda:self.now,mono=lambda:0)
            alert.assert_called_once_with(receipt)
            with m.MonitorLedger(p) as j:
                self.assertEqual(j.admission_review(now=self.now,head="a"*64,state="IDLE"),receipt)

    def test_receipt_requires_same_cycle_confirmed_delivery_and_matching_head(self):
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp);self.init(p)
            with m.MonitorLedger(p) as j:
                j.begin(self.now);r=j.finish(self.safe,self.now)
                with self.assertRaises(m.MonitorHold):
                    j.admission_review(now=self.now,head="a"*64,state="IDLE")
                j.delivered(r,"SUCCESS_REPORTED",self.now)
                self.assertEqual(j.admission_review(now=self.now,head="a"*64,state="IDLE"),r)
                for head,now,state in (("d"*64,self.now,"IDLE"),("a"*64,self.now+46,"IDLE"),
                                       ("a"*64,self.now,"WATCHING")):
                    with self.assertRaises(m.MonitorHold):j.admission_review(now=now,head=head,state=state)

    def test_fault_latches_and_future_flat_cannot_clear(self):
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp);self.init(p)
            self.record(p,self.safe)
            first=self.record(p,m.Observation("MISSING_PROTECTION_OR_FOREIGN_EXPOSURE","a"*64,"WATCHING"),self.now+15)
            self.assertIsNotNone(first.incident)
            later=self.record(p,self.safe,self.now+30)
            self.assertEqual(later.incident,first.incident)
            with m.MonitorLedger(p) as j:
                with self.assertRaises(m.MonitorHold):j.admission_review(now=self.now+30,head="a"*64,state="IDLE")

    def test_interrupted_monitor_and_failed_alert_latch(self):
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp);self.init(p)
            with m.MonitorLedger(p) as j:j.begin(self.now);j.finish(self.safe,self.now)
            r=self.record(p,self.safe,self.now+10)
            self.assertEqual(r.incident,"INTERRUPTED_MONITOR")
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp);self.init(p)
            with self.assertRaises(m.MonitorHold):
                m.run_once(monitor_path=p,observe=lambda _:self.safe,
                           alert=Mock(side_effect=TimeoutError),clock=lambda:self.now,mono=lambda:0)
            with m.MonitorLedger(p) as j:self.assertEqual(j.view()[1],"ALERT_FAILED")

    def test_bounded_transition_no_success_receipt_then_latch(self):
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp);self.init(p);self.record(p,self.safe)
            transient=m.Observation(m.TRANSIENT,None,None)
            r=self.record(p,transient,self.now+15)
            self.assertIsNone(r.incident);self.assertEqual(r.outcome,m.TRANSIENT)
            with m.MonitorLedger(p) as j:
                with self.assertRaises(m.MonitorHold):j.admission_review(now=self.now+15,head="a"*64,state="IDLE")
            r=self.record(p,transient,self.now+76)
            self.assertEqual(r.incident,"UNKNOWN_ACK")

    def test_no_silent_init_and_exclusive_monitor_lock(self):
        with TemporaryDirectory() as tmp:
            p=self.monitor_path(tmp)
            with self.assertRaises(FileNotFoundError):m.MonitorLedger(p)
            with m.MonitorLedger(p,initialize=True):
                with self.assertRaises(BlockingIOError):m.MonitorLedger(p)

    def test_heartbeat_only_same_safe_or_failure_and_distinct_destination(self):
        conn=Mock();conn.getresponse.return_value.status=200
        safe=m.MonitorReceipt("FLAT_VERIFIED",None,self.now,"a"*64,"IDLE")
        kwargs=dict(url=self.url,forbidden_digests=self.forbidden,connection_factory=lambda:conn,clock=lambda:self.now)
        self.assertEqual(m.deliver(safe,**kwargs),"SUCCESS_REPORTED")
        self.assertFalse(conn.request.call_args.args[1].endswith("/fail"))
        self.assertEqual(m.deliver(replace(safe,incident="READ_FAILED"),**kwargs),"FAILURE_REPORTED")
        self.assertTrue(conn.request.call_args.args[1].endswith("/fail"))
        used=conn.request.call_count
        self.assertEqual(m.deliver(replace(safe,outcome=m.TRANSIENT),**kwargs),"PENDING_NO_HEARTBEAT")
        self.assertEqual(conn.request.call_count,used)
        with self.assertRaises(m.MonitorHold):
            m.deliver(safe,**(kwargs|{"forbidden_digests":(hashlib.sha256(self.url.encode()).hexdigest(),"c"*64)}))
        with self.assertRaises(m.MonitorHold):m.deliver(safe,**(kwargs|{"clock":lambda:self.now+11}))
        self.assertEqual(conn.request.call_count,used)

    def test_observer_flat_pending_and_owned_monitor_no_mutation(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/l.STATE_NAME
            with l.ReviewJournal(path,create=True):pass
            self.assertEqual(m.observe_journal(path,flat=lambda:True).outcome,"FLAT_VERIFIED")
            with l.ReviewJournal(path) as j:
                self.assertEqual(m.observe_journal(path,flat=lambda:True).outcome,m.TRANSIENT)
                self.f.claim(j)
            self.assertEqual(m.observe_journal(path,flat=lambda:True).outcome,m.TRANSIENT)
            with l.ReviewJournal(path) as j:j.record_entry_ack_review(self.f.ack)
            self.assertEqual(m.observe_journal(path,owned=lambda *_:"PROTECTED_BRACKET_OBSERVED").outcome,
                             "PROTECTED_BRACKET_OBSERVED")
            with l.ReviewJournal(path) as j:self.assertEqual(j.state,"WATCHING")

    def test_flat_two_public_snapshots(self):
        f=Mock(side_effect=[{"assetPositions":[]},[],[]]*2)
        self.assertTrue(m._flat_twice(fetch=f,budget=nullcontext))
        self.assertEqual(f.call_count,6)


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.f=fixtures.LifecycleTests();self.f.setUp();self.now=self.f.now

    def gate(self,**kw):
        return m.MonitorReceipt("FLAT_VERIFIED" if kw["state"]=="IDLE" else "PROTECTED_BRACKET_OBSERVED",
             None,kw["now"],kw["head"],kw["state"])

    def entry_args(self):
        return dict(signal=self.f.buy,observed_at=self.now,manifest="a"*64,gate=self.gate,
             snapshot=lambda:(self.f.p.reference,self.f.p.decimals,self.f.p.asset),wire=wire,
             observer=lambda *_:"PROTECTED_BRACKET_OBSERVED",clock=lambda:self.now,
             budget=nullcontext,request_id=lambda:self.f.p.request_id)

    def test_entry_claim_precedes_fake_transport_and_no_duplicate(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(Path(tmp)/l.STATE_NAME,create=True) as j:
            def transport(kind,action,identity):
                self.assertEqual(j.state,"ENTRY_CLAIMED")
                self.assertEqual(kind,"ENTRY");self.assertEqual(identity,j.attempt["approval_sha256"])
                return self.f.ack
            send=Mock(side_effect=transport)
            args=self.entry_args()|{"transport":send}
            self.assertEqual(e.fake_cycle(j,**args).outcome,"PROTECTED_ENTRY_REVIEW_OBSERVED")
            self.assertEqual(e.fake_cycle(j,**args).outcome,"KEEP_PROTECTED_LONG")
            send.assert_called_once()

    def test_unknown_ack_no_retry_after_restart(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/l.STATE_NAME;send=Mock(side_effect=TimeoutError)
            args=self.entry_args()|{"transport":send}
            with l.ReviewJournal(path,create=True) as j:
                self.assertEqual(e.fake_cycle(j,**args).outcome,"HOLD_ENTRY_ACK_UNKNOWN_NO_RETRY")
            with l.ReviewJournal(path) as j:
                self.assertEqual(e.fake_cycle(j,**args).outcome,"HOLD_UNKNOWN_NO_RETRY")
            send.assert_called_once()

    def test_stale_monitor_never_calls_transport(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(Path(tmp)/l.STATE_NAME,create=True) as j:
            send=Mock()
            with self.assertRaises(e.CoordinatorHold):
                e.fake_cycle(j,**(self.entry_args()|{"transport":send,"gate":lambda **kw:
                    replace(self.gate(**kw),observed_at_s=self.now-46)}))
            send.assert_not_called();self.assertEqual(j.state,"IDLE")

    def test_complete_fake_model_exit_persisted_before_send(self):
        f=close_fixtures.CloseTests();f.setUp()
        with TemporaryDirectory() as tmp,l.ReviewJournal(Path(tmp)/l.STATE_NAME,create=True) as j:
            self.f.claim(j);j.record_entry_ack_review(self.f.ack)
            signal=replace(self.f.sell,daily_bar_utc=f.bar)
            # Fake transport returns ACK; collection advances fixture time
            # enough to observe its full fill, as in the actual timed trial.
            t=[f.close_now]
            def send(kind,action,identity):
                self.assertEqual(j.state,"MODEL_WIRE_CLAIMED")
                self.assertEqual(kind,"MODEL_CLOSE");self.assertEqual(action,f.action)
                t[0]=f.evidence["end_ms"]/1000
                return f.close_ack
            proof,evidence=f.collector()[0]
            args=self.entry_args()|dict(signal=signal,observed_at=f.close_now,
                clock=lambda:t[0],quote=lambda:(f.intent.reference,f.p.decimals,f.p.asset),
                transport=send,collect=lambda *a,**kw:(proof,evidence))
            self.assertEqual(e.fake_cycle(j,**args).outcome,"EXACT_MODEL_EXIT_REVIEW_VERIFIED")
            self.assertEqual(j.state,"IDLE")
            self.assertEqual(j.last_bar,f.bar)

if __name__=="__main__":unittest.main()
