#!/usr/bin/env bash
# Independent monitor-only, actual Daily -> Aggressive exclusive account handoff.
# No order authority, credential key access, Daily timer changes or state resets.
set -euo pipefail
test "$(id -un)" = testadmin
repo="$HOME/crypto-yall-v2-review-9ff9dfd"
commit="${1:?Supply the exact reviewed commit}"
[[ "$commit" =~ ^[0-9a-f]{40}$ ]]
test "$(git -C "$repo" rev-parse FETCH_HEAD)" = "$commit"
stage=/opt/crypto-yall/aggressive_execution_monitor_release
root=/var/lib/crypto-yall-aggressive-execution
monitor=/var/lib/crypto-yall-aggressive-execution-monitor
cfg=/etc/crypto-yall/aggressive-execution-monitor
dailycfg=/etc/crypto-yall/daily-execution-sender
dailymon=/etc/crypto-yall/daily-execution-monitor
sdk=/opt/crypto-yall/daily_execution_sender_sdk
unit=testnet-aggressive-execution-monitor
exec 9>"$HOME/.crypto-yall-aggressive-monitor-commission.lock"
flock -n 9 || { echo "HOLD: another commissioning running"; exit 2; }

check_paused() {
  for role in model sender; do
    test "$(systemctl show "testnet-daily-execution-$role.timer" -p ActiveState --value)" = inactive
    test "$(systemctl show "testnet-daily-execution-$role.timer" -p UnitFileState --value)" = disabled
    test "$(systemctl show "testnet-daily-execution-$role.service" -p ActiveState --value)" = inactive
    test "$(systemctl show "testnet-aggressive-execution-$role.timer" -p LoadState --value)" = not-found
    test "$(systemctl show "testnet-aggressive-execution-$role.service" -p LoadState --value)" = not-found
  done
  systemctl is-active --quiet testnet-daily-execution-monitor.timer
}
check_absent() {
  for p in "$stage" "$root" "$monitor" "$cfg" "/etc/systemd/system/$unit.service" "/etc/systemd/system/$unit.timer"; do
    sudo test ! -e "$p"
    sudo test ! -L "$p"
  done
}
check_paused; check_absent
sudo /usr/bin/python3 -I -B - <<'PY'
from pathlib import Path
import stat
for name in ("/","/opt","/opt/crypto-yall","/var","/var/lib","/etc","/etc/crypto-yall","/etc/systemd","/etc/systemd/system",
             "/etc/crypto-yall/daily-execution-sender","/etc/crypto-yall/daily-execution-monitor"):
    s=Path(name).lstat()
    assert stat.S_ISDIR(s.st_mode) and s.st_uid==0 and not s.st_mode&0o022
PY
tmpstage=$(sudo mktemp -d /opt/crypto-yall/.aggressive-monitor.XXXXXX)
tmpcfg=$(sudo mktemp -d /etc/crypto-yall/.aggressive-monitor.XXXXXX)
cleanup() {
  # Only discard our uncommitted random staging directories, never live state.
  sudo rm -rf -- "$tmpstage" "$tmpcfg"
}
trap cleanup EXIT
sudo chmod 0755 "$tmpstage"
git -C "$repo" archive "$commit" testnet_paper_review signal_utils.py | 
  sudo tar -xf - -C "$tmpstage" --no-same-owner --no-same-permissions --keep-old-files
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$tmpstage" -p UMask=0077)
# Real installed SDK; no network, no key mounts. Verify actual order wire only.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=90s \
  "$sdk/bin/python" -I -B -c '
