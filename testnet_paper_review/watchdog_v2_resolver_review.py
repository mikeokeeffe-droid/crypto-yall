"""Held invocation-local DNS leases over the host's local resolver socket.

Only the two fixed names are queried through trusted systemd-resolved's Unix
Varlink socket. No IP sockets in the supervisor; no DNS in network workers.
DNS is not authentication: the worker still verifies the original TLS name
and certificate before any HTTP request. Root resolver configuration and
real kernel egress enforcement need independent commissioning.
"""
from dataclasses import dataclass
import ipaddress
import json
import os
from pathlib import Path
import pwd
import re
import socket
import stat
import struct
import time

from testnet_paper_review import watchdog_v2_endpoint_pins_review as pins

REVIEW_HOLD = True
SOCKET = Path("/run/systemd/resolve/io.systemd.Resolve")
METHOD = "io.systemd.Resolve.ResolveHostname"
MAX_SECONDS = 3.0
MAX_LEASE_AGE = 4.0
MAX_REPLY = 8192
# systemd resolved API: DNS only; no search, synthesize, cache, zone,
# trust-anchor answer or stale record. DNSSEC validation is NOT disabled.
DNS = 1
NETWORK = 1 << 23
SECURITY = (1 << 9) | (1 << 18)
FLAGS = DNS | (1 << 8) | (1 << 11) | (1 << 12) | (1 << 13) | (1 << 14) | (1 << 24)


class ResolverHold(RuntimeError):
    pass


@dataclass(frozen=True)
class _Lease:
    role: str
    hostname: str
    address: str
    received: float


def _request(role):
    if role not in pins.HOSTS:
        raise ResolverHold("HOLD: forbidden resolver role")
    return json.dumps({"method":METHOD,"parameters":{"name":pins.HOSTS[role],
        "family":socket.AF_INET,"flags":FLAGS}},sort_keys=True,
        separators=(",",":")).encode("ascii")+b"\0"


def _unique(items):
    result={}
    for key,value in items:
        if key in result:
            raise ResolverHold("HOLD: duplicate resolver field")
        result[key]=value
    return result


def _answers(raw):
    try:
        if type(raw) is not bytes or not 1 < len(raw) <= MAX_REPLY or not raw.endswith(b"\0") or raw.count(b"\0")!=1:
            raise ResolverHold("HOLD: invalid resolver frame")
        doc=json.loads(raw[:-1].decode("ascii"),object_pairs_hook=_unique)
        if type(doc) is not dict or set(doc)!={"parameters"}:
            raise ResolverHold("HOLD: resolver error or continuation")
        answer=doc["parameters"]
        if type(answer) is not dict or set(answer)!={"addresses","name","flags"}:
            raise ResolverHold("HOLD: invalid resolver reply")
        flags=answer["flags"]
        if (type(flags) is not int or flags & (DNS|NETWORK)!=DNS|NETWORK
                or flags & ~(DNS|NETWORK|SECURITY)):
            raise ResolverHold("HOLD: non-network or unexpected DNS provenance")
        name=answer["name"]
        if (type(name) is not str or len(name)>254
                or not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.?",name)):
            raise ResolverHold("HOLD: invalid canonical name")
        rows=answer["addresses"]
        if type(rows) is not list or not 1 <= len(rows) <= 16:
            raise ResolverHold("HOLD: invalid DNS answer count")
        result=[]
        for row in rows:
            if (type(row) is not dict or set(row) not in ({"family","address"},{"family","address","ifindex"})
                    or type(row["family"]) is not int or row["family"]!=socket.AF_INET
                    or ("ifindex" in row and (type(row["ifindex"]) is not int or row["ifindex"]<0))
                    or type(row["address"]) is not list or len(row["address"])!=4
                    or any(type(x) is not int or not 0<=x<=255 for x in row["address"])):
                raise ResolverHold("HOLD: invalid IPv4 answer")
            value=str(ipaddress.IPv4Address(bytes(row["address"])))
            pins.numeric(value)  # all returned addresses must be public
            result.append(value)
        return tuple(result)
    except Exception:
        raise ResolverHold("HOLD: DNS answer not verified") from None


def _left(deadline,clock=time.monotonic):
    remaining=deadline-clock()
    if not 0<remaining<=MAX_SECONDS:
        raise ResolverHold("HOLD: resolver deadline expired")
    return remaining


def _socket_identity(owners):
    # /run and /run/systemd must be protected by root, the resolver runtime
    # directory can be owned by the independently enrolled service identity.
    for directory in (Path("/run"),Path("/run/systemd"),SOCKET.parent):
        info=directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o022
                or info.st_uid not in (owners if directory==SOCKET.parent else {0})):
            raise ResolverHold("HOLD: untrusted resolver directory")
    info=SOCKET.lstat()
    if not stat.S_ISSOCK(info.st_mode) or info.st_uid not in owners:
        raise ResolverHold("HOLD: untrusted resolver socket")
    return (info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_ctime_ns)


def _held_wire(request,deadline):
    if REVIEW_HOLD is not False or os.geteuid()!=0 or request not in tuple(_request(r) for r in pins.ROLES):
        raise ResolverHold("HOLD: resolver not commissioned")
    try:
        uid=pwd.getpwnam("systemd-resolve").pw_uid
        if uid==0:
            raise ResolverHold("HOLD: invalid resolver service identity")
        owners={0,uid}
        identity=_socket_identity(owners)
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as conn:
            conn.settimeout(_left(deadline))
            conn.connect(str(SOCKET))
            pid,peer_uid,_=struct.unpack("3i",conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
            if pid<=0 or peer_uid not in owners or _socket_identity(owners)!=identity:
                raise ResolverHold("HOLD: resolver peer identity changed")
            conn.settimeout(_left(deadline))
            conn.sendall(request)
            buf=bytearray()
            while b"\0" not in buf:
                conn.settimeout(_left(deadline))
                part=conn.recv(min(4096,MAX_REPLY+1-len(buf)))
                if not part:
                    raise ResolverHold("HOLD: incomplete resolver response")
                buf.extend(part)
                if len(buf)>MAX_REPLY:
                    raise ResolverHold("HOLD: oversized resolver response")
            if _socket_identity(owners)!=identity:
                raise ResolverHold("HOLD: resolver socket replaced")
            _left(deadline)
            return bytes(buf)
    except Exception:
        raise ResolverHold("HOLD: local resolver unavailable or unverified") from None


def _resolve(role,*,wire,clock=time.monotonic):
    started=clock()
    request=_request(role)
    result=_answers(wire(request,started+MAX_SECONDS))
    ended=clock()
    if not 0<=ended-started<=MAX_SECONDS:
        raise ResolverHold("HOLD: stale DNS lookup")
    return _Lease(role,pins.HOSTS[role],result[0],ended)


def _address(lease,role,*,clock=time.monotonic):
    if (type(lease) is not _Lease or role not in pins.HOSTS
            or lease.role!=role or lease.hostname!=pins.HOSTS[role]
            or not 0<=clock()-lease.received<=MAX_LEASE_AGE
            or pins.numeric(lease.address).version!=4):
        raise ResolverHold("HOLD: stale or misbound endpoint lease")
    return lease.address


def _held_resolve(role):
    if REVIEW_HOLD is not False or os.geteuid()!=0:
        raise ResolverHold("HOLD: resolver not commissioned")
    return _resolve(role,wire=_held_wire)


def main():
    return 2


if __name__=="__main__":
    raise SystemExit(main())
