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


def validate_url(url,forbidden):
    if (type(url) is not str or not PATTERN.fullmatch(url)
            or len(forbidden)!=3 or len(set(forbidden))!=3
            or any(not re.fullmatch(r"[a-f0-9]{64}",v) for v in forbidden)):
        raise ValueError("invalid distinct check URL")
    if hashlib.sha256(url.encode("ascii")).hexdigest() in forbidden:
        raise ValueError("existing alert cannot be reused")
    return url.removeprefix("https://hc-ping.com")


def ping(path,*,failed,connection_factory=None):
    if not re.fullmatch(r"/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}",path) or type(failed) is not bool:
        raise ValueError("invalid check path")
    conn=(connection_factory() if connection_factory else
          http.client.HTTPSConnection("hc-ping.com",443,timeout=10,context=ssl.create_default_context()))
    try:
        conn.request("POST",path+("/fail" if failed else ""),
                     body=b"Aggressive virtual Testnet monitor commissioning test",
                     headers={"Content-Type":"text/plain","Connection":"close"})
        if conn.getresponse().status!=200:raise ValueError("external check test failed")
    finally:conn.close()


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
    url=getpass.getpass("Paste NEW Aggressive Healthchecks ping URL (hidden): ").strip()
    path=validate_url(url,forbidden)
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
    except Exception:raise SystemExit("HOLD: Aggressive alert commissioning incomplete; no trade")