import sys,unittest,importlib.metadata as md
sys.path.insert(0,".")
assert md.version("hyperliquid-python-sdk")=="0.24.0"
print("SDK:",md.version("hyperliquid-python-sdk"),flush=True)
names=["test_aggressive_sol_execution_review","test_aggressive_sol_monitor_release","test_aggressive_sol_handoff_review"]
r=unittest.TextTestRunner().run(unittest.defaultTestLoader.loadTestsFromNames(["testnet_paper_review."+n for n in names]))
assert r.wasSuccessful() and not r.skipped and r.testsRun==28
'
handoff() {
  sudo systemd-run --wait --pipe --collect --quiet "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=45s \
    -p "LoadCredential=daily-release.json:$dailycfg/release.json" \
    -p "LoadCredential=daily-approval:$dailycfg/approval" \
    -p "LoadCredential=daily-monitor-assignment.json:$dailymon/assignment.json" \
    /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review.aggressive_sol_handoff_review import main;raise SystemExit(main())'
}
first=$(handoff)
echo "PREVIOUS DAILY HANDOFF VERIFIED"
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p RuntimeMaxSec=45s \
  /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review.aggressive_sol_monitor_service_review import main;raise SystemExit(main(["--review-flat-once"]))'
# Explicit interactive alert proof while no new persistent state exists.
sudo /usr/bin/python3 -I -B "$tmpstage/testnet_paper_review/deployment/commission_aggressive_monitor_check.py" "$tmpcfg"
check_paused;check_absent
second=$(handoff)
sudo /usr/bin/python3 -I -B - "$tmpcfg" "$first" "$second" <<'PY'
import os,sys,json,time
from pathlib import Path
a,b=map(json.loads,sys.argv[2:])
keys={"result","journal_head","transport_count","nonce_floor","daily_release_sha256","daily_monitor_assignment_sha256","observed_at_s","may_trade","may_close"}
assert set(a)==set(b)==keys
assert b["result"]=="DAILY_HANDOFF_FLAT_VERIFIED" and b["may_trade"] is b["may_close"] is False
assert 0<=int(time.time())-b["observed_at_s"]<=45
assert all(a[k]==b[k] for k in keys-{"observed_at_s"})
fd=os.open(Path(sys.argv[1])/"handoff.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:json.dump(b,f,sort_keys=True);f.flush();os.fsync(f.fileno())
PY
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p RuntimeMaxSec=45s \
  /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review.aggressive_sol_monitor_service_review import main;raise SystemExit(main(["--review-flat-once"]))'
# Commit distinct directories only after the alert test and repeated flat proof.
check_paused;check_absent
sudo mv -T -- "$tmpstage" "$stage"
sudo mv -T -- "$tmpcfg" "$cfg"
sudo install -d -o testadmin -g testadmin -m0700 "$root" "$monitor"
sandbox=(-p User=testadmin -p ProtectHome=tmpfs -p ProtectSystem=strict -p PrivateTmp=yes -p NoNewPrivileges=yes -p "WorkingDirectory=$stage" -p UMask=0077)
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p "ReadWritePaths=$root $monitor" -p RuntimeMaxSec=30s \
  /usr/bin/python3 -I -B -c 'import sys;sys.path.insert(0,".");from testnet_paper_review import aggressive_sol_monitor_service_review as m;from testnet_paper_review import aggressive_sol_lifecycle_review as l
with l.ReviewJournal(m.JOURNAL,create=True): pass
with m.MonitorLedger(m.MONITOR,initialize=True): pass
print("NEW AGGRESSIVE MONITOR STATE INITIALIZED")'
sudo chown root:root "$root"
sudo chmod 0755 "$root"
# Root-issued identity and source binding, no keys. The handoff file remains
# root-owned and is bound by digest for subsequent sender commissioning.
sudo /usr/bin/python3 -I -B - "$stage" "$commit" <<'PY'
import hashlib,json,os,pwd,stat,sys
from pathlib import Path
stage=Path(sys.argv[1]);sys.path.insert(0,str(stage))
from testnet_paper_review.deployment import aggressive_sol_monitor_bootstrap as b
from testnet_paper_review.deployment.commission_aggressive_monitor_check import EXISTING,existing_sha,validate_url
cfg=Path("/etc/crypto-yall/aggressive-execution-monitor")
root=Path("/var/lib/crypto-yall-aggressive-execution")
monitor=Path("/var/lib/crypto-yall-aggressive-execution-monitor")
uid=pwd.getpwnam("testadmin").pw_uid
def identity(p,directory,owner,mode):
    s=p.lstat()
    assert (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
    assert s.st_uid==owner and stat.S_IMODE(s.st_mode)==mode
    assert directory or s.st_nlink==1
    return [s.st_dev,s.st_ino]
identity(cfg,True,0,0o700);identity(root,True,0,0o755)
journal=root/"aggressive-sol-lifecycle-review"
assert set(p.name for p in root.iterdir())=={journal.name}
assert set(p.name for p in journal.iterdir())=={"00000001.json"}
identity(journal/"00000001.json",False,uid,0o600)
identity(cfg/"handoff.json",False,0,0o600)
identity(cfg/"check.url",False,0,0o600)
forbidden=tuple(existing_sha(p) for p in EXISTING)
url=(cfg/"check.url").read_text().strip()
validate_url(url,forbidden)
d={"scope":b.SCOPE,"monitor_only":True,"manifest_sha256":b.measure(stage),"release_commit":sys.argv[2],
   "journal_identity":identity(journal,True,uid,0o700),"monitor_identity":identity(monitor,True,uid,0o700),
   "database_identity":identity(monitor/"monitor.sqlite3",False,uid,0o600),
   "legacy_sha256":forbidden[0],"v2_sha256":forbidden[1],"daily_sha256":forbidden[2],
   "check_sha256":hashlib.sha256(url.encode("ascii")).hexdigest(),
   "handoff_sha256":hashlib.sha256((cfg/"handoff.json").read_bytes()).hexdigest()}
fd=os.open(cfg/"assignment.json",os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
with os.fdopen(fd,"w") as f:json.dump(d,f,sort_keys=True);f.flush();os.fsync(f.fileno())
fd=os.open(cfg,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
try:os.fsync(fd)
finally:os.close(fd)
print("AGGRESSIVE MONITOR ASSIGNMENT VERIFIED")
PY
cd "$stage/testnet_paper_review/deployment"
sudo systemd-analyze verify "$unit.service" "$unit.timer"
sudo install -m0644 "$unit.service" "$unit.timer" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start "$unit.service"
sudo journalctl -u "$unit.service" -n 6 --no-pager -o cat
sudo systemctl enable --now "$unit.timer"
systemctl is-active --quiet "$unit.timer"
# Verify a real, delivered monitor receipt independently of log text.
sudo systemd-run --wait --pipe --collect "${sandbox[@]}" -p PrivateNetwork=yes -p RuntimeMaxSec=45s \
  -p "LoadCredential=monitor-assignment.json:$cfg/assignment.json" \
  /usr/bin/python3 -I -B -c '
import sys,os,time,json
from pathlib import Path
sys.path.insert(0,".")
from testnet_paper_review import aggressive_sol_signed_transport_review as t
from testnet_paper_review import aggressive_sol_monitor_service_review as m
from testnet_paper_review import aggressive_sol_lifecycle_review as l
a=json.loads((Path(os.environ["CREDENTIALS_DIRECTORY"])/"monitor-assignment.json").read_text())
for _ in range(25):
    try:
        with l.ReviewJournal(m.JOURNAL) as j:
            assert j.state=="IDLE"
            t.read_monitor_gate(j,now=int(time.time()),assignment=a)
        print("AGGRESSIVE INDEPENDENT MONITOR ADMISSION VERIFIED");break
    except (BlockingIOError,t.TransportHold):time.sleep(1)
else:raise SystemExit("HOLD: Aggressive monitor admission unavailable")
'
check_paused
systemctl list-timers "$unit.timer" --no-pager --full
echo "AGGRESSIVE MONITOR COMMISSIONED - DAILY SENDER PAUSED - NO TRADE AUTHORITY"
