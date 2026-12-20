"""Held private two-process relay; no live process or network launcher.

Only a future independently reviewed supervisor may supply the fixed observer
and broker process handles. The fixture seam below is not a public command API.
Both streams must finish without trailing data, with exit status zero. On
failure, process handles are killed; real systemd units additionally require
verified unit-level cleanup before commissioning.
"""
import os
import selectors
import sys
import time

from testnet_paper_review import watchdog_v2_read_broker_review as broker
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc

REVIEW_HOLD = True
MAX_SECONDS = 10.0


class RelayHold(RuntimeError):
    pass


def _left(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RelayHold("HOLD: relay deadline exceeded")
    return remaining


class _Pipe:
    """Bounded, deadline-aware private pipe I/O, including partial frames."""
    def __init__(self, process, deadline):
        self.process = process
        self.deadline = deadline
        self.source = process.stdout.fileno()
        self.sink = process.stdin.fileno()
        os.set_blocking(self.source, False)
        os.set_blocking(self.sink, False)
        self.buffer = bytearray()

    def _wait(self, fd, event):
        with selectors.DefaultSelector() as selector:
            selector.register(fd, event)
            if not selector.select(_left(self.deadline)):
                raise RelayHold("HOLD: relay pipe timeout")

    def _read(self, size):
        while True:
            self._wait(self.source, selectors.EVENT_READ)
            try:
                return os.read(self.source, size)
            except BlockingIOError:
                continue

    def read(self, maximum):
        while True:
            end = self.buffer.find(b"\n")
            if end >= 0:
                if not 0 < end <= maximum:
                    raise RelayHold("HOLD: relay frame length invalid")
                raw = bytes(self.buffer[:end])
                del self.buffer[:end+1]
                return raw
            if len(self.buffer) > maximum:
                raise RelayHold("HOLD: oversized relay frame")
            chunk = self._read(min(65536, maximum+1-len(self.buffer)))
            if not chunk:
                raise RelayHold("HOLD: truncated relay frame")
            self.buffer.extend(chunk)

    def write(self, raw, maximum):
        if type(raw) is not bytes or not 0 < len(raw) <= maximum or b"\n" in raw:
            raise RelayHold("HOLD: invalid relay write")
        pending = memoryview(raw+b"\n")
        while pending:
            self._wait(self.sink, selectors.EVENT_WRITE)
            try:
                written = os.write(self.sink, pending)
            except BlockingIOError:
                continue
            if written <= 0:
                raise RelayHold("HOLD: short relay write")
            pending = pending[written:]

    def finish(self):
        self.process.stdin.close()
        if self.buffer or self._read(1):
            raise RelayHold("HOLD: trailing relay output")
        if self.process.wait(timeout=_left(self.deadline)) != 0:
            raise RelayHold("HOLD: relay child failed")


def _cleanup(process):
    try:
        if process.poll() is None:
            process.kill()
        process.wait(timeout=1)
    finally:
        for stream in (process.stdin, process.stdout):
            if stream is not None:
                stream.close()


def _relay(request, observer, reader, *, timeout=MAX_SECONDS):
    """Own two already-spawned, private child handles; never accept an argv."""
    try:
        if observer is reader or not 0 < timeout <= MAX_SECONDS:
            raise RelayHold("HOLD: invalid relay session")
        challenge = _parse_challenge(request)
        deadline = time.monotonic() + timeout
        ob = _Pipe(observer, deadline)
        br = _Pipe(reader, deadline)
        ob.write(request, ipc.MAX_REQUEST_BYTES)
        br.write(request, ipc.MAX_REQUEST_BYTES)
        for index, kind in enumerate(broker.KINDS):
            raw = ob.read(broker.MAX_REQUEST)
            doc = broker._document(raw, broker.MAX_REQUEST)
            broker._check_request(doc, challenge, index, broker.REQUEST_FIELDS)
            br.write(raw, broker.MAX_REQUEST)
            reply = br.read(broker.MAX_RESPONSE)
            doc = broker._document(reply, broker.MAX_RESPONSE)
            broker._check_request(doc, challenge, index, broker.RESPONSE_FIELDS)
            broker._shape(kind, doc["value"])
            ob.write(reply, broker.MAX_RESPONSE)
        receipt = ob.read(ipc.MAX_REPLY_BYTES)
        broker._document(receipt, ipc.MAX_REPLY_BYTES)
        ipc._accept(challenge, receipt)
        br.finish()
        ob.finish()
        return receipt
    except Exception:
        raise RelayHold("HOLD: complete private read relay not verified") from None
    finally:
        failed = False
        for process in (observer, reader):
            try:
                _cleanup(process)
            except Exception:
                failed = True
        if failed:
            # A live deployment must also verify service cgroup cleanup.
            raise RelayHold("HOLD: relay process cleanup unverified") from None


def _parse_challenge(raw):
    doc = broker._document(raw, ipc.MAX_REQUEST_BYTES)
    if set(doc) != ipc.REQUEST_FIELDS:
        raise RelayHold("HOLD: invalid relay challenge")
    return ipc._challenge_from(doc)


def _observer_protocol(input_stream, output_stream, observe):
    raw = broker._read_frame(input_stream, ipc.MAX_REQUEST_BYTES)
    challenge = _parse_challenge(raw)
    response = ipc._reply(raw, lambda: observe(challenge, input_stream, output_stream))
    broker._write_frame(output_stream, response, ipc.MAX_REPLY_BYTES)


def _broker_protocol(input_stream, output_stream, session_factory):
    challenge = _parse_challenge(broker._read_frame(input_stream, ipc.MAX_REQUEST_BYTES))
    broker._serve_six(input_stream, output_stream, session_factory(challenge))


def _held_observer_entry():
    if REVIEW_HOLD is not False:
        return 2
    try:
        _observer_protocol(sys.stdin.buffer, sys.stdout.buffer,
            lambda c, i, o: broker._held_observer_over_broker(c, input_stream=i, output_stream=o))
        return 0
    except Exception:
        return 2


def _held_broker_entry(pin=None):
    if REVIEW_HOLD is not False:
        return 2
    try:
        _broker_protocol(sys.stdin.buffer, sys.stdout.buffer,
                         lambda challenge: broker._held_broker_session(challenge, pin=pin))
        return 0
    except Exception:
        return 2


def main():
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
