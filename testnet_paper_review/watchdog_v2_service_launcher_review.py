"""Held root supervisor service composition; never install or start units here.

Fixed systemd transient commands, distinct worker identities, a fresh numeric lease from the signed fixed hostname
per network role and exact unit cleanup. The candidate's IP allow list
does NOT prove kernel enforcement, TCP-port isolation or TLS destination
identity by itself. Independent host tests are required before commissioning.
"""
import hmac
import os
from pathlib import Path
import pwd
import re
import secrets
import subprocess

from testnet_paper_review import watchdog_v2_authenticated_delivery_review as delivery
from testnet_paper_review import watchdog_v2_checkpoint_store_review as storage
from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins
from testnet_paper_review import watchdog_v2_resolver_review as resolver
from testnet_paper_review import watchdog_v2_host_context_review as host
from testnet_paper_review import watchdog_v2_integrated_cycle_review as integrated
from testnet_paper_review import watchdog_v2_sandbox_launcher_review as ipc

REVIEW_HOLD = True
ROLES = ("observer", "broker", "heartbeat")
PREFIX = "crypto-yall-v2-"
CGROUP = Path("/sys/fs/cgroup")
UNIT_RE = re.compile(PREFIX+r"(observer|broker|heartbeat|legacy-snapshot)-([0-9a-f]{24})\.service")
COMMON = (
    "Slice=system.slice", "WorkingDirectory="+ipc.DEPLOYMENT,
    "ProtectSystem=strict", "ProtectHome=tmpfs", "NoNewPrivileges=yes",
    "PrivateDevices=yes", "PrivateTmp=yes", "RestrictNamespaces=yes",
    "ProtectKernelTunables=yes", "ProtectKernelModules=yes", "ProtectControlGroups=yes",
    "RestrictSUIDSGID=yes", "LockPersonality=yes", "CapabilityBoundingSet=",
    "AmbientCapabilities=", "SystemCallArchitectures=native", "UMask=0077",
    "SystemCallFilter=~@debug @mount @raw-io pidfd_getfd",
    "TimeoutStopSec=1s", "KillMode=control-group", "SendSIGKILL=yes",
    "Restart=no", "LimitCORE=0", "TasksMax=16",
)
HIDDEN = (
    "-/home/testadmin/crypto-yall-watchdog-state",
    "-/var/lib/crypto-yall/watchdog-v2-supervisor",
    "-/etc/crypto-yall",
    "-/etc/testnet-watchdog-heartbeat.url",
    "-/etc/testnet-watchdog-v2-heartbeat.url",
    "-/etc/testnet-watchdog-v2-legacy.sha256",
    "/proc",
)


class ServiceHold(RuntimeError):
    pass


def _identity(unit):
    match = UNIT_RE.fullmatch(unit) if type(unit) is str else None
    if not match:
        raise ServiceHold("HOLD: invalid V2 unit identity")
    return match.groups()


def _argv(unit, pin=None):
    role, token = _identity(unit)
    if role not in ROLES:
        raise ServiceHold("HOLD: not a runtime worker role")
    props = list(COMMON)
    hidden = list(HIDDEN)
    if role == "observer":
        if pin is not None:
            raise ServiceHold("HOLD: observer must have no network pin")
        props.extend(("User=testadmin", "Group=testadmin",
                      "BindReadOnlyPaths="+ipc.TRADING_STATE,
                      "BindPaths="+ipc.V2_STATE, "ReadWritePaths="+ipc.V2_STATE,
                      "PrivateNetwork=yes", "IPAddressDeny=any",
                      "RestrictAddressFamilies=AF_UNIX", "TimeoutStartSec=10s"))
        hidden.append(ipc.TRADING_STATE+"/testnet-agent.key")
        module, entry, arg = "watchdog_v2_relay_review", "_held_observer_entry", ""
    else:
        network = pins.network(pin)
        # Unique dynamic identity per transient unit, no shared legacy/testadmin UID.
        user = "cy-v2-"+("read" if role=="broker" else "ping")+"-"+token[:16]
        props.extend(("DynamicUser=yes","User="+user,"PrivateNetwork=no",
                      "IPAddressDeny=any","IPAddressAllow="+network,
                      "RestrictAddressFamilies="+("AF_INET" if ":" not in pin else "AF_INET6"),
                      "TimeoutStartSec="+("10s" if role=="broker" else "12s")))
        hidden.extend(("-"+ipc.TRADING_STATE, "-"+ipc.V2_STATE))
        module, entry = (("watchdog_v2_relay_review","_held_broker_entry") if role=="broker"
                         else ("watchdog_v2_authenticated_delivery_review","_held_delivery_entry"))
        arg = repr(pin)  # numeric public address only; no secret in argv
    props.append("InaccessiblePaths="+" ".join(hidden))
    code = ("import sys; sys.path.insert(0, "+repr(ipc.DEPLOYMENT)+"); "
            "from testnet_paper_review."+module+" import "+entry+"; "
            "raise SystemExit("+entry+"("+arg+"))")
    args = [ipc.SYSTEMD_RUN,"--system","--quiet","--wait","--pipe","--collect",
            "--service-type=oneshot","--unit="+unit]
    for prop in props:
        args.extend(("--property",prop))
    args.extend(("--",ipc.PYTHON,"-I","-B","-c",code))
    return tuple(args)


def _policy_hosts(raw, scope):
    if (type(scope) is not host._VerifiedScope or
            not hmac.compare_digest(host._digest(raw), scope.policy_sha256)):
        raise ServiceHold("HOLD: endpoint policy is not pinned")
    try:
        policy = host._json(raw, host.MAX_POLICY_BYTES)
        if set(policy) != host.POLICY_FIELDS or policy["binding_id"] != scope.binding_id:
            raise ServiceHold("HOLD: endpoint policy binding mismatch")
        return pins.validate_hosts(policy["endpoint_hosts"])
    except Exception:
        raise ServiceHold("HOLD: endpoint hostname policy unverified") from None


