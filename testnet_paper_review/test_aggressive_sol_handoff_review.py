"""Offline Daily handoff and independent-check tests, no real network."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from testnet_paper_review import aggressive_sol_handoff_review as h
from testnet_paper_review import daily_sol_lifecycle_review as daily
from testnet_paper_review import daily_sol_signed_transport_review as signed
from testnet_paper_review import daily_sol_monitor_service_review as mon
from testnet_paper_review.deployment import commission_aggressive_monitor_check as check
from testnet_paper_review import test_daily_sol_lifecycle_review as fixture

class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory();self.addCleanup(tmp.cleanup);self.p=Path(tmp.name)
        self.j=self.p/daily.STATE_NAME;self.t=self.p/signed.STATE_NAME;self.m=self.p/mon.MONITOR.name
        self.t.mkdir(mode=0o700);self.m.mkdir(mode=0o700)
        self.now=1798025240
        with daily.ReviewJournal(self.j,create=True) as j,mon.MonitorLedger(self.m,initialize=True) as m:
            m.begin(self.now)
            r=m.finish(mon.Observation("FLAT_VERIFIED",mon._head(j),"IDLE"),self.now)
            m.delivered(r,"SUCCESS_REPORTED",self.now)
        with signed.TransportLedger(self.t,initialize=True):pass
        self.assignment={"scope":"DAILY_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1","monitor_only":True,
            "journal_identity":mon._identity(self.j,directory=True),
            "monitor_identity":mon._identity(self.m,directory=True),
            "database_identity":mon._identity(self.m/"monitor.sqlite3",directory=False)}
        self.release={"scope":"DAILY_SOL_VIRTUAL_TESTNET_AUTOMATION_V1",
            "journal_identity":self.assignment["journal_identity"],
            "transport_identity":mon._identity(self.t,directory=True),
            "transport_db_identity":mon._identity(self.t/"transport.sqlite3",directory=False),
            "monitor_assignment_sha256":hashlib.sha256(self.raw(self.assignment)).hexdigest()}

    @staticmethod
    def raw(value):return json.dumps(value,sort_keys=True).encode()

    def verify(self,**changes):
        release=self.raw(self.release)
        kwargs=dict(release_raw=release,approval_raw=hashlib.sha256(release).hexdigest().encode(),
            assignment_raw=self.raw(self.assignment),journal=self.j,transport=self.t,monitor_path=self.m,
            clock=lambda:self.now)
        return h.verify(**(kwargs|changes))

    def test_previous_idle_handoff_no_write_and_empty_nonce_floor(self):
        db=self.t/"transport.sqlite3";before=db.read_bytes()
        out=self.verify()
        self.assertEqual(out["result"],"DAILY_HANDOFF_FLAT_VERIFIED")
        self.assertEqual((out["transport_count"],out["nonce_floor"]),(0,0))
        self.assertFalse(out["may_trade"] or out["may_close"])
        self.assertEqual(db.read_bytes(),before)
        self.assertEqual(set(p.name for p in self.j.iterdir()),{"00000001.json"})

    def test_prior_nonce_floor_and_unresolved_transport_hold(self):
        with signed.TransportLedger(self.t) as ledger:
            c=signed.WireClaim("a"*64,"ENTRY","b"*64,"c"*64,self.now*1000,self.now*1000+10000)
            ledger.claim(c)
            with self.assertRaises(h.HandoffHold):self.verify()
            ledger.db.execute("UPDATE attempts SET acknowledged=1,response=? WHERE identity=?",(b'{}',c.identity))
        proof=self.verify()
        self.assertEqual((proof["transport_count"],proof["nonce_floor"]),(1,c.nonce_ms))

    def test_previous_gate_and_assignment_must_be_fresh_and_exact(self):
        for changes in ({"approval_raw":b"bad"},{"assignment_raw":b"{}"}):
            with self.assertRaises(h.HandoffHold):self.verify(**changes)
        with self.assertRaises(signed.TransportHold):self.verify(clock=lambda:self.now+46)
        self.release["transport_identity"]=[1,2]
        with self.assertRaises(h.HandoffHold):self.verify()

    def test_previous_inflight_journal_prevents_handoff(self):
        f=fixture.LifecycleTests();f.setUp()
        with daily.ReviewJournal(self.j) as j:f.claim(j)
        with self.assertRaises(h.HandoffHold):self.verify()

    def test_distinct_check_has_fixed_destination_and_no_real_network(self):
        url="https://hc-ping.com/11111111-2222-3333-4444-555555555555"
        digest=hashlib.sha256(url.encode()).hexdigest()
        with self.assertRaises(ValueError):check.validate_url(url,("a"*64,"b"*64,digest))
        with self.assertRaises(ValueError):check.validate_url("https://example.com/"+url.rsplit("/",1)[1],("a"*64,"b"*64,"c"*64))
        path=check.validate_url(url,("a"*64,"b"*64,"c"*64))
        conn=Mock();conn.getresponse.return_value.status=200
        check.ping(path,failed=True,connection_factory=lambda:conn)
        self.assertEqual(conn.request.call_args.args,("POST",path+"/fail"))
        conn.close.assert_called_once()

    def test_hidden_input_corrects_wrong_url_and_redacts_http_failure(self):
        old="https://hc-ping.com/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
        new="https://hc-ping.com/bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
        forbidden=(hashlib.sha256(old.encode()).hexdigest(),"b"*64,"c"*64)
        reader=Mock(side_effect=["https://healthchecks.io/checks/",old,new+"/"])
        url,path=check.read_new_url(forbidden,read=reader)
        self.assertEqual(url,new)
        self.assertEqual(path,new.removeprefix("https://hc-ping.com"))
        self.assertEqual(reader.call_count,3)
        conn=Mock();conn.getresponse.return_value.status=404
        with self.assertRaisesRegex(check.AlertHold,"404") as error:
            check.ping(path,failed=False,connection_factory=lambda:conn)
        self.assertNotIn(path,str(error.exception))
        conn.close.assert_called_once()

if __name__=="__main__":unittest.main()
