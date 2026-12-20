"""Held, fixed sandbox launcher and invocation-bound V2 worker IPC.

Only an independently authenticated root supervisor may release a launcher.
The private pipe binds the reply to its directly spawned worker invocation;
the random challenge detects a mismatched reply but is not a signature or
proof of host trust. The candidate unit is network-denied and all entrypoints
remain held. No heartbeat credentials, exchange writes, legacy state or key
are passed to the observer. No timers, recovery or trading authority.
"""
from dataclasses import dataclass
import hmac
import json
import os
import pwd
import re
import secrets
import selectors
import signal
import subprocess
import sys
import time

from testnet_paper_review import watchdog_v2_checkpoint_review as checkpoint
from testnet_paper_review import watchdog_v2_worker_boundary_review as boundary

REVIEW_HOLD = True
VERSION = 1
MAX_REQUEST_BYTES = 256
MAX_REPLY_BYTES = 1024
LAUNCH_SECONDS = 10.0
SYSTEMD_RUN = "/usr/bin/systemd-run"
SYSTEMCTL = "/usr/bin/systemctl"
PYTHON = "/usr/bin/python3"
DEPLOYMENT = "/opt/crypto-yall/testnet_watchdog_v2"
TRADING_STATE = "/home/testadmin/crypto-yall-testnet-state"
V2_STATE = "/home/testadmin/crypto-yall-watchdog-v2-state"
UNIT_PREFIX = "crypto-yall-watchdog-v2-worker-"
# Fixed import and mode; there is no user-provided executable or shell command.
WORKER_CODE = ("import sys; sys.path.insert(0, '" + DEPLOYMENT + "'); "
    "from testnet_paper_review.watchdog_v2_sandbox_launcher_review import "
    "_held_worker_entry; raise SystemExit(_held_worker_entry())")
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C"}
REQUEST_FIELDS = frozenset(("version", "nonce", "binding_id", "sequence"))
REPLY_FIELDS = REQUEST_FIELDS | {"receipt"}


class LauncherHold(RuntimeError):
    pass


@dataclass(frozen=True)
class _Challenge:
    nonce: str
    binding_id: str
    sequence: int


def _hex(value):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _json(raw, maximum):
    if type(raw) is not bytes or not 0 < len(raw) <= maximum:
        raise LauncherHold("HOLD: invalid IPC frame length")
    try:
        doc = json.loads(raw.decode("ascii"), object_pairs_hook=boundary._unique)
        if type(doc) is not dict:
            raise LauncherHold("HOLD: invalid IPC object")
        return doc
    except (ValueError, TypeError, UnicodeError, RecursionError, boundary.BoundaryHold):
        raise LauncherHold("HOLD: invalid IPC frame") from None


def _dump(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True, allow_nan=False).encode("ascii")


def _challenge_from(value):
    if (type(value["version"]) is not int or value["version"] != VERSION
            or not _hex(value["nonce"]) or not _hex(value["binding_id"])
            or type(value["sequence"]) is not int
            or not 0 <= value["sequence"] < checkpoint.MAX_SEQUENCE):
        raise LauncherHold("HOLD: invalid IPC challenge")
    return _Challenge(value["nonce"], value["binding_id"], value["sequence"])


def _request(challenge):
    if type(challenge) is not _Challenge:
        raise LauncherHold("HOLD: invalid IPC challenge")
    doc = {"version": VERSION, "nonce": challenge.nonce,
           "binding_id": challenge.binding_id, "sequence": challenge.sequence}
    _challenge_from(doc)
    return _dump(doc)


def _reply(request, observe_once):
    """Private worker implementation seam: only its own observer produces receipt."""
    doc = _json(request, MAX_REQUEST_BYTES)
    if set(doc) != REQUEST_FIELDS:
        raise LauncherHold("HOLD: invalid IPC request fields")
    _challenge_from(doc)
    try:
        raw = observe_once()
        receipt = boundary._decode(raw)
        # Re-encode validated fields; never relay arbitrary worker stdout.
        doc["receipt"] = json.loads(boundary._encode(receipt))
        output = _dump(doc)
        if len(output) > MAX_REPLY_BYTES:
            raise LauncherHold("HOLD: oversized IPC reply")
        return output
    except Exception:
        raise LauncherHold("HOLD: observer did not produce a verified receipt") from None


