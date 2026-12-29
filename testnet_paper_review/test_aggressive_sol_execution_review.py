"""Aggressive-only pilot tests. All transport/alert calls are injected fixtures."""
from contextlib import nullcontext
from dataclasses import asdict,replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import copy
import unittest
from unittest.mock import Mock,patch

from testnet_paper_review import aggressive_sol_signal_review as model
from testnet_paper_review import aggressive_sol_lifecycle_review as lifecycle
from testnet_paper_review import aggressive_sol_close_evidence_review as close
from testnet_paper_review import aggressive_sol_monitor_service_review as monitor
from testnet_paper_review import aggressive_sol_signed_transport_review as signed
from testnet_paper_review import aggressive_sol_sender_service_review as sender
from testnet_paper_review import aggressive_sol_risk_review as risk
from testnet_paper_review import daily_sol_lifecycle_review as daily
from testnet_paper_review import daily_sol_monitor_service_review as daily_monitor
from testnet_paper_review import daily_sol_signed_transport_review as daily_signed
from testnet_paper_review import supervised_sol_testnet_trial as trial
from testnet_paper_review import supervised_trial_exit_review as exits
from testnet_paper_review import test_daily_sol_lifecycle_review as fixture
from testnet_paper_review.test_supervised_sol_testnet_trial import wire


def signal(now,previous=0,last=1,**kwargs):
    bar=model.completed_bar_ms(now)
    action={(0,1):"buy",(1,1):"hold_long",(1,0):"sell_exit",(0,0):"flat"}[(previous,last)]
    return replace(model.Observation("SOL-USD","SOL","aggressive","30m",bar-model.STEP_MS,bar,
         action,previous,last,59.8,.4,.38,False,0,False),**kwargs)


class AggressiveTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.LifecycleTests();self.f.setUp()
        self.now=self.f.now
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.path=self.root/lifecycle.STATE_NAME
        self.transport=self.root/signed.STATE_NAME;self.transport.mkdir(mode=0o700)
        self.monitor=self.root/monitor.MONITOR.name;self.monitor.mkdir(mode=0o700)
        with lifecycle.ReviewJournal(self.path,create=True):pass
        with monitor.MonitorLedger(self.monitor,initialize=True):pass
        self.ledger=signed.TransportLedger(self.transport,initialize=True)
        self.addCleanup(self.ledger.__exit__,None,None,None)
        self.sig=signal(self.now)
        self.read=Mock(side_effect=lambda:(self.sig,self.now))
        self.snapshot=Mock(return_value=("59.8",2,0))
        self.gate=Mock(side_effect=lambda j,now:self.receipt(j))
        self.obs=Mock(return_value="PROTECTED_BRACKET_OBSERVED")
        self.wallet=Mock(return_value=SimpleNamespace(address=trial.AGENT_ADDRESS))
        self.sign=Mock(return_value={"r":"fixture","s":"fixture","v":27})
        self.post=Mock(return_value=self.f.ack)
        self.dispatch=Mock(side_effect=lambda j,l,r:signed._send_claimed(j,l,r,
             wallet_loader=self.wallet,sign=self.sign,post=self.post,clock=lambda:self.now,wire=wire,budget=nullcontext))

    def receipt(self,j):
        return monitor.MonitorReceipt("FLAT_VERIFIED" if j.state=="IDLE" else "PROTECTED_BRACKET_OBSERVED",
                   None,self.now,monitor._head(j),j.state)

    def simulated_risk_day(self,*,clock):
        end=int(clock()*1000);start=risk.utc_start(end)
        with lifecycle.ReviewJournal(self.path) as j:
            rows=[copy.deepcopy(f) for e in j._events if e["kind"] in risk.TERMINAL
                  for f in e["payload"]["evidence"]["fills"] if f["time"]>=start]
        return risk.DayEvidence(start,end,rows,copy.deepcopy(rows),[])

    def cycle(self,**kwargs):
        args=dict(read_model=self.read,manifest="a"*64,gate=self.gate,dispatch=self.dispatch,
                  snapshot=self.snapshot,wire=wire,observer=self.obs,quote=lambda:("58.123",2,0),
                  clock=lambda:self.now,budget=nullcontext,request_id=lambda:"b"*32,
                  risk_reader=self.simulated_risk_day)
        return sender._coordinate(self.path,self.ledger,**(args|kwargs))

    def current(self):
        with lifecycle.ReviewJournal(self.path) as j:return j.state

    def test_new_and_existing_long_are_not_interchangeable(self):
        for s in (signal(self.now,1,1),signal(self.now,1,1,pyramid_count=1,fresh_pyramid_hint=True),
                  signal(self.now,1,0),signal(self.now,0,0)):
            self.sig=s
            self.assertEqual(self.cycle().outcome,"STAY_FLAT_NO_NEW_BUY")
        self.snapshot.assert_not_called();self.wallet.assert_not_called()

    def test_stale_wrong_strategy_coin_direction_or_disallowed_flags(self):
        for patch_fields in ({"mode":"intraday"},{"interval":"1h"},{"ticker":"BTC-USD"},{"coin":"BTC"},
                {"allows_short":True},{"signal":-1},{"may_trade":True},{"may_close":True},
                {"bar_close_ms":self.sig.bar_close_ms-model.STEP_MS},{"bar_open_ms":1},
                {"action":"hold_long"},{"pyramid_count":1},{"atr":float("nan")}):
            self.sig=signal(self.now,**patch_fields)
            with self.subTest(patch_fields=patch_fields),self.assertRaises(model.SignalHold):self.cycle()
        self.sig=signal(self.now)
        with self.assertRaises(model.SignalHold):self.cycle(read_model=lambda:(self.sig,self.now-16))
        self.wallet.assert_not_called();self.assertEqual(self.current(),"IDLE")

    def test_keyless_scan_adapter_validates_actual_receipt_shape(self):
        raw={"scope":model.original.SCOPE,"mode":"aggressive","observed_at_ms":self.now*1000,
             "bar_close_ms":self.sig.bar_close_ms,"observations":[asdict(self.sig)],"held":[],
             "may_trade":False,"may_close":False,"result":"REVIEW_COMPLETE"}
        read=Mock(return_value=raw)
        self.assertEqual(model.fresh_model(scan=read,verify=lambda:True,clock=lambda:self.now),(self.sig,self.now))
        read.assert_called_once_with("aggressive",tickers=("SOL-USD",))
        for bad in (dict(raw,held=[{}]),dict(raw,mode="intraday"),dict(raw,observations=[]),dict(raw,may_trade=True)):
            with self.assertRaises(model.SignalHold):
                model.fresh_model(scan=lambda *a,**k:bad,verify=lambda:True,clock=lambda:self.now)

    def test_fresh_entry_is_claimed_before_key_and_never_pyramids(self):
        def load():
            self.assertEqual(self.ledger.db.execute("SELECT kind,acknowledged FROM attempts").fetchone(),("ENTRY",0))
            return SimpleNamespace(address=trial.AGENT_ADDRESS)
        self.wallet.side_effect=load
        self.assertEqual(self.cycle().outcome,"ENTRY_ACK_OBSERVED_AWAIT_MONITOR")
        self.assertEqual(self.current(),"WATCHING")
        self.sig=signal(self.now,1,1,pyramid_count=2,fresh_pyramid_hint=True)
        self.assertEqual(self.cycle().outcome,"KEEP_PROTECTED_LONG")
        self.post.assert_called_once()
        order=self.post.call_args.args[0]["action"]
        self.assertEqual(order["grouping"],"normalTpsl")
        self.assertEqual([o["r"] for o in order["orders"]],[False,True,True])
        self.assertFalse(self.sign.call_args.args[-1])
        self.assertLessEqual(float(self.f.p.notional),20)

    def test_unknown_submission_never_replayed(self):
        self.post.side_effect=TimeoutError
        self.assertEqual(self.cycle().outcome,"HOLD_ENTRY_SEND_OR_ACK_UNKNOWN_NO_RETRY")
        self.assertEqual(self.current(),"ENTRY_CLAIMED")
        self.assertEqual(self.cycle().outcome,"HOLD_UNKNOWN_NO_RETRY")
        self.post.assert_called_once()

    def test_old_daily_receipt_and_failed_monitor_do_not_admit(self):
        for gate in (lambda j,now:daily_monitor.MonitorReceipt("FLAT_VERIFIED",None,now,monitor._head(j),"IDLE"),
                     lambda j,now:replace(self.receipt(j),incident="READ_FAILED"),
                     lambda j,now:replace(self.receipt(j),observed_at_s=now-46)):
            with self.assertRaises(sender.SchedulerHold):self.cycle(gate=gate)
        self.assertEqual(self.current(),"IDLE");self.post.assert_not_called()

    def test_strategy_state_and_monitor_ledgers_cannot_be_substituted(self):
        daily_path=self.root/daily.STATE_NAME
        with daily.ReviewJournal(daily_path,create=True) as j:
            with self.assertRaises(signed.TransportHold):
                signed._send_claimed(j,self.ledger,None,wallet_loader=self.wallet,sign=self.sign,post=self.post,
                    clock=lambda:self.now,wire=wire,budget=nullcontext)
        with self.assertRaises(lifecycle.LifecycleHold):lifecycle.ReviewJournal(daily_path)
        with self.assertRaises(daily.LifecycleHold):daily.ReviewJournal(self.path)
        with self.assertRaises(signed.TransportHold):signed.TransportLedger(self.root/daily_signed.STATE_NAME)
        with self.assertRaises(monitor.MonitorHold):monitor.MonitorLedger(self.root/daily_monitor.MONITOR.name)
        self.wallet.assert_not_called()

    def test_monitor_ledger_admits_only_actual_matching_delivered_snapshot(self):
        with lifecycle.ReviewJournal(self.path) as j:
            assignment={"scope":"AGGRESSIVE_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1","monitor_only":True,
                "journal_identity":monitor._identity(self.path,directory=True),
                "monitor_identity":monitor._identity(self.monitor,directory=True),
                "database_identity":monitor._identity(self.monitor/"monitor.sqlite3",directory=False)}
            with monitor.MonitorLedger(self.monitor) as db:
                db.begin(self.now);r=db.finish(monitor.Observation("FLAT_VERIFIED",monitor._head(j),"IDLE"),self.now)
                with self.assertRaises(signed.TransportHold):signed.read_monitor_gate(j,now=self.now,assignment=assignment,path=self.monitor)
                db.delivered(r,"SUCCESS_REPORTED",self.now)
            self.assertEqual(signed.read_monitor_gate(j,now=self.now,assignment=assignment,path=self.monitor),r)
            with self.assertRaises(signed.TransportHold):signed.read_monitor_gate(j,now=self.now+46,assignment=assignment,path=self.monitor)
            with self.assertRaises(signed.TransportHold):signed.read_monitor_gate(j,now=self.now,assignment=dict(assignment,scope="DAILY_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1"),path=self.monitor)

    def test_protective_fill_reconciled_without_model_and_blocks_same_bar(self):
        self.cycle();self.now+=120
        self.obs.return_value="FLAT_RECONCILE"
        e=self.f.fixtures();e.pop("now")
        for f in e["fills"]:f.update(fee="0.01",feeToken="USDC")
        def collect(a,r,**kw):
            proof=exits.reconcile_daily_protective(a,r,**e)
            return proof,e|{"timed_history":e["fills"],"recent_history":e["fills"]}
        self.assertEqual(self.cycle(collect=collect,read_model=Mock(side_effect=RuntimeError)).state,"IDLE")
        self.assertEqual(self.cycle().outcome,"STAY_FLAT_NO_NEW_BUY")
        self.post.assert_called_once()
        # One genuinely later 30-minute BUY is eligible, not a calendar-day wait.
        self.now+=1800;self.sig=signal(self.now)
        # Unique request identity for the next legitimate entry, realistic ACK.
        new=trial.build_plan(mid="59.8",decimals=2,asset=0,manifest="a"*64,
                           now=self.now,request_id="c"*32)
        ack=copy.deepcopy(self.f.ack)
        ack["response"]["data"]["statuses"][0]["filled"]["cloid"]=trial._bundle(new).orders[0]["cloid"]
        self.post.return_value=ack
        self.assertEqual(self.cycle(request_id=lambda:"c"*32).outcome,"ENTRY_ACK_OBSERVED_AWAIT_MONITOR")
        self.assertEqual(self.post.call_count,2)

    def test_model_exit_on_next_30m_flat_even_if_exit_edge_missed(self):
        self.cycle()
        self.now+=1800;self.sig=signal(self.now,0,0)
        plan=self.f.p
        intent=close.build_close(plan,bar_close_ms=self.sig.bar_close_ms,reference="58.123",decimals=2,asset=0,now_ms=self.now*1000)
        self.post.return_value={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":104,"avgPx":"58.1","totalSz":plan.quantity,"cloid":intent.cloid}}]}}}
        rr=Mock(side_effect=RuntimeError)
        self.assertEqual(self.cycle(risk_reader=rr).outcome,"CLOSE_ACK_OBSERVED_AWAIT_TERMINAL_PROOF")
        rr.assert_not_called()
        order=self.post.call_args.args[0]["action"]["orders"][0]
        self.assertIs(order["r"],True);self.assertIs(order["b"],False)
        self.assertEqual(order["t"],{"limit":{"tif":"Ioc"}})
        self.now+=2;end=self.now*1000
        e=self.f.fixtures();e.pop("now");e["end_ms"]=end
        e["fills"][1].update(oid=104,time=end-500,px="58.1")
        for child in e["children"]:
            child["order"]["status"]="reduceOnlyCanceled";child["order"]["statusTimestamp"]=end-500
        status={"status":"order","order":{"status":"filled","statusTimestamp":end-500,"order":{
             "oid":104,"cloid":intent.cloid,"coin":"SOL","side":"A","reduceOnly":True,"isTrigger":False,
             "limitPx":intent.limit_floor,"origSz":plan.quantity,"sz":"0","timestamp":intent.nonce_ms+500}}}
        e["close_status"]=status
        def collect(a,r,**kw):
            proof=close.reconcile_model_close(a,r,**kw,**e)
            return proof,e|{"timed_history":e["fills"],"recent_history":e["fills"]}
        self.assertEqual(self.cycle(collect=collect).outcome,close.MODEL_RESULT)
        self.assertEqual(self.current(),"IDLE")
        self.assertEqual(self.ledger.db.execute("SELECT kind,acknowledged FROM attempts ORDER BY nonce").fetchall(),
                         [("ENTRY",1),("MODEL_CLOSE",1)])
        self.assertEqual(self.post.call_count,2)

    def test_at_bar_boundary_stale_receipt_cannot_claim(self):
        self.sig=signal(self.now)
        when=self.now
        self.now+=1800
        with self.assertRaises(model.SignalHold):self.cycle(read_model=lambda:(self.sig,when))
        self.assertEqual(self.current(),"IDLE");self.wallet.assert_not_called()

    def test_distinct_heartbeat_never_reuses_existing_daily(self):
        import hashlib
        url="https://hc-ping.com/11111111-2222-3333-4444-555555555555"
        daily_digest=hashlib.sha256(url.encode()).hexdigest()
        with self.assertRaises(monitor.MonitorHold):monitor._destination(url,("a"*64,"b"*64,daily_digest))
        self.assertEqual(monitor._destination(url,("a"*64,"b"*64,"c"*64)),"/11111111-2222-3333-4444-555555555555")

    def test_monitor_checks_actual_owned_state_and_latches_foreign_exposure(self):
        before=monitor.observe_journal(self.path,flat=lambda:True)
        self.assertEqual(before.outcome,"FLAT_VERIFIED")
        self.cycle()
        protected=monitor.observe_journal(self.path,owned=lambda *_:"PROTECTED_BRACKET_OBSERVED")
        self.assertEqual(protected.outcome,"PROTECTED_BRACKET_OBSERVED")
        fault=monitor.observe_journal(self.path,owned=lambda *_:"WRONG_EXPOSURE")
        self.assertEqual(fault.outcome,"MISSING_PROTECTION_OR_FOREIGN_EXPOSURE")
        with monitor.MonitorLedger(self.monitor) as db:
            db.begin(self.now);r=db.finish(fault,self.now)
            db.delivered(r,"FAILURE_REPORTED",self.now)
            self.assertIsNotNone(r.incident)
            db.begin(self.now+1);r=db.finish(protected,self.now+1)
            db.delivered(r,"FAILURE_REPORTED",self.now+1)
            self.assertIsNotNone(r.incident)

    def test_partial_model_exit_ack_never_retries(self):
        self.cycle();self.now+=1800;self.sig=signal(self.now,1,0)
        self.post.return_value={"status":"ok","response":{"type":"order","data":{"statuses":[
            {"filled":{"oid":104,"avgPx":"58.1","totalSz":"0.01"}}]}}}
        self.assertEqual(self.cycle().outcome,"HOLD_EXIT_CLAIM_OR_ACK_UNKNOWN_NO_RETRY")
        self.assertEqual(self.current(),"MODEL_WIRE_CLAIMED")
        self.assertEqual(self.cycle().outcome,"HOLD_UNKNOWN_NO_RETRY")
        self.assertEqual(self.post.call_count,2)

    def test_no_claim_when_public_preflight_outlives_fresh_receipt(self):
        self.sig=signal(self.now)
        old=self.now
        def snapshot():
            self.now+=8
            return ("59.8",2,0)
        with self.assertRaises((model.SignalHold,sender.SchedulerHold)):
            self.cycle(snapshot=snapshot,read_model=lambda:(self.sig,old))
        self.assertEqual(self.current(),"IDLE");self.post.assert_not_called()

    def test_actual_sdk_bracket_and_30m_close_wire_if_available(self):
        import importlib.metadata
        try:version=importlib.metadata.version("hyperliquid-python-sdk")
        except importlib.metadata.PackageNotFoundError:self.skipTest("local SDK absent; dedicated host test required")
        self.assertEqual(version,trial.SDK_VERSION_REVIEWED)
        self.assertEqual(trial._wire(self.f.p),wire(self.f.p))
        from hyperliquid.utils.signing import order_request_to_order_wire,order_wires_to_order_action
        from hyperliquid.utils.types import Cloid
        i=close.build_close(self.f.p,bar_close_ms=model.completed_bar_ms(self.now+1800),
                            reference="58.123",decimals=2,asset=0,now_ms=(self.now+1800)*1000)
        row={"coin":"SOL","is_buy":False,"sz":float(i.quantity),"limit_px":float(i.limit_floor),
             "reduce_only":True,"order_type":{"limit":{"tif":"Ioc"}},"cloid":Cloid.from_str(i.cloid)}
        expected=order_wires_to_order_action([order_request_to_order_wire(row,i.asset)],grouping="na")
        self.assertEqual(expected,close.close_wire(self.f.p,i))

    def test_all_operational_entry_points_held(self):
        with patch.object(signed,"load_service_agent") as key,patch.object(signed,"TransportLedger") as ledger:
            with self.assertRaises(signed.TransportHold):signed.send_claimed_testnet(None,None,None)
            with self.assertRaises(sender.SchedulerHold):sender.operational_cycle(manifest="a"*64,monitor_assignment={},read_model=self.read)
            with self.assertRaises(monitor.MonitorHold):monitor._service_once()
            key.assert_not_called();ledger.assert_not_called()


if __name__=="__main__":unittest.main()
