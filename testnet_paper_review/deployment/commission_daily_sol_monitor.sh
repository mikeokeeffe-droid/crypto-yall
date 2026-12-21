#!/usr/bin/env bash
# Explicit one-time monitor-only commissioning. Never resets prior state.
set -euo pipefail
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply the exact reviewed commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
stage=/opt/crypto-yall/daily_execution_monitor_release
root=/var/lib/crypto-yall-daily-execution
monitor=/var/lib/crypto-yall-daily-execution-monitor
cfg=/etc/crypto-yall/daily-execution-monitor
unit=testnet-daily-execution-monitor
for p in "$stage" "$root" "$monitor" "$cfg/assignment.json" "/etc/systemd/system/$unit.service" "/etc/systemd/system/$unit.timer"; do
  sudo test ! -e "$p"
  sudo test ! -L "$p"
done
sudo test -f "$cfg/check.url"
# Check root-owned path components before staging or copying any unit files.
sudo /usr/bin/python3 -I -B - <<'PY0'
from pathlib import Path
import stat
for name in ("/","/opt","/opt/crypto-yall","/var","/var/lib","/etc","/etc/crypto-yall",
             "/etc/crypto-yall/daily-execution-monitor","/etc/systemd","/etc/systemd/system"):
    s=Path(name).lstat()
    assert stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
PY0
sudo mkdir -m0755 "$stage"
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py |
  sudo tar -xf - -C "$stage" --no-same-owner --no-same-permissions --keep-old-files
digest=$(cd "$stage"; LC_ALL=C find . -type f -print0 | LC_ALL=C sort -z | LC_ALL=C xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$stage" -p UMask=0077)
# Verify pinned SDK and all previous + new tests without network or keys.
venv="$HOME/crypto-yall-testnet/.venv"
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p "BindReadOnlyPaths=$venv" -p RuntimeMaxSec=90s \
  "$venv/bin/python" -I -B -c '
import sys,unittest,importlib.metadata
sys.path.insert(0,".")
v=importlib.metadata.version("hyperliquid-python-sdk")
print("SDK:",v,flush=True)
assert v=="0.24.0"
loader=unittest.TestLoader()
suite=loader.discover("testnet_paper_review",pattern="test_daily_sol_*review.py")
for name in "test_daily_sol_monitor_release test_testnet_daily_roundtrip_review test_supervised_sol_testnet_trial test_supervised_trial_ack_review test_supervised_trial_exit_review test_supervised_sol_autoexit_trial test_supervised_sol_timed_roundtrip".split():
    suite.addTests(loader.loadTestsFromName("testnet_paper_review."+name))
r=unittest.TextTestRunner().run(suite)
assert r.wasSuccessful() and not r.skipped and r.testsRun==118
'
# Flat public read, no signer or persistent execution writes.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p RuntimeMaxSec=45s \
  /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review.daily_sol_monitor_service_review import main;raise SystemExit(main(["--review-flat-once"]))'
# Deliberate new private state; if interrupted no automatic reset or retry.
sudo install -d -o testadmin -g testadmin -m0700 "$root" "$monitor"
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p "ReadWritePaths=$root $monitor" -p RuntimeMaxSec=30s \
  /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review import daily_sol_monitor_service_review as m;from testnet_paper_review import daily_sol_lifecycle_review as l
with l.ReviewJournal(m.JOURNAL,create=True): pass
with m.MonitorLedger(m.MONITOR,initialize=True): pass
print("NEW MONITOR STATE INITIALIZED")'
sudo chown root:root "$root"
sudo chmod 0755 "$root"
# Root-owned assignment computed separately from the service code.
sudo /usr/bin/python3 -I -B - "$digest" "$commit" <<'PY2'
import hashlib,json,os,pwd,re,stat,sys
from pathlib import Path
cfg=Path("/etc/crypto-yall/daily-execution-monitor")
root=Path("/var/lib/crypto-yall-daily-execution")
monitor=Path("/var/lib/crypto-yall-daily-execution-monitor")
uid=pwd.getpwnam("testadmin").pw_uid
pattern=r"https://hc-ping\.com/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}"
def identity(p,directory,owner,mode):
    s=p.lstat()
    assert (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
    assert s.st_uid==owner and stat.S_IMODE(s.st_mode)==mode
    assert directory or s.st_nlink==1
    return [s.st_dev,s.st_ino]
def sha(p):
    s=p.lstat()
    assert stat.S_ISREG(s.st_mode) and s.st_uid==0 and not s.st_mode&0o077 and s.st_nlink==1 and 0<s.st_size<=4096
    value=p.read_text().strip()
    assert re.fullmatch(pattern,value)
    return hashlib.sha256(value.encode("ascii")).hexdigest()
identity(cfg,True,0,0o700)
identity(root,True,0,0o755)
journal=root/"daily-sol-lifecycle-review"
assert set(p.name for p in root.iterdir())=={journal.name}
assert set(p.name for p in journal.iterdir())=={"00000001.json"}
identity(journal/"00000001.json",False,uid,0o600)
d={"scope":"DAILY_SOL_VIRTUAL_MONITOR_ONLY_RELEASE_V1","monitor_only":True,
   "manifest_sha256":sys.argv[1],"release_commit":sys.argv[2],
   "journal_identity":identity(journal,True,uid,0o700),
   "monitor_identity":identity(monitor,True,uid,0o700),
   "database_identity":identity(monitor/"monitor.sqlite3",False,uid,0o600),
   "legacy_sha256":sha(Path("/etc/testnet-watchdog-heartbeat.url")),
   "v2_sha256":sha(Path("/etc/testnet-watchdog-v2-heartbeat.url")),
   "check_sha256":sha(cfg/"check.url")}
assert len({d[k] for k in ("legacy_sha256","v2_sha256","check_sha256")})==3
fd=os.open(cfg/"assignment.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:
    json.dump(d,f,sort_keys=True);f.flush();os.fsync(f.fileno())
fd=os.open(cfg,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
print("MONITOR ASSIGNMENT VERIFIED")
PY2
cd "$stage/testnet_paper_review/deployment"
sudo systemd-analyze verify "$unit.service" "$unit.timer"
sudo install -m0644 "$unit.service" "$unit.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start "$unit.service"
sudo journalctl -u "$unit.service" -n 8 --no-pager
sudo systemctl enable --now "$unit.timer"
systemctl list-timers "$unit.timer" --no-pager --full
echo "MONITOR ONLY - NO TRADE AUTHORITY"