def _accept(challenge, raw):
    doc = _json(raw, MAX_REPLY_BYTES)
    if set(doc) != REPLY_FIELDS:
        raise LauncherHold("HOLD: invalid IPC reply fields")
    returned = _challenge_from(doc)
    if (not hmac.compare_digest(challenge.nonce, returned.nonce)
            or not hmac.compare_digest(challenge.binding_id, returned.binding_id)
            or challenge.sequence != returned.sequence):
        raise LauncherHold("HOLD: response does not belong to this invocation")
    try:
        # The boundary will independently recheck the returned receipt.
        receipt = boundary._decode(_dump(doc["receipt"]))
        return boundary._encode(receipt)
    except (boundary.BoundaryHold, ValueError, TypeError, RecursionError):
        raise LauncherHold("HOLD: invalid IPC receipt") from None


def _argv(unit):
    """Exact held systemd worker command; unit identity is generated internally."""
    if type(unit) is not str or re.fullmatch(UNIT_PREFIX + r"[0-9a-f]{32}\.service", unit) is None:
        raise LauncherHold("HOLD: invalid transient worker identity")
    # Network remains entirely denied in this review candidate. A working
    # production read endpoint needs a separately reviewed egress policy.
    properties = (
        "User=testadmin", "Group=testadmin", "WorkingDirectory=" + DEPLOYMENT,
        "ProtectSystem=strict", "ProtectHome=tmpfs", "NoNewPrivileges=yes",
        "BindReadOnlyPaths=" + TRADING_STATE,
        "InaccessiblePaths=" + TRADING_STATE + "/testnet-agent.key /proc /etc/testnet-watchdog-heartbeat.url /etc/testnet-watchdog-v2-heartbeat.url",
        "BindPaths=" + V2_STATE, "ReadWritePaths=" + V2_STATE,
        "PrivateDevices=yes", "PrivateTmp=yes", "PrivateNetwork=yes",
        "IPAddressDeny=any", "RestrictAddressFamilies=AF_UNIX",
        "SystemCallFilter=~@debug pidfd_getfd", "ProtectKernelTunables=yes",
        "ProtectKernelModules=yes", "ProtectControlGroups=yes", "RestrictSUIDSGID=yes",
        "LockPersonality=yes", "CapabilityBoundingSet=", "AmbientCapabilities=",
        "SystemCallArchitectures=native", "UMask=0077", "TimeoutStartSec=8s",
        "TimeoutStopSec=1s", "KillMode=control-group", "SendSIGKILL=yes", "Restart=no",
    )
    args = [SYSTEMD_RUN, "--system", "--quiet", "--wait", "--pipe", "--collect",
            "--service-type=oneshot", "--unit=" + unit]
    for prop in properties:
        args.extend(("--property", prop))
    args.extend(("--", PYTHON, "-I", "-B", "-c", WORKER_CODE))
    return tuple(args)


def _remaining(deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise LauncherHold("HOLD: worker deadline expired")
    return left


def _capture(argv, request, *, timeout=LAUNCH_SECONDS):
    """Private bounded pipe runner, also used with offline subprocess fixtures.

    No shell, inherited credentials, unbounded communicate(), stderr logging,
    or retries. The local process group is killed on failure. For systemd the
    separately bounded transient cgroup also needs explicit cleanup below.
    """
    if (type(request) is not bytes or not 0 < len(request) <= MAX_REQUEST_BYTES
            or type(timeout) not in (int, float) or not 0 < timeout <= LAUNCH_SECONDS):
        raise LauncherHold("HOLD: invalid launch request")
    proc = None
    succeeded = False
    deadline = time.monotonic() + timeout
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=ENV, close_fds=True, start_new_session=True)
        with selectors.DefaultSelector() as selector:
            os.set_blocking(proc.stdin.fileno(), False)
            os.set_blocking(proc.stdout.fileno(), False)
            selector.register(proc.stdin, selectors.EVENT_WRITE)
            selector.register(proc.stdout, selectors.EVENT_READ)
            sent = 0
            output = bytearray()
            eof = False
            while not eof or sent < len(request):
                events = selector.select(_remaining(deadline))
                if not events:
                    raise LauncherHold("HOLD: worker pipe deadline expired")
                for key, _ in events:
                    if key.fileobj is proc.stdin:
                        try:
                            count = os.write(proc.stdin.fileno(), request[sent:])
                        except BlockingIOError:
                            continue
                        if count <= 0:
                            raise LauncherHold("HOLD: worker request delivery failed")
                        sent += count
                        if sent == len(request):
                            selector.unregister(proc.stdin)
                            proc.stdin.close()
                    else:
                        try:
                            chunk = os.read(proc.stdout.fileno(), MAX_REPLY_BYTES + 1 - len(output))
                        except BlockingIOError:
                            continue
                        if not chunk:
                            eof = True
                            selector.unregister(proc.stdout)
                        else:
                            output.extend(chunk)
                            if len(output) > MAX_REPLY_BYTES:
                                raise LauncherHold("HOLD: worker reply exceeded bound")
            if proc.wait(timeout=_remaining(deadline)) != 0 or not output:
                raise LauncherHold("HOLD: incomplete worker execution")
            _remaining(deadline)
        succeeded = True
        return bytes(output)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError, LauncherHold):
        raise LauncherHold("HOLD: worker execution not verified") from None
    finally:
        if proc is not None:
            if not succeeded:
                # A child may have inherited the pipe even if the wrapper exited.
                # Do not signal a reaped wrapper's potentially reused group ID.
                if proc.returncode is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except OSError:
                        pass
                try:
                    proc.wait(timeout=1)
                except (OSError, subprocess.SubprocessError):
                    pass
            for stream in (proc.stdin, proc.stdout):
                if stream is not None and not stream.closed:
                    stream.close()


