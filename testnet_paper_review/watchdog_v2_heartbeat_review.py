"""Candidate heartbeat transport; not a commissioned success signal.

The inert service has no caller. Before release, authenticate the root-owned
credentials and bind each send to a fresh V2 service invocation, with
replay prevention. This module alone does NOT establish those properties.
The legacy destination is represented only by its supervisor-authenticated
SHA-256 digest of the canonical URL. This module does not authenticate it.
No exchange access, signer, or incident mutation.
"""
from contextlib import closing
import hashlib
import hmac
import http.client
import re
import socket
import ssl
import time

from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins

HEARTBEAT_HOLD = True
HOST = "hc-ping.com"
_PATTERN = re.compile(r"https://hc-ping\.com/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")

class HeartbeatHold(RuntimeError):
    pass

def _destination(v2_url, legacy_digest):
    if type(v2_url) is not str or type(legacy_digest) is not str:
        raise HeartbeatHold("HOLD: invalid heartbeat configuration")
    v2=_PATTERN.fullmatch(v2_url)
    if (not v2 or not re.fullmatch(r"[0-9a-f]{64}",legacy_digest)
            or hmac.compare_digest(hashlib.sha256(v2_url.encode("ascii")).hexdigest(),
                                   legacy_digest)):
        raise HeartbeatHold("HOLD: invalid or non-distinct heartbeat destination")
    return "/" + v2.group(1)

class _PinnedHeartbeatConnection(http.client.HTTPSConnection):
    """Fixed TLS hostname and signed numeric pin; no DNS in the child."""
    def __init__(self, pin, *, clock=time.monotonic):
        self.address = pins.socket_address(pin)
        self.clock = clock
        self.deadline = clock()+10
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = True
        context.load_verify_locations(cafile="/etc/ssl/certs/ca-certificates.crt")
        super().__init__(HOST, 443, context=context, timeout=self._left())

    def _left(self):
        left = self.deadline-self.clock()
        if not 0 < left <= 10:
            raise HeartbeatHold("HOLD: heartbeat deadline expired")
        return left

    def connect(self):
        if HEARTBEAT_HOLD is not False or self.host != HOST or self.port != 443 or self._tunnel_host is not None:
            raise HeartbeatHold("HOLD: heartbeat transport unavailable")
        family, address = self.address
        raw = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        try:
            raw.settimeout(self._left())
            raw.connect(address)
            raw.settimeout(self._left())
            self.sock = self._context.wrap_socket(raw, server_hostname=HOST)
            self.sock.settimeout(self._left())
        except BaseException:
            raw.close()
            if self.sock is not None:
                self.sock.close()
                self.sock = None
            raise


def _candidate_send(v2_url, legacy_digest, *, pin=None):
    if HEARTBEAT_HOLD is not False:
        raise HeartbeatHold("HOLD: heartbeat not commissioned")
    path=_destination(v2_url,legacy_digest)
    # No redirects, retry, response-body logging or user-supplied hostname.
    try:
        with closing(_PinnedHeartbeatConnection(pin) if pin is not None else
                     http.client.HTTPSConnection(HOST,timeout=10)) as conn:
            conn.request("POST",path,body="V2 monitoring only; legacy incident unresolved")
            if conn.getresponse().status!=200:
                raise HeartbeatHold("HOLD: heartbeat not accepted")
    except Exception:
        # Network exceptions can contain the private path.
        raise HeartbeatHold("HOLD: heartbeat delivery not verified") from None

def main():
    # No CLI success path, even if the candidate flag is edited.
    return 2

if __name__=="__main__":
    raise SystemExit(main())
