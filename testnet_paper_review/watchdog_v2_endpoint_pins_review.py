"""Fixed DNS names and public numeric address validation.

The signed policy fixes the two hostnames; invocation-local numeric leases
are separately obtained from the held resolver. An IP restriction alone is
not a port or application-layer egress policy.
"""
import ipaddress
import socket

ROLES = ("broker", "heartbeat")
HOSTS = {"broker":"api.hyperliquid-testnet.xyz","heartbeat":"hc-ping.com"}

def validate_hosts(value):
    if type(value) is not dict or value != HOSTS:
        raise PinHold("HOLD: unexpected endpoint hostname policy")
    return dict(value)


class PinHold(ValueError):
    pass


def numeric(value):
    if type(value) is not str:
        raise PinHold("HOLD: invalid endpoint pin")
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        raise PinHold("HOLD: invalid endpoint pin") from None
    if (str(ip) != value or not ip.is_global or ip.is_multicast or ip.is_reserved
            or ip.is_link_local or ip.is_loopback or ip.is_unspecified
            or getattr(ip, "ipv4_mapped", None) is not None
            or getattr(ip, "sixtofour", None) is not None
            or getattr(ip, "teredo", None) is not None
            or getattr(ip, "scope_id", None) is not None):
        raise PinHold("HOLD: nonpublic or noncanonical endpoint pin")
    return ip


def socket_address(value):
    ip = numeric(value)
    if ip.version == 4:
        return socket.AF_INET, (str(ip), 443)
    return socket.AF_INET6, (str(ip), 443, 0, 0)


def network(value):
    ip = numeric(value)
    return str(ip) + ("/32" if ip.version == 4 else "/128")


def validate(value):
    if type(value) is not dict or set(value) != set(ROLES):
        raise PinHold("HOLD: invalid endpoint roles")
    for role in ROLES:
        numeric(value[role])
    if value["broker"] == value["heartbeat"]:
        raise PinHold("HOLD: endpoint pins not distinct")
    return dict(value)
