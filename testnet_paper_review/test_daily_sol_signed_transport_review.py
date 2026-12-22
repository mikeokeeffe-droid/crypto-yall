"""Offline-only transport/nonce/monitor gate tests. No real key or network."""
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import hashlib
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import daily_sol_signed_transport_review as t
from testnet_paper_review import daily_sol_lifecycle_review as l
from testnet_paper_review import daily_sol_monitor_service_review as m
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import test_daily_sol_lifecycle_review as lifecycle_f
from testnet_paper_review import test_daily_sol_close_evidence_review as close_f
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.f=lifecycle_f.LifecycleTests();self.f.setUp();self.now=self.f.now

    def transport_path(self,tmp):
        p=Path(tmp)/t.STATE_NAME;p.mkdir(mode=0o700);return p

    def receipt(self,j,now):
        return m.MonitorReceipt("FLAT_VERIFIED" if j.state=="IDLE" else "PROTECTED_BRACKET_OBSERVED",
                 None,now,m._head(j),j.state)

    def inputs(self,**changes):
        return dict(wallet_loader=Mock(return_value=SimpleNamespace(address=trial.AGENT_ADDRESS)),
                    sign=Mock(return_value={"r":"fixture","s":"fixture","v":27}),
                    post=Mock(return_value=self.f.ack),clock=lambda:self.now,wire=wire,budget=nullcontext)|changes

    def test_exact_claim_precedes_key_and_signature_response_and_ack(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j, \
                t.TransportLedger(self.transport_path(tmp),initialize=True) as ledger:
            r=self.receipt(j,self.now);self.f.claim(j)
            def load():
                row=ledger.db.execute("SELECT kind,nonce,acknowledged FROM attempts").fetchone()
                self.assertEqual(row,("ENTRY",self.now*1000,0))
                return SimpleNamespace(address=trial.AGENT_ADDRESS)
            args=self.inputs(wallet_loader=Mock(side_effect=load))
            c,response=t._send_claimed(j,ledger,r,**args)
            self.assertEqual(j.state,"WATCHING")
            self.assertEqual(c.identity,j.attempt["approval_sha256"])
            self.assertEqual(ledger.db.execute("SELECT acknowledged FROM attempts").fetchone(),(1,))
            signed=args["sign"].call_args.args
            self.assertIs(signed[-1],False);self.assertIsNone(signed[2])
            self.assertEqual(signed[3:5],(c.nonce_ms,c.expires_ms))
            self.assertEqual(args["post"].call_args.args[0]["action"],self.f.action)
            self.assertEqual(args["post"].call_args.args[0]["expiresAfter"],c.expires_ms)
            args["post"].assert_called_once()

    def test_unknown_post_is_consumed_across_process_restart(self):
        with TemporaryDirectory() as tmp:
            p=self.f.path(tmp);s=self.transport_path(tmp)
            args=self.inputs(post=Mock(side_effect=TimeoutError))
            with l.ReviewJournal(p,create=True) as j,t.TransportLedger(s,initialize=True) as ledger:
                r=self.receipt(j,self.now);self.f.claim(j)
                with self.assertRaises(TimeoutError):t._send_claimed(j,ledger,r,**args)
            with l.ReviewJournal(p) as j,t.TransportLedger(s) as ledger:
                self.assertEqual(j.state,"ENTRY_CLAIMED")
                with self.assertRaises(t.TransportHold):t._send_claimed(j,ledger,r,**args)
                self.assertEqual(ledger.db.execute("SELECT acknowledged,response FROM attempts").fetchone(),(0,None))
            args["post"].assert_called_once();args["wallet_loader"].assert_called_once()

    def test_stale_wrong_head_expired_and_unclaimed_never_load_key(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j,t.TransportLedger(self.transport_path(tmp),initialize=True) as ledger:
            r=self.receipt(j,self.now);args=self.inputs()
            with self.assertRaises(t.TransportHold):t._send_claimed(j,ledger,r,**args)
            self.f.claim(j)
            for x in (replace(r,journal_head="d"*64),replace(r,observed_at_s=self.now-46),replace(r,incident="READ_FAILED")):
                with self.assertRaises(t.TransportHold):t._send_claimed(j,ledger,x,**args)
            with self.assertRaises(Exception):t._send_claimed(j,ledger,replace(r,observed_at_s=self.now+61),**(args|{"clock":lambda:self.now+61}))
            args["wallet_loader"].assert_not_called()
            self.assertEqual(ledger.db.execute("SELECT count(*) FROM attempts").fetchone(),(0,))

    def test_rejected_ack_keeps_raw_response_and_no_retry(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j,t.TransportLedger(self.transport_path(tmp),initialize=True) as ledger:
            r=self.receipt(j,self.now);self.f.claim(j)
            args=self.inputs(post=Mock(return_value={"status":"err"}))
            with self.assertRaises(Exception):t._send_claimed(j,ledger,r,**args)
            self.assertEqual(j.state,"ENTRY_CLAIMED")
            self.assertEqual(ledger.db.execute("SELECT acknowledged FROM attempts").fetchone(),(0,))
            self.assertIsNotNone(ledger.db.execute("SELECT response FROM attempts").fetchone()[0])
            with self.assertRaises(t.TransportHold):t._send_claimed(j,ledger,r,**args)
            args["post"].assert_called_once()

    def test_exact_model_close_uses_claim_nonce_and_reduce_only(self):
        f=close_f.CloseTests();f.setUp()
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j,t.TransportLedger(self.transport_path(tmp),initialize=True) as ledger:
            self.f.claim(j);j.record_entry_ack_review(self.f.ack)
            signal=replace(self.f.sell,daily_bar_utc=f.bar)
            obs=lambda *_:"PROTECTED_BRACKET_OBSERVED"
            r=self.receipt(j,f.close_now)
            j.claim_model_exit_review(signal=signal,observed_at=f.close_now,now=f.close_now,observer=obs)
            intent,action=j.prepare_model_close_review(clock=lambda:f.close_now,observer=obs,
                        quote=lambda:(f.intent.reference,f.p.decimals,f.p.asset),budget=nullcontext)
            args=self.inputs(post=Mock(return_value=f.close_ack),clock=lambda:f.close_now)
            c,_=t._send_claimed(j,ledger,r,**args)
            self.assertEqual(c.kind,"MODEL_CLOSE")
            self.assertEqual(c.nonce_ms,intent.nonce_ms)
            self.assertEqual(j.state,"MODEL_CLOSE_ACK_OBSERVED")
            order=args["post"].call_args.args[0]["action"]["orders"][0]
            self.assertTrue(order["r"]);self.assertFalse(order["b"]);self.assertEqual(order["t"],{"limit":{"tif":"Ioc"}})

    def test_monitor_gate_actual_durable_delivered_receipt_and_latch(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j:
            p=Path(tmp)/m.MONITOR.name;p.mkdir(mode=0o700)
            with m.MonitorLedger(p,initialize=True) as ledger:
                ledger.begin(self.now)
                r=ledger.finish(m.Observation("FLAT_VERIFIED",m._head(j),"IDLE"),self.now)
                a={"scope":"DAILY_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1","monitor_only":True,
                   "journal_identity":m._identity(j.path,directory=True),
                   "monitor_identity":m._identity(p,directory=True),
                   "database_identity":m._identity(p/"monitor.sqlite3",directory=False)}
                with self.assertRaises(t.TransportHold):t.read_monitor_gate(j,now=self.now,assignment=a,path=p)
                ledger.delivered(r,"SUCCESS_REPORTED",self.now)
            db=p/"monitor.sqlite3";before=hashlib.sha256(db.read_bytes()).hexdigest()
            self.assertEqual(t.read_monitor_gate(j,now=self.now,assignment=a,path=p),r)
            self.assertEqual(hashlib.sha256(db.read_bytes()).hexdigest(),before)
            with self.assertRaises(t.TransportHold):t.read_monitor_gate(j,now=self.now+46,assignment=a,path=p)
            with m.MonitorLedger(p) as ledger:
                ledger.begin(self.now+1)
                r=ledger.finish(m.Observation("READ_FAILED",m._head(j),"IDLE"),self.now+1)
                ledger.delivered(r,"FAILURE_REPORTED",self.now+1)
            with self.assertRaises(t.TransportHold):t.read_monitor_gate(j,now=self.now+1,assignment=a,path=p)

    def test_real_transport_still_held_before_key_or_sdk(self):
        with patch.object(t,"load_service_agent") as load:
            with self.assertRaises(t.TransportHold):t.send_claimed_testnet(None,None,None)
            load.assert_not_called()

    def test_agent_loader_requires_exact_service_mount(self):
        with patch.dict(t.os.environ,{"CREDENTIALS_DIRECTORY":"/run/credentials/wrong.service"}),patch.object(t.os,"open") as op:
            with self.assertRaises(t.TransportHold):t.load_service_agent()
            op.assert_not_called()

    def test_wrong_wallet_blocks_signature_and_preserves_claim(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j,t.TransportLedger(self.transport_path(tmp),initialize=True) as ledger:
            r=self.receipt(j,self.now);self.f.claim(j)
            args=self.inputs(wallet_loader=Mock(return_value=SimpleNamespace(address=trial.TESTNET_ACCOUNT)))
            with self.assertRaises(t.TransportHold):t._send_claimed(j,ledger,r,**args)
            self.assertEqual(ledger.db.execute("SELECT acknowledged,response FROM attempts").fetchone(),(0,None))
            args["sign"].assert_not_called();args["post"].assert_not_called()

    def test_nonce_reuse_after_success_rejected(self):
        with TemporaryDirectory() as tmp,l.ReviewJournal(self.f.path(tmp),create=True) as j,t.TransportLedger(self.transport_path(tmp),initialize=True) as ledger:
            r=self.receipt(j,self.now);self.f.claim(j)
            c,_=t._send_claimed(j,ledger,r,**self.inputs())
            with self.assertRaises(t.TransportHold):ledger.claim(replace(c,identity="f"*64))
            with self.assertRaises(Exception):ledger.claim(replace(c,nonce_ms=c.nonce_ms+1))
            self.assertEqual(ledger.db.execute("SELECT count(*) FROM attempts").fetchone(),(1,))


if __name__=="__main__":unittest.main()
