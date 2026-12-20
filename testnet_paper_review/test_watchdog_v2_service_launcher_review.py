"""Offline launch/cleanup, endpoint pinning and policy tests. No systemd calls."""
import os
from pathlib import Path
import socket
import ssl
import subprocess
import unittest
from unittest.mock import Mock, patch

from testnet_paper_review import watchdog_v2_service_launcher_review as svc
from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins
from testnet_paper_review import watchdog_v2_resolver_review as resolver
import time
from testnet_paper_review import watchdog_v2_host_context_review as host
from testnet_paper_review import watchdog_v2_heartbeat_review as heartbeat
from testnet_paper_review import watchdog_v2_read_broker_review as broker
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc

PINS={"broker":"1.1.1.1","heartbeat":"8.8.8.8"}  # syntax fixtures, NOT real endpoints


def unit(role):
    return svc.PREFIX+role+"-"+"a"*24+".service"


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.patches=[]
        for target in ("subprocess.Popen","subprocess.run","socket.socket","socket.getaddrinfo"):
            patcher=patch(target,side_effect=AssertionError("real execution/network forbidden"))
            self.patches.append(patcher)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_numeric_public_only_and_distinct(self):
        self.assertEqual(pins.validate(PINS),PINS)
        self.assertEqual(pins.network("2606:4700:4700::1111"),"2606:4700:4700::1111/128")
        for value in ("localhost","127.0.0.1","10.0.0.1","169.254.169.254",
                      "192.0.2.1","224.0.0.1","::1","::ffff:1.1.1.1","fe80::1%eth0",
                      "1.1.1.1/32","2606:4700:4700:0:0:0:0:1111",None):
            with self.subTest(value=value),self.assertRaises(pins.PinHold):
                pins.numeric(value)
        with self.assertRaises(pins.PinHold):
            pins.validate({"broker":"1.1.1.1","heartbeat":"1.1.1.1"})

    def test_observer_has_no_network_or_credentials(self):
        args=svc._argv(unit("observer"))
        for prop in ("PrivateNetwork=yes","IPAddressDeny=any","RestrictAddressFamilies=AF_UNIX",
                     "BindReadOnlyPaths="+ipc.TRADING_STATE,"ReadWritePaths="+ipc.V2_STATE):
            self.assertIn(prop,args)
        self.assertFalse(any(a.startswith("IPAddressAllow=") for a in args))
        self.assertIn(ipc.TRADING_STATE+"/testnet-agent.key"," ".join(args))
        self.assertNotIn("LoadCredential="," ".join(args))
        with self.assertRaises(svc.ServiceHold):
            svc._argv(unit("observer"),"1.1.1.1")

    def test_two_network_roles_are_distinct_and_exactly_pinned(self):
        a,b=(svc._argv(unit(r),PINS[r]) for r in pins.ROLES)
        for args,role in ((a,"broker"),(b,"heartbeat")):
            self.assertIn("DynamicUser=yes",args)
            self.assertIn("IPAddressDeny=any",args)
            self.assertIn("IPAddressAllow="+PINS[role]+"/32",args)
            self.assertIn("RestrictAddressFamilies=AF_INET",args)
            self.assertFalse(any(x.startswith(("BindPaths=","BindReadOnlyPaths=","ReadWritePaths=","LoadCredential=")) for x in args))
            self.assertIn("-"+ipc.TRADING_STATE," ".join(args))
            self.assertIn("-"+ipc.V2_STATE," ".join(args))
        self.assertNotEqual(next(x for x in a if x.startswith("User=")),next(x for x in b if x.startswith("User=")))
        self.assertNotIn("hc-ping.com"," ".join(a))
        self.assertNotIn("api.hyperliquid"," ".join(b))

    def test_invalid_unit_never_constructed(self):
        for bad in ("testnet-readonly-watchdog.service","crypto-yall-v2-*.service",
                    unit("observer")+";touch",unit("unknown")):
            with self.assertRaises(svc.ServiceHold):
                svc._argv(bad)
        with self.assertRaises(pins.PinHold):
            svc._argv(unit("broker"),"1.1.1.1;exec")

    def test_pins_are_bound_to_authenticated_policy(self):
        policy={key:"fixture" for key in host.POLICY_FIELDS}
        policy.update(binding_id="b"*64,endpoint_hosts=pins.HOSTS)
        raw=host._canonical(policy)
        scope=host._VerifiedScope(host._digest(raw),"c"*64,"b"*64,200)
        self.assertEqual(svc._policy_hosts(raw,scope),pins.HOSTS)
        policy["endpoint_hosts"]={"broker":"example.org","heartbeat":"hc-ping.com"}
        with self.assertRaises(svc.ServiceHold):
            svc._policy_hosts(host._canonical(policy),scope)

    def test_held_entrypoints_do_not_spawn_or_stop(self):
        context=Mock()
        services=svc._Services(context=context,endpoints=pins.HOSTS,resolve=lambda role:resolver._Lease(role,pins.HOSTS[role],PINS[role],time.monotonic()))
        with self.assertRaises(svc.ServiceHold):
            services.spawn("broker")
        with self.assertRaises(svc.ServiceHold):
            svc._held_cycle()
        with self.assertRaises(svc.ServiceHold):
            svc._stop_and_verify(unit("observer"))
        self.assertEqual(svc.main(),2)
        context.verify.assert_not_called()

    def test_read_pin_never_resolves_dns_and_preserves_tls_name(self):
        raw=Mock()
        tls=Mock()
        with patch.object(broker,"REVIEW_HOLD",False),patch.object(broker.ssl,"SSLContext",return_value=tls),patch.object(broker.socket,"socket",return_value=raw):
            conn=broker._PinnedInfoConnection(18,clock=lambda:10,pin=PINS["broker"])
            conn.connect()
            raw.connect.assert_called_once_with(("1.1.1.1",443))
            tls.wrap_socket.assert_called_once_with(raw,server_hostname=broker.HOST)
            self.assertTrue(tls.check_hostname)
            self.assertEqual(tls.verify_mode,ssl.CERT_REQUIRED)
            conn.close()

    def test_heartbeat_pin_never_resolves_dns_and_preserves_tls_name(self):
        raw=Mock()
        tls=Mock()
        with patch.object(heartbeat,"HEARTBEAT_HOLD",False),patch.object(heartbeat.ssl,"SSLContext",return_value=tls),patch.object(heartbeat.socket,"socket",return_value=raw):
            conn=heartbeat._PinnedHeartbeatConnection(PINS["heartbeat"],clock=lambda:0)
            conn.connect()
            raw.connect.assert_called_once_with(("8.8.8.8",443))
            tls.wrap_socket.assert_called_once_with(raw,server_hostname=heartbeat.HOST)
            self.assertTrue(tls.check_hostname)
            self.assertEqual(tls.verify_mode,ssl.CERT_REQUIRED)
            conn.close()

    def test_partial_spawn_attempt_keeps_unit_for_cleanup(self):
        services=svc._Services(context=Mock(),endpoints=pins.HOSTS,resolve=lambda role:resolver._Lease(role,pins.HOSTS[role],PINS[role],time.monotonic()))
        child=Mock()
        child.poll.return_value=None
        with patch.object(svc,"REVIEW_HOLD",False),patch.object(svc.os,"geteuid",return_value=0),patch.object(svc.pwd,"getpwnam",side_effect=KeyError),patch.object(svc.subprocess,"Popen",side_effect=[child,OSError("fixture")]),patch.object(svc,"_stop_and_verify") as clean:
            with self.assertRaises(svc.ServiceHold):
                services.pair()
            self.assertEqual(clean.call_count,2)
            self.assertEqual(services.attempted,{})
            child.kill.assert_called_once()

    def test_cleanup_failure_does_not_skip_other_unit(self):
        services=svc._Services(context=Mock(),endpoints=pins.HOSTS,resolve=lambda role:resolver._Lease(role,pins.HOSTS[role],PINS[role],time.monotonic()))
        services.attempted={"observer":(unit("observer"),None),"broker":(unit("broker"),None)}
        with patch.object(svc,"_stop_and_verify",side_effect=[svc.ServiceHold("fixture"),None]) as clean:
            with self.assertRaises(svc.ServiceHold):
                services.finish(("observer","broker"))
            self.assertEqual(clean.call_count,2)
            self.assertEqual(set(services.attempted),{"observer"})

    def test_exact_unit_cleanup_proof(self):
        fields=b"LoadState=not-found\nActiveState=inactive\nSubState=dead\nMainPID=0\nControlPID=0\nJob=0\nControlGroup=\n"
        for state,present,ok in ((fields,False,True),(fields,True,False),
                                 (fields.replace(b"Job=0",b"Job=12"),False,False),
                                 (fields.replace(b"MainPID=0",b"MainPID=55"),False,False)):
            with patch.object(svc,"REVIEW_HOLD",False),patch.object(svc.os,"geteuid",return_value=0),patch.object(svc,"_control",side_effect=[Mock(),Mock(stdout=state)]) as control,patch.object(Path,"is_file",return_value=True),patch.object(svc.os.path,"lexists",return_value=present):
                if ok:
                    svc._stop_and_verify(unit("observer"))
                    control.assert_any_call(("stop","--",unit("observer")))
                else:
                    with self.assertRaises(svc.ServiceHold):
                        svc._stop_and_verify(unit("observer"))

    def test_review_unit_still_impossible_to_start(self):
        source=(Path(__file__).parent/"deployment"/"testnet-readonly-watchdog-v2-supervisor.review.service").read_text()
        self.assertIn("RefuseManualStart=yes",source)
        self.assertIn("ConditionPathExists=/dev/null/monitoring-release-not-authorized",source)
        self.assertIn("watchdog_v2_service_launcher_review import main",source)
        self.assertNotIn("[Install]",source)
        self.assertIn("PrivateNetwork=yes",source)
        self.assertNotIn("LoadCredential=",source)


if __name__=="__main__":
    unittest.main()
