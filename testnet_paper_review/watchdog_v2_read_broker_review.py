"""Held V2 read-only public Testnet broker protocol and fixed TLS transport.

The network-denied observer is not given a socket, URL, account selector,
signer, heartbeat credential or exchange API. A future separately enrolled
unprivileged broker serves exactly six ordered, invocation-bound /info reads.
This is application-level protocol restriction, not a deployed OS egress
policy or an authenticated process launcher. No real network entrypoint.
"""
import hmac
import http.client
import ipaddress
import json
import os
import socket
import ssl
import time

from testnet_paper_review import testnet_daily_readonly_preflight as public
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary
from testnet_paper_review import watchdog_v2_monitoring_adapter as monitor
from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins
from testnet_paper_review.testnet_durable_watchdog_cycle import run_cycle
from testnet_paper_review.testnet_readonly_emergency_watch import inspect_one_shot_exposure
from testnet_paper_review.watchdog_v2_continuity_review import STATE_DIRECTORY

REVIEW_HOLD = True
HOST = "api.hyperliquid-testnet.xyz"
PORT = 443
CA_FILE = "/etc/ssl/certs/ca-certificates.crt"
KINDS = ("clearinghouseState", "openOrders", "frontendOpenOrders") * 2
MAX_SECONDS = 8.0
MAX_REQUEST = 384
MAX_RESPONSE = public.MAX_BYTES + 1024
REQUEST_FIELDS = ipc.REQUEST_FIELDS | {"index", "kind"}
RESPONSE_FIELDS = REQUEST_FIELDS | {"value"}


class BrokerHold(public.ReadOnlyError):
    pass


def _remaining(deadline, clock):
    left = deadline - clock()
    if not 0 < left <= MAX_SECONDS:
        raise BrokerHold("HOLD: broker deadline expired")
    return left


def _document(raw, maximum):
    try:
        value = ipc._json(raw, maximum)
        if ipc._dump(value) != raw:
            raise BrokerHold("HOLD: noncanonical broker frame")
        return value
    except Exception:
        raise BrokerHold("HOLD: invalid broker frame") from None


def _check_request(value, challenge, index, fields):
    if set(value) != fields or type(index) is not int or not 0 <= index < len(KINDS):
        raise BrokerHold("HOLD: invalid broker sequence")
    received = ipc._challenge_from(value)
    if (not hmac.compare_digest(received.nonce, challenge.nonce)
            or not hmac.compare_digest(received.binding_id, challenge.binding_id)
            or received.sequence != challenge.sequence or type(value["index"]) is not int
            or value["index"] != index or value["kind"] != KINDS[index]
            or type(value["kind"]) is not str):
        raise BrokerHold("HOLD: wrong invocation or read request")


def _request(challenge, index):
    if type(index) is not int or not 0 <= index < len(KINDS):
        raise BrokerHold("HOLD: invalid broker read index")
    value = json.loads(ipc._request(challenge))
    value.update(index=index, kind=KINDS[index])
    return value


def _shape(kind, value):
    if kind == "clearinghouseState":
        if (type(value) is not dict or type(value.get("assetPositions")) is not list
                or len(value["assetPositions"]) > 1000
                or type(value.get("marginSummary")) is not dict):
            raise BrokerHold("HOLD: malformed public account state")
    elif kind in ("openOrders", "frontendOpenOrders"):
        if type(value) is not list or len(value) > 5000:
            raise BrokerHold("HOLD: malformed public order state")
    else:
        raise BrokerHold("HOLD: forbidden public read")


class _BrokerSession:
    """One fixed sequence, attached to one trusted supervisor invocation."""
    def __init__(self, challenge, *, fetch, clock=time.monotonic):
        ipc._request(challenge)
        self.challenge = challenge
        self.fetch = fetch  # private fixture/review seam; never an IPC input
        self.clock = clock
        self.deadline = clock() + MAX_SECONDS
        self.index = 0
        self.failed = False

    @property
    def complete(self):
        return not self.failed and self.index == len(KINDS)

    def handle(self, raw):
        if self.failed or self.complete:
            self.failed = True
            raise BrokerHold("HOLD: broker session unavailable")
        self.failed = True
        try:
            _remaining(self.deadline, self.clock)
            request = _document(raw, MAX_REQUEST)
            _check_request(request, self.challenge, self.index, REQUEST_FIELDS)
            kind = KINDS[self.index]
            result = self.fetch(kind, self.deadline)
            _shape(kind, result)
            response = ipc._dump(dict(request, value=result))
            if len(response) > MAX_RESPONSE:
                raise BrokerHold("HOLD: public evidence exceeded broker bound")
            _remaining(self.deadline, self.clock)
            self.index += 1
            self.failed = False
            return response
        except Exception:
            # Never log account state or relay a transport exception. A broker
            # error is ambiguous; it is not automatic transport-only recovery.
            raise BrokerHold("HOLD: public broker read not verified") from None


