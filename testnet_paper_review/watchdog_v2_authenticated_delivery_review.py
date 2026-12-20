"""Held invocation-bound V2 heartbeat gate; no live credential or network API.

Only a verified host policy may select the V2 URL. It must match the signed
digest and differ from the legacy destination. A private delivery adapter may
receive only that URL and the legacy digest, once, after durable READY.
The separate delivery process and host egress policy are not commissioned.
"""
import hashlib
import hmac
import os
import secrets
import sys
import time
from pathlib import Path

from testnet_paper_review import watchdog_v2_checkpoint_review as cp
from testnet_paper_review import watchdog_v2_heartbeat_review as heartbeat
from testnet_paper_review import watchdog_v2_host_context_review as host
from testnet_paper_review import watchdog_v2_relay_review as relay
from testnet_paper_review import watchdog_v2_read_broker_review as broker
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc
from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins

REVIEW_HOLD = True
URL_FILE = "testnet-watchdog-v2-heartbeat.url"
MAX_FRAME = 512
MAX_SECONDS = 12.0
FIELDS = ipc.REQUEST_FIELDS | {"url", "legacy_digest"}


class DeliveryHold(RuntimeError):
    pass


def _credential(policy_raw, url_raw, scope):
    if (type(scope) is not host._VerifiedScope
            or not hmac.compare_digest(host._digest(policy_raw), scope.policy_sha256)):
        raise DeliveryHold("HOLD: heartbeat policy is not pinned")
    try:
        policy = host._json(policy_raw, host.MAX_POLICY_BYTES)
        if set(policy) != host.POLICY_FIELDS or policy["binding_id"] != scope.binding_id:
            raise DeliveryHold("HOLD: invalid heartbeat policy")
        # A single optional final LF, never whitespace normalization.
        url = url_raw.removesuffix(b"\n").decode("ascii")
        legacy = policy["legacy_destination_sha256"]
        heartbeat._destination(url, legacy)
        if not hmac.compare_digest(hashlib.sha256(url.encode("ascii")).hexdigest(),
                                   policy["v2_destination_sha256"]):
            raise DeliveryHold("HOLD: heartbeat credential not enrolled")
        return url, legacy
    except Exception:
        raise DeliveryHold("HOLD: authenticated heartbeat credential unavailable") from None


def _held_credential(scope):
    if REVIEW_HOLD is not False or os.geteuid() != 0:
        raise DeliveryHold("HOLD: heartbeat credential not commissioned")
    fd = host._trusted_directory(host.DIRECTORY, private=True)
    try:
        policy = host._read_at(fd, host.POLICY, host.MAX_POLICY_BYTES, owner=0)
    finally:
        os.close(fd)
    fd = host._trusted_directory(Path("/etc"))
    try:
        raw = host._read_at(fd, URL_FILE, 128, owner=0)
    finally:
        os.close(fd)
    return _credential(policy, raw, scope)


class _Delivery:
    def __init__(self, store, initial, *, context, read_credential, deliver):
        if type(initial) is not cp.Checkpoint or initial.phase != "READY":
            raise DeliveryHold("HOLD: invalid initial checkpoint")
        self.store = store
        self.initial = initial
        self.context = context
        self.read_credential = read_credential
        self.deliver = deliver
        self.consumed = False

    def __call__(self):
        if self.consumed:
            raise DeliveryHold("HOLD: heartbeat attempt already consumed")
        self.consumed = True
        try:
            self.context.verify()
            scope = self.context.pinned
            state = self.store.load()
            if (type(scope) is not host._VerifiedScope or scope.binding_id != self.initial.binding_id
                    or type(state) is not cp.Checkpoint or state.phase != "READY"
                    or state.binding_id != self.initial.binding_id
                    or state.sequence != self.initial.sequence + 1):
                raise DeliveryHold("HOLD: heartbeat checkpoint not verified")
            url, legacy = self.read_credential(scope)
            self.context.verify()
            if self.context.pinned != scope or self.store.load() != state:
                raise DeliveryHold("HOLD: heartbeat authority changed")
            self.deliver(state, url, legacy)
        except Exception:
            raise DeliveryHold("HOLD: V2 heartbeat delivery unverified") from None


def _delivery_protocol(input_stream, output_stream, send):
    """Private child protocol, never accepting arbitrary host or command."""
    raw = broker._read_frame(input_stream, MAX_FRAME)
    value = broker._document(raw, MAX_FRAME)
    if set(value) != FIELDS:
        raise DeliveryHold("HOLD: invalid delivery frame")
    challenge = ipc._challenge_from(value)
    heartbeat._destination(value["url"], value["legacy_digest"])
    send(value["url"], value["legacy_digest"])
    ack = dict(ipc._json(ipc._request(challenge), ipc.MAX_REQUEST_BYTES),
               accepted=True)
    broker._write_frame(output_stream, ipc._dump(ack), MAX_FRAME)


def _deliver_child(process, state, url, legacy_digest, *, timeout=MAX_SECONDS):
    """Own one private, separately launched child; one attempt, exact ACK."""
    try:
        if (type(state) is not cp.Checkpoint or state.phase != "READY"
                or not 1 <= state.sequence <= cp.MAX_SEQUENCE
                or not 0 < timeout <= MAX_SECONDS):
            raise DeliveryHold("HOLD: invalid delivery invocation")
        heartbeat._destination(url, legacy_digest)
        # Bind the ACK to the completed cycle's preceding sequence and fresh nonce.
        challenge = ipc._Challenge(secrets.token_hex(32), state.binding_id, state.sequence-1)
        request = ipc._json(ipc._request(challenge), ipc.MAX_REQUEST_BYTES)
        expected = ipc._dump(dict(request, accepted=True))
        request.update(url=url, legacy_digest=legacy_digest)
        pipe = relay._Pipe(process, time.monotonic()+timeout)
        pipe.write(ipc._dump(request), MAX_FRAME)
        if not hmac.compare_digest(pipe.read(MAX_FRAME), expected):
            raise DeliveryHold("HOLD: delivery acknowledgement not verified")
        pipe.finish()
    except Exception:
        raise DeliveryHold("HOLD: delivery process completion unverified") from None
    finally:
        try:
            relay._cleanup(process)
        except Exception:
            raise DeliveryHold("HOLD: delivery process cleanup unverified") from None


def _held_delivery_entry(pin=None):
    if (REVIEW_HOLD is not False or heartbeat.HEARTBEAT_HOLD is not False
            or os.geteuid() == 0):
        return 2
    # Worker receives only its own destination through the private pipe.
    # Host isolation/egress still requires separate deployment evidence.
    if any(os.path.lexists(path) for path in (ipc.TRADING_STATE, ipc.V2_STATE,
           "/home/testadmin/crypto-yall-watchdog-state")):
        return 2
    if any(os.access(path, os.R_OK) for path in (
            "/etc/testnet-watchdog-heartbeat.url", "/etc/testnet-watchdog-v2-heartbeat.url",
            str(host.DIRECTORY))):
        return 2
    try:
        pins.numeric(pin)
        _delivery_protocol(sys.stdin.buffer, sys.stdout.buffer,
                           lambda url, digest: heartbeat._candidate_send(url, digest, pin=pin))
        return 0
    except Exception:
        return 2


def main():
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
