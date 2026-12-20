"""Held root-controlled host/approval verification for V2 monitoring only.

The independent administrative trust anchor is a private root-owned policy
and enrolled operator public key. An Ed25519 signature binds the approval to
that policy, host and checkpoint binding. No private signing key is loaded or
created here. Actual host measurements are not taken from a signed assertion.
This is not protection against malicious root or whole-host rollback. Actual
sender/process exclusivity, network isolation and notification health still
need independent evidence and a separately reviewed release adapter.
"""
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
import time

from testnet_paper_review import watchdog_v2_checkpoint_review as checkpoint
from testnet_paper_review import watchdog_v2_commissioning_review as commissioning
from testnet_paper_review import watchdog_v2_manifest_review as manifest
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as launcher
from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins

REVIEW_HOLD = True
VERSION = 3
DIRECTORY = Path("/etc/crypto-yall/watchdog-v2-supervisor")
POLICY = "host-policy.json"
PUBLIC_KEY = "operator-ed25519.pub.der"
APPROVAL = "approval.json"
SIGNATURE = "approval.sig"
LEGACY_BACKUP = "legacy-incident-backup.sqlite3"
MACHINE_ID = Path("/etc/machine-id")
APP_ID_KEY = b"crypto-yall/watchdog-v2/host-fingerprint/v1"
OPENSSL = "/usr/bin/openssl"
EXECUTABLES = {"python3": Path(launcher.PYTHON), "systemd-run": Path(launcher.SYSTEMD_RUN),
               "systemctl": Path(launcher.SYSTEMCTL), "openssl": Path(OPENSSL),
               "systemd-resolved": Path("/usr/lib/systemd/systemd-resolved")}
MAX_POLICY_BYTES = 8192
MAX_APPROVAL_BYTES = 16384
MAX_BACKUP_BYTES = 4 * 1024 * 1024
MAX_EXEC_BYTES = 64 * 1024 * 1024
MAX_CLOCK_DRIFT = 3.0
# Exact DER SubjectPublicKeyInfo prefix for Ed25519 (OID 1.3.101.112).
ED25519_SPKI_PREFIX = bytes.fromhex("302a300506032b6570032100")
IDENTITIES = frozenset(("host_fingerprint", "binding_id", "operator_key_sha256",
    "reviewed_commit", "manifest_sha256", "legacy_backup_sha256",
    "legacy_destination_sha256", "v2_destination_sha256"))
POLICY_FIELDS = IDENTITIES | {"version", "scope", "operator_reference", "executables", "endpoint_hosts"}
ENVELOPE_FIELDS = frozenset(("version", "scope", "host_fingerprint", "binding_id",
                            "policy_sha256", "operator_key_sha256", "approval"))


class ContextHold(RuntimeError):
    pass


@dataclass(frozen=True)
class _VerifiedScope:
    policy_sha256: str
    signed_approval_sha256: str
    binding_id: str
    expires_at: int


def _digest(raw):
    return hashlib.sha256(raw).hexdigest()


def _hex(value, size=64):
    return type(value) is str and re.fullmatch(r"[0-9a-f]{%d}" % size, value) is not None


def _equal(actual, expected):
    return type(actual) is str and type(expected) is str and hmac.compare_digest(actual, expected)


def _metadata(info):
    return (info.st_dev, info.st_ino, info.st_uid, info.st_mode, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ContextHold("HOLD: duplicate context field")
        result[key] = value
    return result


def _canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("ascii")


def _json(raw, maximum):
    if type(raw) is not bytes or not 0 < len(raw) <= maximum:
        raise ContextHold("HOLD: invalid context record length")
    try:
        value = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
        if type(value) is not dict or _canonical(value) != raw:
            raise ContextHold("HOLD: noncanonical context record")
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError):
        raise ContextHold("HOLD: invalid context record") from None