class _BrokerReader:
    """Network-denied observer's private IPC reader, not a receipt input API."""
    def __init__(self, challenge, *, exchange):
        ipc._request(challenge)
        self.challenge = challenge
        self.exchange = exchange
        self.index = 0
        self.failed = False

    def __call__(self, kind):
        if self.failed or self.index >= len(KINDS) or type(kind) is not str or kind != KINDS[self.index]:
            self.failed = True
            raise BrokerHold("HOLD: unexpected observer read")
        self.failed = True
        try:
            request = ipc._dump(_request(self.challenge, self.index))
            response = _document(self.exchange(request), MAX_RESPONSE)
            _check_request(response, self.challenge, self.index, RESPONSE_FIELDS)
            _shape(kind, response["value"])
            self.index += 1
            self.failed = False
            return response["value"]
        except Exception:
            raise BrokerHold("HOLD: observer broker response unverified") from None


def _read_frame(stream, maximum):
    # The future process manager must enforce the hard wall-clock timeout;
    # a file object's readline can otherwise block on a partial frame.
    raw = stream.readline(maximum + 2)
    if type(raw) is not bytes or not raw.endswith(b"\n") or not 1 < len(raw) <= maximum+1:
        raise BrokerHold("HOLD: invalid framed IPC")
    return raw[:-1]


def _write_frame(stream, raw, maximum):
    if type(raw) is not bytes or not 0 < len(raw) <= maximum or b"\n" in raw:
        raise BrokerHold("HOLD: invalid framed IPC")
    frame = raw+b"\n"
    if stream.write(frame) != len(frame):
        raise BrokerHold("HOLD: incomplete framed IPC write")
    stream.flush()


def _pipe_exchange(input_stream, output_stream, request):
    _write_frame(output_stream, request, MAX_REQUEST)
    return _read_frame(input_stream, MAX_RESPONSE)


def _serve_six(input_stream, output_stream, session):
    """Fixed six-request framing seam; no generic command dispatch."""
    for _ in KINDS:
        _write_frame(output_stream, session.handle(_read_frame(input_stream, MAX_REQUEST)), MAX_RESPONSE)
    if not session.complete:
        raise BrokerHold("HOLD: incomplete broker cycle")


def _public_addresses(rows):
    """Reject nonpublic/malformed DNS answers; no local, scoped or mapped IPs."""
    if type(rows) is not list or not 1 <= len(rows) <= 16:
        raise BrokerHold("HOLD: unexpected DNS answer set")
    result = []
    for row in rows:
        if type(row) is not tuple or len(row) != 5:
            raise BrokerHold("HOLD: malformed DNS answer")
        family, kind, proto, _, addr = row
        if (family not in (socket.AF_INET, socket.AF_INET6) or kind != socket.SOCK_STREAM
                or proto != socket.IPPROTO_TCP or type(addr) is not tuple
                or len(addr) != (2 if family == socket.AF_INET else 4)
                or type(addr[0]) is not str or type(addr[1]) is not int or addr[1] != PORT
                or (family == socket.AF_INET6 and addr[2:] != (0, 0))):
            raise BrokerHold("HOLD: unexpected DNS socket address")
        ip = ipaddress.ip_address(addr[0])
        if (ip.version != (4 if family == socket.AF_INET else 6)
                or not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_link_local
                or ip.is_loopback or ip.is_unspecified
                or getattr(ip, "ipv4_mapped", None) is not None
                or getattr(ip, "sixtofour", None) is not None
                or getattr(ip, "teredo", None) is not None
                or getattr(ip, "scope_id", None) is not None):
            raise BrokerHold("HOLD: nonpublic Testnet DNS answer")
        numeric = (str(ip), PORT) if family == socket.AF_INET else (str(ip), PORT, 0, 0)
        result.append((family, numeric))
    return tuple(result)


