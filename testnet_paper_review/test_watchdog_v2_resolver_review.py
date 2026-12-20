"""Offline resolver framing, freshness and role-specific rotation coverage."""
import json
import socket
import struct
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins
from testnet_paper_review import watchdog_v2_resolver_review as resolver
from testnet_paper_review import watchdog_v2_service_launcher_review as svc


def response(*addresses,flags=resolver.DNS|resolver.NETWORK,name="alias.example.org"):
    return json.dumps({"parameters":{"addresses":[{"family":2,"address":a,"ifindex":2} for a in addresses],
        "name":name,"flags":flags}}).encode("ascii")+b"\0"


class ResolverTests(unittest.TestCase):
    def setUp(self):
        for target in ("socket.socket","socket.getaddrinfo","subprocess.Popen"):
            p=patch(target,side_effect=AssertionError("real execution forbidden"))
            p.start()
            self.addCleanup(p.stop)

    def test_exact_fixed_role_dns_request(self):
        for role,host in pins.HOSTS.items():
            value=json.loads(resolver._request(role)[:-1])
            self.assertEqual(value["method"],resolver.METHOD)
            self.assertEqual(value["parameters"],{"name":host,"family":socket.AF_INET,"flags":resolver.FLAGS})
        with self.assertRaises(resolver.ResolverHold):
            resolver._request("example.org")

    def test_rotation_across_invocations_and_same_host(self):
        wire=Mock(side_effect=[response([1,1,1,1]),response([8,8,8,8])])
        first=resolver._resolve("broker",wire=wire,clock=lambda:10)
        second=resolver._resolve("broker",wire=wire,clock=lambda:20)
        self.assertEqual(first.hostname,second.hostname)
        self.assertNotEqual(first.address,second.address)
        self.assertEqual(resolver._address(second,"broker",clock=lambda:21),"8.8.8.8")
        self.assertEqual(wire.call_count,2)

    def test_all_answer_addresses_must_be_public(self):
        for bad in ([127,0,0,1],[10,0,0,1],[169,254,169,254],[224,0,0,1],
                    [192,0,2,1],[256,0,0,0],[True,1,1,1],[1,1,1]):
            with self.subTest(bad=bad),self.assertRaises(resolver.ResolverHold):
                resolver._answers(response([1,1,1,1],bad))

    def test_dns_origin_must_be_network_not_cache_or_local(self):
        for flags in (0,1,1|1<<20,1|1<<19,1|1<<23|1<<20,1<<23|2,1|1<<23|1<<25):
            with self.assertRaises(resolver.ResolverHold):
                resolver._answers(response([1,1,1,1],flags=flags))
        self.assertEqual(resolver._answers(response([1,1,1,1],flags=1|1<<23|1<<9)),("1.1.1.1",))

    def test_bad_frames_duplicates_and_unexpected_reply(self):
        good=response([1,1,1,1])
        for raw in (b"",good[:-1],good+b"\0",b"x"*8193,b'{"error":"x"}\0',
                    b'{"parameters":{},"parameters":{}}\0',response(name="x"),
                    response(*([[1,1,1,1]]*17)),response([1,1,1,1],name="bad name")):
            with self.assertRaises(resolver.ResolverHold):
                resolver._answers(raw)

    def test_unknown_family_and_scope_rejected(self):
        for update in ({"family":10},{"ifindex":-1},{"x":1}):
            doc=json.loads(response([1,1,1,1])[:-1])
            doc["parameters"]["addresses"][0].update(update)
            with self.assertRaises(resolver.ResolverHold):
                resolver._answers(json.dumps(doc).encode()+b"\0")

    def test_stale_misbound_and_future_lease_rejected(self):
        lease=resolver._Lease("broker",pins.HOSTS["broker"],"1.1.1.1",10)
        for role,now in (("heartbeat",10),("broker",15),("broker",9)):
            with self.assertRaises(resolver.ResolverHold):
                resolver._address(lease,role,clock=lambda:now)
        wrong=resolver._Lease("broker","example.org","1.1.1.1",10)
        with self.assertRaises(resolver.ResolverHold):
            resolver._address(wrong,"broker",clock=lambda:11)

    def test_slow_resolution_fails_closed(self):
        ticks=iter([10,14])
        with self.assertRaises(resolver.ResolverHold):
            resolver._resolve("broker",wire=lambda *a:response([1,1,1,1]),clock=lambda:next(ticks))

    def test_local_socket_only_and_peer_identity(self):
        wire=resolver._request("broker")
        conn=Mock()
        conn.__enter__=Mock(return_value=conn)
        conn.__exit__=Mock(return_value=False)
        conn.getsockopt.return_value=struct.pack("3i",200,101,101)
        conn.recv.side_effect=[response([1,1,1,1])[:12],response([1,1,1,1])[12:]]
        with patch.object(resolver,"REVIEW_HOLD",False),patch.object(resolver.os,"geteuid",return_value=0),patch.object(resolver.pwd,"getpwnam",return_value=Mock(pw_uid=101)),patch.object(resolver,"_socket_identity",return_value=(1,2,101,3,4)),patch.object(resolver.socket,"socket",return_value=conn) as create,patch.object(resolver,"_left",return_value=1):
            self.assertEqual(resolver._held_wire(wire,100),response([1,1,1,1]))
            create.assert_called_once_with(socket.AF_UNIX,socket.SOCK_STREAM)
            conn.connect.assert_called_once_with(str(resolver.SOCKET))
            conn.sendall.assert_called_once_with(wire)
            conn.getsockopt.return_value=struct.pack("3i",200,999,999)
            with self.assertRaises(resolver.ResolverHold):
                resolver._held_wire(wire,100)

    def test_socket_replacement_fails_before_request(self):
        conn=Mock()
        conn.__enter__=Mock(return_value=conn)
        conn.__exit__=Mock(return_value=False)
        conn.getsockopt.return_value=struct.pack("3i",200,101,101)
        with patch.object(resolver,"REVIEW_HOLD",False),patch.object(resolver.os,"geteuid",return_value=0),patch.object(resolver.pwd,"getpwnam",return_value=Mock(pw_uid=101)),patch.object(resolver,"_socket_identity",side_effect=[(1,2),(1,3)]),patch.object(resolver.socket,"socket",return_value=conn),patch.object(resolver,"_left",return_value=1):
            with self.assertRaises(resolver.ResolverHold):
                resolver._held_wire(resolver._request("broker"),100)
            conn.sendall.assert_not_called()

    def test_role_lease_selected_into_exact_unit_allowlist(self):
        import time
        context=Mock()
        get=Mock(side_effect=lambda role:resolver._Lease(role,pins.HOSTS[role],"1.1.1.1" if role=="broker" else "8.8.8.8",time.monotonic()))
        services=svc._Services(context=context,endpoints=pins.HOSTS,resolve=get)
        with patch.object(svc,"REVIEW_HOLD",False),patch.object(svc.os,"geteuid",return_value=0),patch.object(svc.pwd,"getpwnam",side_effect=KeyError),patch.object(svc.subprocess,"Popen",return_value=Mock()) as spawn:
            services.spawn("broker")
            first=spawn.call_args.args[0]
            services.spawn("heartbeat")
            second=spawn.call_args.args[0]
            self.assertIn("IPAddressAllow=1.1.1.1/32",first)
            self.assertIn("IPAddressAllow=8.8.8.8/32",second)
            self.assertNotIn("IPAddressAllow=1.1.1.1/32",second)
            with self.assertRaises(svc.ServiceHold):
                services.spawn("broker")
        self.assertEqual(get.call_count,2)

    def test_same_address_collision_and_resolver_error_no_fallback(self):
        import time
        get=Mock(side_effect=lambda role:resolver._Lease(role,pins.HOSTS[role],"1.1.1.1",time.monotonic()))
        services=svc._Services(context=Mock(),endpoints=pins.HOSTS,resolve=get)
        with patch.object(svc,"REVIEW_HOLD",False),patch.object(svc.os,"geteuid",return_value=0),patch.object(svc.pwd,"getpwnam",side_effect=KeyError),patch.object(svc.subprocess,"Popen",return_value=Mock()) as spawn:
            services.spawn("broker")
            with self.assertRaises(svc.ServiceHold):
                services.spawn("heartbeat")
            spawn.assert_called_once()
            failed=svc._Services(context=Mock(),endpoints=pins.HOSTS,resolve=Mock(side_effect=resolver.ResolverHold("fixture")))
            with self.assertRaises(resolver.ResolverHold):
                failed.spawn("broker")
            spawn.assert_called_once()

    def test_entrypoints_held(self):
        with self.assertRaises(resolver.ResolverHold):
            resolver._held_resolve("broker")
        self.assertEqual(resolver.main(),2)


if __name__=="__main__":
    unittest.main()
