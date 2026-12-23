"""One-time root-local commissioning of a distinct Healthchecks destination.

Only the operator's terminal accepts the ping URL. Never print it, use argv
for it, or put it in a source release. No exchange operations.
"""
import getpass
import hashlib
import http.client
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import time

PATTERN=re.compile(r"https://hc-ping\.com/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
EXISTING=(Path("/etc/testnet-watchdog-heartbeat.url"),Path("/etc/testnet-watchdog-v2-heartbeat.url"),
          Path("/etc/crypto-yall/daily-execution-monitor/check.url"))


def existing_sha(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode&0o077 or s.st_nlink!=1 or not 1<=s.st_size<=4096:
        raise ValueError("unsafe existing alert")
    url=path.read_text().strip()
    if not PATTERN.fullmatch(url):raise ValueError("invalid existing alert")
    return hashlib.sha256(url.encode("ascii")).hexdigest()


class AlertHold(ValueError):
    """Only these constant, redacted diagnostic messages may be displayed."""


class InputHold(AlertHold):
    pass


def canonical_url(value):
    if type(value) is not str:
        raise InputHold("No ping URL received")
    url=value.strip()
    if url.endswith("/"):
        url=url[:-1]
    if not url:
        raise InputHold("No ping URL received")
    if not PATTERN.fullmatch(url):
        raise InputHold("Copy the check's Ping URL (https://hc-ping.com/ plus UUID), not the dashboard page")
    return url


def validate_url(url,forbidden):
    if (len(forbidden)!=3 or len(set(forbidden))!=3
            or any(not re.fullmatch(r"[a-f0-9]{64}",v) for v in forbidden)):
        raise AlertHold("Existing check identities cannot be verified")
    url=canonical_url(url)
    if hashlib.sha256(url.encode("ascii")).hexdigest() in forbidden:
        raise InputHold("That is an existing Daily, V2, or legacy check. Copy the NEW Aggressive check's Ping URL")
    return url.removeprefix("https://hc-ping.com")


def read_new_url(forbidden,*,read=None):
    """Allow correction of clipboard/input mistakes BEFORE any request."""
    reader=read or getpass.getpass
    for _ in range(3):
        try:
            url=canonical_url(reader("Paste NEW Aggressive Healthchecks ping URL (hidden): "))
            return url,validate_url(url,forbidden)
        except InputHold as exc:
            print("INPUT HOLD: "+str(exc),flush=True)
        except (EOFError,KeyboardInterrupt):
            raise AlertHold("Hidden terminal input canceled") from None
    raise AlertHold("Three invalid URL inputs; new check not installed")


def ping(path,*,failed,connection_factory=None):
    if not re.fullmatch(r"/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}",path) or type(failed) is not bool:
        raise AlertHold("Invalid check path")
    try:
        conn=(connection_factory() if connection_factory else
              http.client.HTTPSConnection("hc-ping.com",443,timeout=10,context=ssl.create_default_context()))
        try:
            conn.request("POST",path+("/fail" if failed else ""),
                         body=b"Aggressive virtual Testnet monitor commissioning test",
                         headers={"Content-Type":"text/plain","Connection":"close"})
            status=conn.getresponse().status
            if status==404:raise AlertHold("Healthchecks returned 404: check that the NEW check's Ping URL is correct and active")
            if status in (401,403):raise AlertHold("Healthchecks refused the Ping URL; verify the new check")
            if status==429:raise AlertHold("Healthchecks rate limited the test; wait before a fresh commissioning attempt")
            if status!=200:raise AlertHold("Healthchecks did not accept the test heartbeat")
        finally:conn.close()
    except AlertHold:raise
    except Exception:
        # Never display raw exceptions, request paths, URLs or response bodies.
        raise AlertHold("Healthchecks HTTPS request failed; verify connectivity") from None


def main():
    if os.getuid()!=0 or not sys.stdin.isatty() or len(sys.argv)!=2:
        raise ValueError("root local terminal required")
    target=Path(sys.argv[1])
    s=target.lstat()
    if (target.parent!=Path("/etc/crypto-yall") or not target.name.startswith(".aggressive-monitor.")
            or not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700
            or list(target.iterdir())):
        raise ValueError("unsafe temporary check directory")
    forbidden=tuple(existing_sha(p) for p in EXISTING)
    print("Use the NEW Aggressive check: 1 minute period, 1 minute grace, Telegram/email ON.",flush=True)
    url,path=read_new_url(forbidden)
    ping(path,failed=False);print("TEST SUCCESS SENT",flush=True)
    ping(path,failed=True);print("TEST FAILURE SENT",flush=True)
    input("When the red failure notification arrives, press Enter to send recovery: ")
    ping(path,failed=False);print("RECOVERY SENT; now wait for the red missed-heartbeat alert (about 2 minutes).",flush=True)
    start=time.monotonic()
    print("Confirm you received the red failure, green recovery, and red missed-heartbeat notifications.",flush=True)
    while True:
        if input("After all alerts, type CONFIRM AGGRESSIVE ALERTS: ").strip()!="CONFIRM AGGRESSIVE ALERTS":
            raise ValueError("missed heartbeat not confirmed")
        if time.monotonic()-start>=120:break
        print("Wait for the actual missed-heartbeat alert; the 2-minute window has not elapsed.",flush=True)
    fd=os.open(target/"check.url",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"w") as f:f.write(url+"\n");f.flush();os.fsync(f.fileno())
    # No healthy ping until the independently commissioned account monitor
    # actually verifies flatness and delivers its own receipt.
    fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:os.fsync(fd)
    finally:os.close(fd)
    print("DISTINCT ALERTS CONFIRMED",flush=True)


if __name__=="__main__":
    try:main()
    except AlertHold as exc:raise SystemExit("HOLD: "+str(exc)+"; no trade") from None
    except (Exception,KeyboardInterrupt):raise SystemExit("HOLD: Aggressive alert commissioning incomplete; no trade") from None
