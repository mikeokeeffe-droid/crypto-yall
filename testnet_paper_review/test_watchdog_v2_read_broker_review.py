"""Offline fixed egress protocol, TLS mocks, and real observer integration."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import threading
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_read_broker_review as broker
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review import testnet_daily_readonly_preflight as public
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
from testnet_paper_review.testnet_durable_watchdog_cycle import CycleReceipt, run_cycle
from testnet_paper_review.watchdog_incident_ledger import WatchdogLedger


FLAT_STATE = {"assetPositions": [], "marginSummary": {"accountValue": "42"}}


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.challenge = ipc._Challenge("a"*64, "b"*64, 3)
        self.clock = 10.0
        self.fetch = Mock(side_effect=lambda kind, deadline: deepcopy(FLAT_STATE) if kind == "clearinghouseState" else [])
        self.session = broker._BrokerSession(self.challenge, fetch=self.fetch, clock=lambda: self.clock)
        self.exchange = Mock(side_effect=self.session.handle)
        self.reader = broker._BrokerReader(self.challenge, exchange=self.exchange)
        p = patch.object(socket, "socket", side_effect=AssertionError("real network forbidden"))
        p.start()
        self.addCleanup(p.stop)

    def request(self, i=0, **changes):
        return ipc._dump(dict(broker._request(self.challenge, i), **changes))

    def test_exact_six_reads_and_seventh_refused(self):
        self.assertEqual(self.reader.index, 0)
        for kind in broker.KINDS:
            self.reader(kind)
        self.assertTrue(self.session.complete)
        self.assertEqual([x.args[0] for x in self.fetch.call_args_list], list(broker.KINDS))
        with self.assertRaises(broker.BrokerHold):
            self.reader("clearinghouseState")
        with self.assertRaises(broker.BrokerHold):
            self.session.handle(self.request())
        self.assertEqual(self.fetch.call_count, 6)

    def test_request_cannot_supply_url_account_or_order_payload(self):
        for fields in ({"url": "https://example.invalid/exchange"}, {"user": "other"},
                       {"kind": "order"}, {"kind": "allMids"}, {"index": 1},
                       {"kind": "openOrders"}, {"signature": "data"}):
            with self.subTest(fields=fields):
                session = broker._BrokerSession(self.challenge, fetch=self.fetch, clock=lambda:self.clock)
                with self.assertRaises(broker.BrokerHold):
                    session.handle(self.request(**fields))
                with self.assertRaises(broker.BrokerHold):
                    session.handle(self.request())
        self.fetch.assert_not_called()

    def test_request_replay_and_wrong_invocation_fail_closed(self):
        self.reader(broker.KINDS[0])
        with self.assertRaises(broker.BrokerHold):
            self.session.handle(self.request(0))
        self.fetch.assert_called_once()
        for field in ("nonce", "binding_id", "sequence"):
            session = broker._BrokerSession(self.challenge, fetch=self.fetch, clock=lambda:self.clock)
            with self.assertRaises(broker.BrokerHold):
                session.handle(self.request(**{field: 4 if field=="sequence" else "f"*64}))
        self.fetch.assert_called_once()

    def test_wrong_observer_kind_never_reaches_broker(self):
        with self.assertRaises(broker.BrokerHold):
            self.reader("openOrders")
        self.exchange.assert_not_called()
        self.fetch.assert_not_called()

    def test_response_replay_rejected_before_use(self):
        response = self.session.handle(self.request())
        self.exchange.side_effect = None
        self.exchange.return_value = response
        self.reader(broker.KINDS[0])
        with self.assertRaises(broker.BrokerHold):
            self.reader(broker.KINDS[1])

    def test_wrong_reply_binding_and_malformed_payload(self):
        valid = json.loads(self.session.handle(self.request()))
        for changes in ({"nonce": "e"*64}, {"sequence": 4}, {"kind": "openOrders"},
                        {"value": []}, {"value": {"assetPositions": []}}, {"extra": 1}):
            reader = broker._BrokerReader(self.challenge,
                exchange=lambda raw: ipc._dump(dict(valid, **changes)))
            with self.subTest(changes=changes), self.assertRaises(broker.BrokerHold):
                reader(broker.KINDS[0])

    def test_invalid_noncanonical_or_oversized_request_rejected(self):
        for raw in (b'{"version":1,"version":1}', self.request()+b" ", b"x"*385, b"[]"):
            session = broker._BrokerSession(self.challenge, fetch=self.fetch, clock=lambda:self.clock)
            with self.subTest(raw=raw[:20]), self.assertRaises(broker.BrokerHold):
                session.handle(raw)
        self.fetch.assert_not_called()

    def test_broker_deadline_before_read_or_after_read_rejected(self):
        self.clock += broker.MAX_SECONDS
        with self.assertRaises(broker.BrokerHold):
            self.session.handle(self.request())
        self.fetch.assert_not_called()
        def late(kind, deadline):
            self.clock += broker.MAX_SECONDS
            return deepcopy(FLAT_STATE)
        self.fetch.side_effect = late
        session = broker._BrokerSession(self.challenge, fetch=self.fetch, clock=lambda:self.clock)
        with self.assertRaises(broker.BrokerHold):
            session.handle(self.request())
        self.fetch.assert_called_once()
        self.assertFalse(session.complete)

    def test_oversized_response_and_error_never_retry_or_disclose(self):
        self.fetch.return_value = None
        self.fetch.side_effect = lambda *a: dict(FLAT_STATE, padding="x"*broker.MAX_RESPONSE)
        with self.assertRaises(broker.BrokerHold):
            self.session.handle(self.request())
        with self.assertRaises(broker.BrokerHold):
            self.session.handle(self.request())
        self.fetch.assert_called_once()
        session = broker._BrokerSession(self.challenge, fetch=self.fetch, clock=lambda:self.clock)
        self.fetch.side_effect = RuntimeError("private account fixture")
        with self.assertRaises(broker.BrokerHold) as err:
            session.handle(self.request())
        self.assertNotIn("private account fixture", str(err.exception))

    def test_six_framed_messages_and_bounded_framing(self):
        stream = BytesIO(b"".join(self.request(i)+b"\n" for i in range(6)))
        out = BytesIO()
        broker._serve_six(stream, out, self.session)
        self.assertTrue(self.session.complete)
        out.seek(0)
        for i, kind in enumerate(broker.KINDS):
            doc = json.loads(broker._read_frame(out, broker.MAX_RESPONSE))
            self.assertEqual((doc["index"], doc["kind"]), (i, kind))
        self.assertEqual(out.read(), b"")
        for data in (b"", b"x", b"x"*(broker.MAX_REQUEST+1)+b"\n"):
            with self.assertRaises(broker.BrokerHold):
                broker._read_frame(BytesIO(data), broker.MAX_REQUEST)

    def test_real_local_duplex_pipe_six_messages(self):
        root = str(Path(__file__).resolve().parents[1])
        child_code = ("import sys; sys.path.insert(0,"+repr(root)+"); "
            "from testnet_paper_review import watchdog_v2_read_broker_review as b; "
            "from testnet_paper_review import watchdog_v2_sandbox_launcher_review as i; "
            "c=i._Challenge('a'*64,'b'*64,3); "
            "r=b._BrokerReader(c,exchange=lambda q:b._pipe_exchange(sys.stdin.buffer,sys.stdout.buffer,q)); "
            "[r(k) for k in b.KINDS]; raise SystemExit(0 if r.index==6 else 2)")
        child = subprocess.Popen((sys.executable,"-I","-B","-c",child_code),
            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
        errors=[]
        def serve():
            try:
                broker._serve_six(child.stdout,child.stdin,self.session)
            except BaseException as exc:
                errors.append(exc)
        thread = threading.Thread(target=serve,daemon=True)
        try:
            thread.start()
            thread.join(3)
            self.assertFalse(thread.is_alive(),"offline IPC did not complete")
            self.assertFalse(errors)
            self.assertEqual(child.wait(timeout=2),0)
            self.assertTrue(self.session.complete)
            self.assertEqual(self.fetch.call_count,6)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)
            thread.join(1)
            child.stdin.close()
            child.stdout.close()

    def test_real_readonly_observer_and_durable_cycle_with_broker(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp)/"ledger"
            ledger.mkdir(mode=0o700)
            evidence = Path(tmp)/"evidence"
            evidence.mkdir()
            with WatchdogLedger(ledger, initialize=True):
                pass
            journal = Mock()
            journal.__enter__ = Mock(return_value=Mock(view=Mock(return_value={"frozen":False,"claim":None})))
            journal.__exit__ = Mock(return_value=False)
            rescue = Mock()
            rescue.__enter__ = Mock(return_value=Mock(view=Mock(return_value=None)))
            rescue.__exit__ = Mock(return_value=False)
            def inspect():
                return inspect_one_shot_exposure(reader=self.reader,
                    journal_factory=lambda *a, **k: journal, emergency_factory=lambda *a, **k: rescue,
                    clock=lambda: 0, evidence_root=evidence)
            result = run_cycle(ledger, inspect=inspect, clock=lambda:0)
            self.assertEqual(result, CycleReceipt("FLAT", None, False))
            self.assertEqual(self.reader.index, 6)
            self.assertTrue(self.session.complete)
            with WatchdogLedger(ledger) as actual:
                self.assertEqual(actual.view(), (0,None))

    def test_foreign_exposure_is_not_a_good_receipt(self):
        self.fetch.side_effect = lambda kind, deadline: {"assetPositions":[{"position":{"coin":"SOL","szi":"1"}}],"marginSummary":{}} if kind=="clearinghouseState" else []
        with TemporaryDirectory() as tmp:
            journal = Mock()
            journal.__enter__ = Mock(return_value=Mock(view=Mock(return_value={"frozen":False,"claim":None})))
            journal.__exit__ = Mock(return_value=False)
            rescue = Mock()
            rescue.__enter__ = Mock(return_value=Mock(view=Mock(return_value=None)))
            rescue.__exit__ = Mock(return_value=False)
            result = inspect_one_shot_exposure(reader=self.reader,
                journal_factory=lambda *a, **k: journal, emergency_factory=lambda *a, **k: rescue,
                clock=lambda:0, evidence_root=Path(tmp))
            self.assertEqual(result.position_count, 1)
            self.assertTrue(result.needs_operator)
            self.assertFalse(result.may_trade)
            self.assertFalse(result.may_close)


class TLSAndHoldTests(unittest.TestCase):
    def dns(self, ip, *, family=socket.AF_INET):
        return (family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip,443) if family==socket.AF_INET else (ip,443,0,0))

    def test_only_public_dns_addresses(self):
        self.assertEqual(broker._public_addresses([self.dns("1.1.1.1")]), ((socket.AF_INET,("1.1.1.1",443)),))
        for ip in ("127.0.0.1", "10.0.0.1", "192.168.1.3", "169.254.169.254", "100.64.0.1", "224.0.0.1", "192.0.2.1"):
            with self.subTest(ip=ip), self.assertRaises(broker.BrokerHold):
                broker._public_addresses([self.dns("1.1.1.1"), self.dns(ip)])
        for ip in ("::1", "::ffff:1.1.1.1", "fe80::1", "fc00::1", "ff02::1", "2002:0101:0101::"):
            with self.subTest(ip=ip), self.assertRaises(broker.BrokerHold):
                broker._public_addresses([self.dns(ip, family=socket.AF_INET6)])

    def test_fixed_tls_sni_numeric_connect_and_no_fallback(self):
        context = Mock()
        raw = Mock()
        wrapped = context.wrap_socket.return_value
        with patch.object(broker, "REVIEW_HOLD", False), patch.object(broker.ssl, "SSLContext", return_value=context), \
             patch.object(broker.socket, "getaddrinfo", return_value=[self.dns("1.1.1.1"),self.dns("8.8.8.8")]) as dns, \
             patch.object(broker.socket, "socket", return_value=raw) as connect:
            conn = broker._PinnedInfoConnection(18, clock=lambda:10)
            conn.connect()
            dns.assert_called_once_with(broker.HOST,443,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
            connect.assert_called_once_with(socket.AF_INET,socket.SOCK_STREAM,socket.IPPROTO_TCP)
            raw.connect.assert_called_once_with(("1.1.1.1",443))
            context.wrap_socket.assert_called_once_with(raw,server_hostname=broker.HOST)
            context.load_verify_locations.assert_called_once_with(cafile=broker.CA_FILE)
            self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
            self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(context.check_hostname)
            self.assertIs(conn.sock,wrapped)
            conn.close()

    def test_failed_connection_is_not_retried_on_other_dns_address(self):
        raw=Mock()
        raw.connect.side_effect=TimeoutError("fixture failure")
        with patch.object(broker,"REVIEW_HOLD",False), patch.object(broker.ssl,"SSLContext",return_value=Mock()), \
             patch.object(broker.socket,"getaddrinfo",return_value=[self.dns("1.1.1.1"),self.dns("8.8.8.8")]), \
             patch.object(broker.socket,"socket",return_value=raw) as sock:
            conn=broker._PinnedInfoConnection(18,clock=lambda:10)
            with self.assertRaises(TimeoutError):
                conn.connect()
            sock.assert_called_once()
            raw.close.assert_called_once()

    def test_rejected_dns_never_creates_socket(self):
        with patch.object(broker, "REVIEW_HOLD", False), patch.object(broker.ssl, "SSLContext", return_value=Mock()), \
             patch.object(broker.socket, "getaddrinfo", return_value=[self.dns("127.0.0.1")]), \
             patch.object(broker.socket, "socket") as sock:
            conn = broker._PinnedInfoConnection(18, clock=lambda:10)
            with self.assertRaises(broker.BrokerHold):
                conn.connect()
            sock.assert_not_called()

    def test_real_fixed_reader_request_is_only_post_info_and_pinned_account(self):
        connection = Mock()
        response = connection.getresponse.return_value
        response.status = 200
        response.getheader.return_value = None
        response.read.return_value = b'[]'
        with patch.object(broker, "REVIEW_HOLD", False), patch.object(broker, "_PinnedInfoConnection", return_value=connection):
            self.assertEqual(broker._fixed_fetch("openOrders", 18), [])
            args, kw = connection.request.call_args
            self.assertEqual(args, ("POST", "/info"))
            self.assertEqual(kw["body"], public.query_body("openOrders"))
            self.assertEqual(json.loads(kw["body"])["user"], public.EXPECTED_ACCOUNT)
            response.status = 302
            with self.assertRaises(public.ReadOnlyError):
                broker._fixed_fetch("openOrders",18)
            self.assertEqual(connection.request.call_count, 2)

    def test_held_entrypoints_do_not_access_network_or_state(self):
        with patch.object(broker.public, "fetch_public_info") as fetch, patch.object(broker.monitor,"_verify_existing_ledger") as ledger, \
             patch.object(broker.socket,"getaddrinfo") as dns:
            with self.assertRaises(broker.BrokerHold):
                broker._fixed_fetch("openOrders",18)
            with self.assertRaises(broker.BrokerHold):
                broker._held_broker_session(Mock())
            with self.assertRaises(broker.BrokerHold):
                broker._held_observer_over_broker(Mock(), input_stream=BytesIO(),output_stream=BytesIO())
            self.assertEqual(broker.main(),2)
            fetch.assert_not_called()
            ledger.assert_not_called()
            dns.assert_not_called()


if __name__ == "__main__":
    unittest.main()