def _trusted_directory(path, *, private=False):
    """Walk fixed absolute paths with no symlink or writable/rootless ancestor."""
    path = Path(path)
    if not path.is_absolute() or ".." in path.parts:
        raise ContextHold("HOLD: unsafe administrative path")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open("/", flags)
    try:
        for part in path.parts[1:]:
            info = os.fstat(fd)
            if info.st_uid != 0 or info.st_mode & 0o022:
                raise ContextHold("HOLD: untrusted administrative ancestor")
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if (info.st_uid != 0 or info.st_mode & 0o022 or
                (private and stat.S_IMODE(info.st_mode) != 0o700)):
            raise ContextHold("HOLD: unsafe administrative directory")
        good = fd
        fd = None
        return good
    finally:
        if fd is not None:
            os.close(fd)


def _read_at(dirfd, name, maximum, *, owner, private=True, executable=False):
    """Bounded stable read; private trust records must be exact 0600 files."""
    if type(name) is not str or re.fullmatch(r"[A-Za-z0-9_.-]+", name) is None or name in (".", ".."):
        raise ContextHold("HOLD: invalid administrative filename")
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dirfd)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != owner
                or info.st_mode & 0o022 or not 0 < info.st_size <= maximum
                or (private and (stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1))
                or (executable and not info.st_mode & 0o111)):
            raise ContextHold("HOLD: unsafe administrative file")
        value = stream.read(maximum+1)
        if (len(value) != info.st_size or _metadata(info) != _metadata(os.fstat(stream.fileno()))
                or _metadata(info) != _metadata(os.stat(name, dir_fd=dirfd, follow_symlinks=False))):
            raise ContextHold("HOLD: administrative file changed")
        return value


def _root_file(path, maximum, *, executable=False):
    # The original fixed parent is checked before following an executable's
    # root-owned symlink (e.g. /usr/bin/python3 -> python3.12). The resolved
    # parent is checked separately. No operator/user-provided path is accepted.
    original_fd = _trusted_directory(path.parent)
    actual_fd = None
    try:
        link = os.stat(path.name, dir_fd=original_fd, follow_symlinks=False)
        if link.st_uid != 0 or (not stat.S_ISLNK(link.st_mode) and link.st_mode & 0o022):
            raise ContextHold("HOLD: untrusted fixed path")
        if stat.S_ISLNK(link.st_mode) and not executable:
            raise ContextHold("HOLD: redirected host identity")
        resolved = path.resolve(strict=True)
        actual_fd = _trusted_directory(resolved.parent)
        data = _read_at(actual_fd, resolved.name, maximum, owner=0, private=False,
                        executable=executable)
        if (path.resolve(strict=True) != resolved or _metadata(link) !=
                _metadata(os.stat(path.name, dir_fd=original_fd, follow_symlinks=False))):
            raise ContextHold("HOLD: fixed path changed")
        return data
    finally:
        if actual_fd is not None:
            os.close(actual_fd)
        os.close(original_fd)


def _host_fingerprint(raw):
    # Application-specific keyed digest; raw machine-id is never output.
    if type(raw) is not bytes or re.fullmatch(rb"[0-9a-f]{32}\n?", raw) is None:
        raise ContextHold("HOLD: invalid host identity")
    value = raw.rstrip(b"\n")
    if value == b"0"*32:
        raise ContextHold("HOLD: empty host identity")
    return hmac.new(APP_ID_KEY, value, hashlib.sha256).hexdigest()


def _measure_host():
    return {"host_fingerprint": _host_fingerprint(_root_file(MACHINE_ID, 64)),
            "manifest_sha256": manifest.measure_installed_manifest(),
            "executables": {name: _digest(_root_file(path, MAX_EXEC_BYTES, executable=True))
                            for name, path in EXECUTABLES.items()}}