def _invoke_bound(store, *, binding_id, verify_context, launch_once,allow_active=False):
    """Shared one-launch protocol under the supervisor's exclusive lock."""
    try:
        verify_context()
        state = store.load()
        pending=("PENDING","WATCHING_PENDING") if allow_active is True else ("PENDING",)
        if (type(allow_active) is not bool or type(state) is not checkpoint.Checkpoint
                or state.phase not in pending or state.binding_id != binding_id):
            raise LauncherHold("HOLD: no matching durable pending checkpoint")
        challenge = _Challenge(secrets.token_hex(32), binding_id, state.sequence)
        result = _accept(challenge, launch_once(_request(challenge)))
        verify_context()
        if store.load() != state:
            raise LauncherHold("HOLD: checkpoint changed during worker invocation")
        return result
    except Exception:
        raise LauncherHold("HOLD: authenticated worker result not established") from None


def _stop_candidate(unit):
    """Best-effort exact transient-unit stop; never asserts host quiescence."""
    _argv(unit)  # Reject any name outside this launcher namespace.
    try:
        subprocess.run((SYSTEMCTL, "--system", "stop", "--", unit),
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=ENV, timeout=2, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _held_launch(store, *, binding_id, verify_context):
    """Root-side candidate; called only by a future independently reviewed release."""
    if REVIEW_HOLD is not False or boundary.REVIEW_HOLD is not False or os.geteuid() != 0:
        raise LauncherHold("HOLD: sandbox launcher not commissioned")
    unit = UNIT_PREFIX + secrets.token_hex(16) + ".service"
    def launch_once(request):
        try:
            return _capture(_argv(unit), request)
        except Exception:
            _stop_candidate(unit)
            raise LauncherHold("HOLD: worker stop or completion unverified") from None
    return _invoke_bound(store, binding_id=binding_id, verify_context=verify_context,
                         launch_once=launch_once)


def _held_supervised_cycle(store, *, binding_id, verify_context, deliver_once):
    """Held wiring into the checkpoint supervisor; no released delivery adapter."""
    if REVIEW_HOLD is not False or boundary.REVIEW_HOLD is not False or os.geteuid() != 0:
        raise LauncherHold("HOLD: sandbox supervisor not commissioned")
    owner = pwd.getpwnam("testadmin").pw_uid
    if owner == 0:
        raise LauncherHold("HOLD: observer must be unprivileged")
    return boundary._review_cycle(store, binding_id=binding_id, directory=V2_STATE,
        owner=owner, verify_context=verify_context, deliver_once=deliver_once,
        observe_once=lambda: _held_launch(store, binding_id=binding_id,
                                          verify_context=verify_context))


def _held_worker_entry():
    """Fixed observer child; challenge comes only through the inherited pipe."""
    if REVIEW_HOLD is not False or boundary.REVIEW_HOLD is not False or os.geteuid() == 0:
        return 2
    try:
        response = _reply(sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1), boundary._held_observer)
        sys.stdout.buffer.write(response)
        sys.stdout.buffer.flush()
        return 0
    except Exception:
        return 2


def main():
    # No public worker or launcher entrypoint, even if a candidate hold is altered.
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