class _PinnedInfoConnection(http.client.HTTPSConnection):
    """One numeric public TLS connection, still authenticating the fixed DNS name."""
    def __init__(self, deadline, *, clock=time.monotonic, pin=None):
        self.deadline, self.clock = deadline, clock
        self.pin = pins.socket_address(pin) if pin is not None else None
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = True
        context.load_verify_locations(cafile=CA_FILE)
        super().__init__(HOST, PORT, context=context, timeout=_remaining(deadline, clock))

    def connect(self):
        if REVIEW_HOLD is not False:
            raise BrokerHold("HOLD: broker TLS not commissioned")
        if self.host != HOST or self.port != PORT or self._tunnel_host is not None:
            raise BrokerHold("HOLD: forbidden TLS destination")
        _remaining(self.deadline, self.clock)
        if self.pin is None:  # older review-only transport fixture
            answers = socket.getaddrinfo(HOST, PORT, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
            family, addr = _public_addresses(answers)[0]
        else:
            family, addr = self.pin  # fixed signed pin; no child DNS or fallback
        raw = socket.socket(family, socket.SOCK_STREAM, socket.IPPROTO_TCP)
        try:
            raw.settimeout(_remaining(self.deadline, self.clock))
            raw.connect(addr)  # numeric: never resolve a second time
            raw.settimeout(_remaining(self.deadline, self.clock))
            self.sock = self._context.wrap_socket(raw, server_hostname=HOST)
            self.sock.settimeout(_remaining(self.deadline, self.clock))
        except BaseException:
            raw.close()
            if self.sock is not None:
                self.sock.close()
                self.sock = None
            raise


def _fixed_fetch(kind, deadline, *, pin=None):
    if REVIEW_HOLD is not False:
        raise BrokerHold("HOLD: broker public transport not commissioned")
    if kind not in KINDS or public.HOST != HOST or public.PATH != "/info":
        raise BrokerHold("HOLD: unexpected public endpoint")
    # Reuse the repository's exact fixed-account body, bounded response,
    # no-redirect /info implementation; the observer cannot supply body/URL.
    return public.fetch_public_info(kind, connection_factory=lambda: _PinnedInfoConnection(deadline, pin=pin))


def _held_broker_session(challenge, *, pin=None):
    if REVIEW_HOLD is not False or os.geteuid() == 0:
        raise BrokerHold("HOLD: egress broker not commissioned")
    # A separate worker sandbox must hide trading/legacy state and credentials.
    if any(os.path.lexists(path) for path in (ipc.TRADING_STATE, ipc.V2_STATE,
           "/home/testadmin/crypto-yall-watchdog-state")):
        raise BrokerHold("HOLD: broker state isolation not established")
    if any(os.access(path, os.R_OK) for path in (
           "/etc/testnet-watchdog-heartbeat.url", "/etc/testnet-watchdog-v2-heartbeat.url",
           "/etc/crypto-yall/watchdog-v2-supervisor")):
        raise BrokerHold("HOLD: broker credential isolation not established")
    pins.numeric(pin)  # mandatory; the released adapter never resolves DNS
    return _BrokerSession(challenge, fetch=lambda kind, deadline: _fixed_fetch(kind, deadline, pin=pin))


def _held_observer_over_broker(challenge, *, input_stream, output_stream):
    """Held observer integration; private pipes supplied by a future supervisor."""
    if (REVIEW_HOLD is not False or boundary.REVIEW_HOLD is not False
            or monitor.COMMISSIONING_HOLD is not False or os.geteuid() == 0):
        raise BrokerHold("HOLD: broker observer not commissioned")
    if (os.access(ipc.TRADING_STATE+"/testnet-agent.key", os.R_OK)
            or os.path.lexists("/home/testadmin/crypto-yall-watchdog-state")):
        raise BrokerHold("HOLD: observer isolation not established")
    monitor._verify_existing_ledger()
    reader = _BrokerReader(challenge, exchange=lambda request: _pipe_exchange(
        input_stream, output_stream, request))

    def inspect():
        receipt = inspect_one_shot_exposure(reader=reader)
        if (reader.failed or reader.index != len(KINDS)
                or receipt.stage == "ENTRY_CONSUMED_BUT_FLAT"):
            raise BrokerHold("HOLD: incomplete or unexpected broker observation")
        return receipt

    return boundary._encode(run_cycle(STATE_DIRECTORY, inspect=inspect))


def main():
    # No public network or service entrypoint even if the review flag changes.
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