def _held_hosts(scope):
    if REVIEW_HOLD is not False or os.geteuid() != 0:
        raise ServiceHold("HOLD: endpoint hosts not commissioned")
    fd=host._trusted_directory(host.DIRECTORY, private=True)
    try:
        raw=host._read_at(fd,host.POLICY,host.MAX_POLICY_BYTES,owner=0)
        return _policy_hosts(raw,scope)
    finally:
        os.close(fd)


def _control(args):
    return subprocess.run((ipc.SYSTEMCTL,"--system",*args),stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,env=ipc.ENV,timeout=3,check=False)


def _stop_and_verify(unit):
    if REVIEW_HOLD is not False or os.geteuid()!=0:
        raise ServiceHold("HOLD: service cleanup not commissioned")
    _identity(unit)
    # Exact name, not wildcard; never stop or modify any legacy unit.
    _control(("stop","--",unit))
    status = _control(("show","-p","LoadState","-p","ActiveState","-p","SubState",
                       "-p","MainPID","-p","ControlPID","-p","Job","-p","ControlGroup",
                       "--",unit))
    try:
        rows=status.stdout.decode("ascii").splitlines()
        values=dict(line.split("=",1) for line in rows)
        expected={"LoadState","ActiveState","SubState","MainPID","ControlPID","Job","ControlGroup"}
        if (len(rows)!=len(expected) or set(values)!=expected
                or values["LoadState"] not in ("not-found","loaded")
                or values["ActiveState"]!="inactive" or values["SubState"]!="dead"
                or values["MainPID"]!="0" or values["ControlPID"]!="0"
                or values["Job"] not in ("","0")
                or values["ControlGroup"] not in ("","/system.slice/"+unit)
                or not (CGROUP/"cgroup.controllers").is_file()
                or os.path.lexists(CGROUP/"system.slice"/unit)):
            raise ServiceHold("HOLD: service quiescence not established")
    except Exception:
        raise ServiceHold("HOLD: service cleanup unverified") from None


class _Services:
    """One invocation; retains every attempted unit name, even partial spawn."""
    def __init__(self, *, context, endpoints, resolve=resolver._held_resolve):
        self.context=context
        self.endpoints=pins.validate_hosts(endpoints)
        self.resolve=resolve
        self.leases={}
        self.attempted={}
        self.used=set()

    def spawn(self, role):
        if REVIEW_HOLD is not False or os.geteuid()!=0:
            raise ServiceHold("HOLD: worker launcher not commissioned")
        if role not in ROLES or role in self.used:
            raise ServiceHold("HOLD: unexpected or repeated worker launch")
        self.used.add(role)
        self.context.verify()
        unit=PREFIX+role+"-"+secrets.token_hex(12)+".service"
        pin=None
        if role!="observer":
            lease=self.resolve(role)
            self.context.verify()
            pin=resolver._address(lease,role)
            if pin in self.leases.values():
                raise ServiceHold("HOLD: worker address lease collision")
            self.leases[role]=pin
        argv=_argv(unit,pin)
        if role!="observer":
            username=next(p[5:] for p in argv if p.startswith("User="))
            try:
                pwd.getpwnam(username)
            except KeyError:
                pass
            else:
                raise ServiceHold("HOLD: dynamic worker identity already exists")
        if role!="observer" and resolver._address(lease,role)!=pin:
            raise ServiceHold("HOLD: endpoint lease changed")
        self.attempted[role]=(unit,None)
        child=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,env=ipc.ENV,close_fds=True)
        self.attempted[role]=(unit,child)
        return child

    def finish(self, roles):
        failed=False
        for role in roles:
            if role not in self.attempted:
                continue
            unit,child=self.attempted[role]
            try:
                if child is not None:
                    if child.poll() is None:
                        child.kill()
                    child.wait(timeout=2)
                    for stream in (child.stdin,child.stdout):
                        if stream is not None:
                            stream.close()
            except Exception:
                failed=True
            try:
                _stop_and_verify(unit)
            except Exception:
                failed=True
            else:
                del self.attempted[role]
        if failed:
            raise ServiceHold("HOLD: worker cleanup not established")

    def pair(self):
        try:
            return self.spawn("observer"), self.spawn("broker")
        except Exception:
            self.finish(("observer","broker"))
            raise ServiceHold("HOLD: read workers unavailable") from None


def _held_cycle():
    """Fixed root candidate, protected by all review holds and no public caller."""
    if REVIEW_HOLD is not False or os.geteuid()!=0:
        raise ServiceHold("HOLD: V2 service launcher not commissioned")
    with storage._root_store() as store:
        binding=store.load().binding_id
        context=host._held_context(store,binding_id=binding)
        context.verify()
        endpoints=_held_hosts(context.pinned)
        services=_Services(context=context,endpoints=endpoints)
        owner=pwd.getpwnam("testadmin").pw_uid
        if owner==0:
            raise ServiceHold("HOLD: observer identity is privileged")
        try:
            return integrated._review_cycle(store,binding_id=binding,directory=ipc.V2_STATE,
                owner=owner,context=context,spawn_pair=services.pair,
                read_credential=delivery._held_credential,
                spawn_delivery=lambda:services.spawn("heartbeat"),
                verify_pair_stopped=lambda:services.finish(("observer","broker")),
                verify_delivery_stopped=lambda:services.finish(("heartbeat",)),
                allow_active=True)
        finally:
            services.finish(ROLES)


def main():
    return 2


if __name__=="__main__":
    raise SystemExit(main())