def _verify_signature(public_key, message, signature):
    """Verify exact Ed25519 SPKI and detached signature; never sign here."""
    if (type(public_key) is not bytes or len(public_key) != len(ED25519_SPKI_PREFIX)+32
            or not public_key.startswith(ED25519_SPKI_PREFIX)
            or type(message) is not bytes or not 0 < len(message) <= MAX_APPROVAL_BYTES
            or type(signature) is not bytes or len(signature) != 64):
        raise ContextHold("HOLD: invalid operator signature input")
    try:
        # Private disposable files contain public key/signature and approval
        # evidence only. No private signing or heartbeat material is loaded.
        # Do not inherit a caller-configured TMPDIR. Accept only the fixed
        # private or root-owned sticky parent; each created directory is 0700.
        temp_parent = Path("/tmp")
        info = temp_parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid not in (0, os.geteuid())
                or (info.st_mode & 0o022 and
                    (info.st_uid != 0 or not info.st_mode & stat.S_ISVTX))):
            raise ContextHold("HOLD: unsafe signature temporary parent")
        with TemporaryDirectory(prefix="v2-verify-", dir=temp_parent) as tmp:
            root = Path(tmp)
            key = root / "key.der"
            msg = root / "approval.json"
            sig = root / "approval.sig"
            for path, data in ((key, public_key), (msg, message), (sig, signature)):
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                    stream.write(data)
            result = subprocess.run((OPENSSL, "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                "-inkey", str(key), "-rawin", "-in", str(msg), "-sigfile", str(sig)),
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={"PATH":"/usr/bin:/bin", "LC_ALL":"C", "OPENSSL_CONF":"/dev/null"},
                timeout=2, check=False)
            if result.returncode != 0:
                raise ContextHold("HOLD: operator signature not valid")
    except (OSError, subprocess.SubprocessError):
        raise ContextHold("HOLD: signature verifier unavailable") from None


def _check_bundle(dirfd, *, owner, binding_id, measure_host, now):
    """Private fixture-compatible verification; real caller pins root paths."""
    try:
        directory_info = os.fstat(dirfd)
        if (not stat.S_ISDIR(directory_info.st_mode) or directory_info.st_uid != owner
                or stat.S_IMODE(directory_info.st_mode) != 0o700):
            raise ContextHold("HOLD: unsafe trust directory")
        policy_raw = _read_at(dirfd, POLICY, MAX_POLICY_BYTES, owner=owner)
        policy = _json(policy_raw, MAX_POLICY_BYTES)
        if (set(policy) != POLICY_FIELDS or type(policy["version"]) is not int
                or policy["version"] != VERSION or policy["scope"] != commissioning.SCOPE
                or any(not _hex(policy[k], 40 if k == "reviewed_commit" else 64) for k in IDENTITIES)
                or not commissioning._reference(policy["operator_reference"])
                or type(policy["executables"]) is not dict
                or set(policy["executables"]) != set(EXECUTABLES)
                or any(not _hex(x) for x in policy["executables"].values())
                or not _equal(policy["binding_id"], binding_id)):
            raise ContextHold("HOLD: invalid host policy or binding")
        pins.validate_hosts(policy["endpoint_hosts"])
        public_key = _read_at(dirfd, PUBLIC_KEY, 64, owner=owner)
        if not _equal(policy["operator_key_sha256"], _digest(public_key)):
            raise ContextHold("HOLD: unenrolled operator key")
        # Independently measured facts, including the verifier executable,
        # checked before using the signature verification process.
        actual = measure_host()
        if (type(actual) is not dict or set(actual) != {"host_fingerprint", "manifest_sha256", "executables"}
                or not _equal(actual["host_fingerprint"], policy["host_fingerprint"])
                or not _equal(actual["manifest_sha256"], policy["manifest_sha256"])
                or type(actual["executables"]) is not dict or set(actual["executables"]) != set(EXECUTABLES)
                or any(not _equal(actual["executables"][k], policy["executables"][k]) for k in EXECUTABLES)):
            raise ContextHold("HOLD: measured host/deployment mismatch")
        backup = _read_at(dirfd, LEGACY_BACKUP, MAX_BACKUP_BYTES, owner=owner)
        if not _equal(_digest(backup), policy["legacy_backup_sha256"]):
            raise ContextHold("HOLD: preserved legacy backup mismatch")
        raw = _read_at(dirfd, APPROVAL, MAX_APPROVAL_BYTES, owner=owner)
        signature = _read_at(dirfd, SIGNATURE, 64, owner=owner)
        _verify_signature(public_key, raw, signature)
        envelope = _json(raw, MAX_APPROVAL_BYTES)
        if (set(envelope) != ENVELOPE_FIELDS or type(envelope["version"]) is not int
                or envelope["version"] != VERSION or envelope["scope"] != commissioning.SCOPE
                or not _equal(envelope["policy_sha256"], _digest(policy_raw))
                or any(not _equal(envelope[k], policy[k]) for k in
                       ("host_fingerprint", "binding_id", "operator_key_sha256"))):
            raise ContextHold("HOLD: signed approval not bound to enrolled host/policy")
        record = envelope["approval"]
        if type(record) is not dict or record.get("operator_reference") != policy["operator_reference"]:
            raise ContextHold("HOLD: operator reference mismatch")
        commissioning.validate_record(record, now=now, **{k: policy[k] for k in
            ("reviewed_commit", "manifest_sha256", "legacy_backup_sha256",
             "legacy_destination_sha256", "v2_destination_sha256")})
        # Re-read trust records after verification to detect mid-check change.
        for name, contents, maximum in ((POLICY, policy_raw, MAX_POLICY_BYTES),
              (PUBLIC_KEY, public_key, 64), (APPROVAL, raw, MAX_APPROVAL_BYTES),
              (SIGNATURE, signature, 64), (LEGACY_BACKUP, backup, MAX_BACKUP_BYTES)):
            if _read_at(dirfd, name, maximum, owner=owner) != contents:
                raise ContextHold("HOLD: administrative context changed")
        return _VerifiedScope(_digest(policy_raw), _digest(raw + signature),
                              binding_id, record["expires_at"])
    except Exception:
        # Never disclose host IDs, approval contents, paths or crypto stderr.
        raise ContextHold("HOLD: root-controlled approval or host context unverified") from None


class _InvocationContext:
    """Pin the authenticated approval/host policy throughout one invocation."""
    def __init__(self, *, check, wall=time.time, monotonic=time.monotonic):
        self.check = check
        self.wall = wall
        self.monotonic = monotonic
        self.started_wall = wall()
        self.started_mono = monotonic()
        self.pinned = None
        self.last_elapsed = 0.0
        self.failed = False

    def _effective_now(self):
        now = self.wall()
        elapsed = self.monotonic() - self.started_mono
        if (not self.last_elapsed <= elapsed <= 30
                or abs((now-self.started_wall)-elapsed) > MAX_CLOCK_DRIFT):
            raise ContextHold("HOLD: clock or context lifetime changed")
        self.last_elapsed = elapsed
        # Never extend approval validity after a wall-clock rollback.
        return int(max(now, self.started_wall+elapsed))

    def verify(self):
        if self.failed:
            raise ContextHold("HOLD: context session unavailable")
        self.failed = True
        try:
            effective_now = self._effective_now()
            scope = self.check(effective_now)
            if type(scope) is not _VerifiedScope or self._effective_now() >= scope.expires_at:
                raise ContextHold("HOLD: expired or invalid context")
            if self.pinned is None:
                self.pinned = scope
            elif scope != self.pinned:
                raise ContextHold("HOLD: context replaced during invocation")
            self.failed = False
            return None
        except Exception:
            raise ContextHold("HOLD: invocation authority not verified") from None


def _held_context(store, *, binding_id):
    """Fixed root-side candidate; never create trust files or approve a host."""
    if REVIEW_HOLD is not False or os.geteuid() != 0:
        raise ContextHold("HOLD: host context not commissioned")
    def check(now):
        state = store.load()
        if type(state) is not checkpoint.Checkpoint or not _equal(state.binding_id, binding_id):
            raise ContextHold("HOLD: context checkpoint binding mismatch")
        fd = _trusted_directory(DIRECTORY, private=True)
        try:
            return _check_bundle(fd, owner=0, binding_id=binding_id, measure_host=_measure_host, now=now)
        finally:
            os.close(fd)
    return _InvocationContext(check=check)


def _held_authenticated_cycle(store, *, binding_id, deliver_once):
    """Held wiring; live process/egress/notification proof still mandatory."""
    context = _held_context(store, binding_id=binding_id)
    return launcher._held_supervised_cycle(store, binding_id=binding_id,
        verify_context=context.verify, deliver_once=deliver_once)


def main():
    # No approval enrollment, private-key operations or live entrypoint.
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
